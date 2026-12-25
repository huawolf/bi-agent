from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from bi_contracts import (
    BiAgentError,
    DataType,
    DimensionDefinition,
    DimensionSelection,
    MetricAggregation,
    MetricCreateRequest,
    MetricDefinition,
    MetricPublishRequest,
    MetricRef,
    MetricType,
    ModelRef,
    QuerySpec,
    SemanticModelDefinition,
    TimeRange,
)
from bi_semantic import SemanticCatalog, SemanticCompiler
from sqlalchemy import create_engine


def _compiler(tmp_path: Path) -> tuple[SemanticCatalog, SemanticCompiler]:
    catalog = SemanticCatalog(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    catalog.publish_model(
        SemanticModelDefinition(
            model_id="commerce",
            name="Commerce",
            dataset_name="commerce",
            table_name="sales_fact",
            default_time_dimension="order_date",
            dimensions=[
                DimensionDefinition(name="channel", expression="channel"),
                DimensionDefinition(
                    name="order_date",
                    expression="order_date",
                    data_type=DataType.DATETIME,
                ),
            ],
        )
    )
    for metric_id, metric in (
        (
            "paid_revenue",
            MetricDefinition(
                model_id="commerce",
                name="Paid revenue",
                aggregation=MetricAggregation.SUM,
                expression="paid_amount_cents / 100.0",
            ),
        ),
        (
            "net_revenue",
            MetricDefinition(
                model_id="commerce",
                name="Net revenue",
                metric_type=MetricType.DERIVED,
                expression="paid_revenue - 1",
                base_metrics=[MetricRef(metric_id="paid_revenue")],
            ),
        ),
    ):
        draft = catalog.create_metric(
            MetricCreateRequest(metric_id=metric_id, definition=metric)
        )
        catalog.publish_metric(
            metric_id,
            MetricPublishRequest(expected_revision=draft.draft_revision),
        )
    return catalog, SemanticCompiler(catalog)


def test_compiler_generates_grouped_derived_metric_sql(tmp_path: Path) -> None:
    _, compiler = _compiler(tmp_path)
    timezone = ZoneInfo("Asia/Shanghai")
    compiled = compiler.compile(
        QuerySpec(
            model_ids=[ModelRef(model_id="commerce")],
            metrics=[MetricRef(metric_id="net_revenue")],
            dimensions=[DimensionSelection(name="channel")],
            time_range=TimeRange(
                start=datetime(2026, 12, 14, tzinfo=timezone),
                end=datetime(2026, 12, 21, tzinfo=timezone),
                timezone="Asia/Shanghai",
            ),
            limit=20,
        )
    )

    assert "(SUM(paid_amount_cents / 100.0)) - 1" in compiled.sql
    assert "GROUP BY channel" in compiled.sql
    assert "TIMESTAMPTZ" in compiled.sql
    assert compiled.sql.endswith("LIMIT 21")
    assert compiled.applied_metric_versions[0].citation == "metric::net_revenue@v1"


def test_compiler_rejects_unknown_dimension(tmp_path: Path) -> None:
    _, compiler = _compiler(tmp_path)
    with pytest.raises(BiAgentError) as error:
        compiler.compile(
            QuerySpec.model_validate(
                {
                    "model_ids": [{"model_id": "commerce"}],
                    "metrics": [{"metric_id": "paid_revenue"}],
                    "dimensions": [{"name": "unknown"}],
                }
            )
        )
    assert error.value.code == "dimension_not_found"
