from collections.abc import Iterator
from datetime import date
from pathlib import Path

import duckdb
import pytest
from bi_agent_api import create_app
from bi_agent_api.demo import (
    DEMO_COLUMN_NAMES,
    demo_sales_rows,
    ensure_demo_catalog,
    ensure_demo_database,
)
from bi_agent_api.settings import Settings
from bi_contracts import (
    QueryRun,
    QuerySpec,
    ResultSet,
    SemanticModelDefinition,
    SemanticModelVersion,
)
from bi_query import DuckDBExecutor, QueryService
from bi_query.storage import QueryRunStore
from bi_semantic import SemanticCatalog, SemanticCompiler
from fastapi.testclient import TestClient
from sqlalchemy import create_engine


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        control_database_url=f"sqlite:///{tmp_path / 'control.db'}",
        duckdb_path=tmp_path / "analytics.duckdb",
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_health_and_demo_catalog(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}

    response = client.get("/api/v1/metrics")
    assert response.status_code == 200
    metric_ids = {item["metric_id"] for item in response.json()}
    assert len(metric_ids) == 92
    assert {
        "net_revenue",
        "order_count",
        "paid_revenue",
        "refund_amount",
        "gmv",
        "gross_profit",
        "gross_margin_rate",
        "average_order_value",
        "on_time_rate",
        "cancellation_rate",
        "repeat_purchase_rate",
        "quality_complaint_rate",
    } <= metric_ids


def test_chat_workspace_requires_configured_llm(client: TestClient) -> None:
    availability = client.get("/api/v1/chat/availability")
    assert availability.status_code == 200
    assert availability.json()["available"] is False

    response = client.post(
        "/api/v1/chat/turns",
        json={"message": "按渠道查看上周净收入"},
        headers={"X-User-Id": "analyst@example.com"},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_not_configured"


def test_semantic_query_returns_governed_result_and_audit(client: TestClient) -> None:
    spec = {
        "model_ids": [{"model_id": "commerce"}],
        "metrics": [{"metric_id": "net_revenue"}],
        "dimensions": [{"name": "channel"}],
        "time_range": {
            "start": "2026-12-14T00:00:00+08:00",
            "end": "2026-12-21T00:00:00+08:00",
            "timezone": "Asia/Shanghai",
        },
        "order_by": [{"field": "net_revenue", "direction": "desc"}],
        "limit": 100,
    }
    response = client.post(
        "/api/v1/semantic/query",
        json=spec,
        headers={"X-User-Id": "analyst@example.com"},
    )

    assert response.status_code == 200
    result = ResultSet.model_validate(response.json())
    assert {row["channel"] for row in result.rows} == {
        "线上",
        "门店",
        "分销",
        "第三方外卖",
    }
    values = [_number(row["net_revenue"]) for row in result.rows]
    assert values == sorted(values, reverse=True)
    assert result.metric_versions[0].citation == "metric::net_revenue@v1"
    assert result.truncated is False

    audit = client.get(f"/api/v1/query-runs/{result.query_run_id}")
    assert audit.status_code == 200
    run = QueryRun.model_validate(audit.json())
    assert run.requested_by == "analyst@example.com"
    assert run.row_count == 4
    assert run.compiled_query is not None
    assert "GROUP BY channel" in run.compiled_query.sql


def test_demo_dataset_covers_common_commerce_dimensions(client: TestClient) -> None:
    response = client.post(
        "/api/v1/semantic/query",
        json={
            "model_ids": [{"model_id": "commerce"}],
            "metrics": [{"metric_id": "net_revenue"}],
            "dimensions": [{"name": "product_category"}],
            "time_range": {
                "start": "2026-12-14T00:00:00+08:00",
                "end": "2026-12-21T00:00:00+08:00",
                "timezone": "Asia/Shanghai",
            },
            "order_by": [{"field": "net_revenue", "direction": "desc"}],
        },
        headers={"X-User-Id": "analyst@example.com"},
    )

    assert response.status_code == 200
    rows = ResultSet.model_validate(response.json()).rows
    assert {row["product_category"] for row in rows} == {
        "新鲜水果",
        "时令蔬菜",
        "肉禽蛋品",
        "海鲜水产",
        "乳品烘焙",
        "酒水饮料",
        "粮油调味",
        "熟食凉菜",
        "日用百货",
        "母婴宠物",
    }


def test_o2o_derived_metrics_execute_together(client: TestClient) -> None:
    response = client.post(
        "/api/v1/semantic/query",
        json={
            "model_ids": [{"model_id": "commerce"}],
            "metrics": [
                {"metric_id": "gross_margin_rate"},
                {"metric_id": "on_time_rate"},
                {"metric_id": "repeat_purchase_rate"},
                {"metric_id": "quality_complaint_rate"},
            ],
            "dimensions": [{"name": "product_category"}],
            "filters": [{"field": "is_holiday", "operator": "eq", "value": True}],
            "time_range": {
                "start": "2026-01-01T00:00:00+08:00",
                "end": "2027-01-01T00:00:00+08:00",
                "timezone": "Asia/Shanghai",
            },
            "order_by": [{"field": "gross_margin_rate", "direction": "desc"}],
            "limit": 20,
        },
        headers={"X-User-Id": "analyst@example.com"},
    )

    assert response.status_code == 200
    result = ResultSet.model_validate(response.json())
    assert len(result.rows) == 10
    assert {item.metric_id for item in result.metric_versions} == {
        "gross_margin_rate",
        "on_time_rate",
        "repeat_purchase_rate",
        "quality_complaint_rate",
    }
    for row in result.rows:
        for metric_id in (
            "gross_margin_rate",
            "on_time_rate",
            "repeat_purchase_rate",
            "quality_complaint_rate",
        ):
            assert 0 <= _number(row[metric_id]) <= 100


def test_marketing_logistics_and_supply_models_answer_domain_questions(
    client: TestClient,
) -> None:
    models = client.get("/api/v1/semantic/models")
    assert models.status_code == 200
    assert {item["definition"]["model_id"] for item in models.json()} == {
        "commerce",
        "marketing",
        "logistics",
        "supply_chain",
    }

    cases = [
        (
            "marketing",
            [
                "visitor_count",
                "page_view_count",
                "marketing_order_count",
                "marketing_average_order_value",
                "marketing_gmv",
            ],
            "campaign_type",
        ),
        (
            "logistics",
            [
                "active_warehouse_count",
                "active_rider_count",
                "average_fulfillment_minutes",
                "logistics_on_time_rate",
            ],
            "city",
        ),
        (
            "supply_chain",
            [
                "active_sku_count",
                "active_supplier_count",
                "average_purchase_price",
                "average_sale_price",
                "gross_markup_rate",
                "waste_rate",
                "stockout_rate",
            ],
            "product_category",
        ),
    ]
    for model_id, metric_ids, dimension in cases:
        response = client.post(
            "/api/v1/semantic/query",
            json={
                "model_ids": [{"model_id": model_id}],
                "metrics": [{"metric_id": item} for item in metric_ids],
                "dimensions": [{"name": dimension}],
                "filters": [],
                "order_by": [],
                "limit": 20,
            },
            headers={"X-User-Id": "analyst@example.com"},
        )
        assert response.status_code == 200
        result = ResultSet.model_validate(response.json())
        assert result.rows
        assert {item.metric_id for item in result.metric_versions} == set(metric_ids)


def test_demo_dataset_has_multi_week_commerce_coverage() -> None:
    rows = demo_sales_rows()
    columns = {name: index for index, name in enumerate(DEMO_COLUMN_NAMES)}

    assert len(rows) == 23639
    assert len({row[columns["order_id"]] for row in rows}) == 8714
    assert {row[columns["channel"]] for row in rows} == {
        "线上",
        "门店",
        "分销",
        "第三方外卖",
    }
    assert {row[columns["region"]] for row in rows} == {
        "华东",
        "华北",
        "华南",
        "华中",
        "西南",
        "西北",
        "东北",
    }
    assert {row[columns["order_status"]] for row in rows} == {
        "completed",
        "refunded",
        "cancelled",
    }
    assert {row[columns["fulfillment_status"]] for row in rows} == {
        "on_time",
        "late",
        "shortage",
        "cancelled",
    }
    assert len({row[columns["product_category"]] for row in rows}) == 10
    assert len({row[columns["subcategory"]] for row in rows}) == 40
    assert len({row[columns["sku_id"]] for row in rows}) == 120
    assert len({row[columns["warehouse_name"]] for row in rows}) == 63
    assert {row[columns["customer_segment"]] for row in rows} == {
        "新客",
        "普通会员",
        "银卡",
        "金卡",
        "黑金",
    }
    assert min(str(row[columns["order_date"]]) for row in rows).startswith("2026-01-01")
    assert max(str(row[columns["order_date"]]) for row in rows).startswith("2026-12-27")


def test_demo_database_rebuilds_legacy_sales_schema(tmp_path: Path) -> None:
    database_path = tmp_path / "analytics.duckdb"
    with duckdb.connect(str(database_path)) as connection:
        connection.execute(
            """
            CREATE TABLE sales_fact (
                order_id VARCHAR,
                order_date TIMESTAMPTZ,
                channel VARCHAR,
                region VARCHAR,
                status VARCHAR,
                paid_amount_cents DOUBLE,
                refund_amount_cents DOUBLE
            )
            """
        )
        connection.execute(
            "INSERT INTO sales_fact VALUES "
            "('O-legacy', '2026-12-15 10:00:00+08:00', '线上', '华东', "
            "'paid', 100, 0)"
        )

    ensure_demo_database(database_path)

    with duckdb.connect(str(database_path), read_only=True) as connection:
        row_count = connection.execute("SELECT COUNT(*) FROM sales_fact").fetchone()
        columns = connection.execute("DESCRIBE sales_fact").fetchall()
        supporting_rows = connection.execute(
            """
            SELECT 'fact_order', COUNT(*) FROM fact_order
            UNION ALL SELECT 'dim_customer', COUNT(*) FROM dim_customer
            UNION ALL SELECT 'dim_sku', COUNT(*) FROM dim_sku
            UNION ALL SELECT 'dim_warehouse', COUNT(*) FROM dim_warehouse
            UNION ALL SELECT 'fact_marketing', COUNT(*) FROM fact_marketing
            UNION ALL SELECT 'fact_delivery', COUNT(*) FROM fact_delivery
            UNION ALL SELECT 'fact_supply', COUNT(*) FROM fact_supply
            """
        ).fetchall()
        supporting_counts = {str(row[0]): int(row[1]) for row in supporting_rows}
        latest_supply_row = connection.execute(
            "SELECT MAX(snapshot_date) FROM fact_supply"
        ).fetchone()
        assert latest_supply_row is not None
        latest_supply_snapshot = latest_supply_row[0]
    assert row_count == (23639,)
    assert "product_category" in {row[0] for row in columns}
    assert "customer_segment" in {row[0] for row in columns}
    assert "fulfillment_status" in {row[0] for row in columns}
    assert "campaign_type" in {row[0] for row in columns}
    assert supporting_counts == {
        "fact_order": 8714,
        "dim_customer": 3000,
        "dim_sku": 120,
        "dim_warehouse": 63,
        "fact_marketing": 13288,
        "fact_delivery": 8714,
        "fact_supply": 29484,
    }
    assert latest_supply_snapshot == date(2026, 12, 20)


def test_model_version_endpoint_returns_immutable_definition(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/semantic/models/commerce")
    assert response.status_code == 200
    model = SemanticModelVersion.model_validate(response.json())
    assert model.version == 1
    assert isinstance(model.definition, SemanticModelDefinition)


def test_query_service_records_truncation(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    database = tmp_path / "analytics.duckdb"
    ensure_demo_database(database)
    catalog = SemanticCatalog(engine)
    ensure_demo_catalog(catalog)
    service = QueryService(
        compiler=SemanticCompiler(catalog),
        executor=DuckDBExecutor(database),
        store=QueryRunStore(engine),
    )
    result = service.execute(
        QuerySpec.model_validate(
            {
                "model_ids": [{"model_id": "commerce"}],
                "metrics": [{"metric_id": "paid_revenue"}],
                "dimensions": [{"name": "channel"}],
                "limit": 1,
            }
        )
    )

    assert result.truncated is True
    assert result.total_rows is None
    assert len(result.rows) == 1


def _number(value: object) -> float:
    assert isinstance(value, (int, float))
    return float(value)
