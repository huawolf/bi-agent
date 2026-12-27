import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from bi_agent import DeterministicQuestionPlanner
from bi_agent_api import create_app
from bi_agent_api.settings import Settings
from bi_contracts import ChatStreamEvent, DashboardVersion, DataProductVersion, Robot
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        control_database_url=f"sqlite:///{tmp_path / 'control.db'}",
        duckdb_path=tmp_path / "analytics.duckdb",
    )
    planner = DeterministicQuestionPlanner(clock=lambda: date(2026, 12, 25))
    with TestClient(create_app(settings, question_planner=planner)) as test_client:
        yield test_client


def test_seeded_dashboard_product_and_robots_are_available(client: TestClient) -> None:
    headers = {"X-User-Id": "portal@bi-agent.local"}
    dashboards = client.get("/api/v1/dashboards", headers=headers)
    products = client.get("/api/v1/products", headers=headers)
    robots = client.get("/api/v1/robots", headers=headers)

    assert dashboards.status_code == 200
    assert DashboardVersion.model_validate(dashboards.json()[0]).dashboard_id == (
        "commerce_overview"
    )
    assert products.status_code == 200
    assert DataProductVersion.model_validate(products.json()[0]).product_id == (
        "commerce_analytics"
    )
    assert robots.status_code == 200
    assert {Robot.model_validate(item).robot_id for item in robots.json()} == {
        "weekly_revenue_analysis",
        "weekly_revenue_query",
        "weekly_revenue_report",
    }


def test_data_overview_seeds_visible_team_custom_dashboards(
    client: TestClient,
) -> None:
    headers = {"X-User-Id": "portal@bi-agent.local", "X-Role": "admin"}
    response = client.get("/api/v1/custom-dashboards", headers=headers)

    assert response.status_code == 200
    dashboards = {item["dashboard_id"]: item for item in response.json()}
    assert {
        "commerce_overview",
        "east_operations_custom",
        "marketing_growth_custom",
        "fulfillment_operations_custom",
        "supply_chain_custom",
    } <= dashboards.keys()
    assert all(
        dashboards[dashboard_id]["total_widget_count"] == 2
        for dashboard_id in (
            "east_operations_custom",
            "marketing_growth_custom",
            "fulfillment_operations_custom",
            "supply_chain_custom",
        )
    )


def test_conversation_revises_query_spec_on_follow_up(client: TestClient) -> None:
    headers = {"X-User-Id": "analyst@example.com"}
    first = client.post(
        "/api/v1/chat/turns",
        json={"message": "按渠道查看上周净收入"},
        headers=headers,
    )
    first_turn = _parse_sse(first.text)[-1]["response"]

    second = client.post(
        "/api/v1/chat/turns",
        json={
            "message": "只看线上",
            "conversation_id": first_turn["conversation_id"],
        },
        headers=headers,
    )
    second_turn = _parse_sse(second.text)[-1]["response"]

    assert second_turn["query_spec"]["filters"] == [
        {"field": "channel", "operator": "eq", "value": "线上"}
    ]
    rows = second_turn["result"]["rows"]
    assert len(rows) == 1
    assert rows[0]["channel"] == "线上"
    assert rows[0]["net_revenue"] > 0


def test_chat_routes_to_knowledge_analysis_and_report(client: TestClient) -> None:
    headers = {"X-User-Id": "analyst@example.com"}
    knowledge = _parse_sse(
        client.post(
            "/api/v1/chat/turns",
            json={"message": "净收入口径是什么？"},
            headers=headers,
        ).text
    )
    knowledge_blocks = _completed_blocks(knowledge)
    assert [block["block_type"] for block in knowledge_blocks] == [
        "text",
        "sources",
    ]
    assert "支付金额减去退款金额" in knowledge_blocks[0]["content"]

    analysis = _parse_sse(
        client.post(
            "/api/v1/chat/turns",
            json={"message": "为什么上周净收入变化"},
            headers=headers,
        ).text
    )
    analysis_blocks = _completed_blocks(analysis)
    assert [block["block_type"] for block in analysis_blocks] == [
        "text",
        "analysis",
    ]
    analysis_data = analysis_blocks[1]["analysis"]
    assert analysis_data["metric_id"] == "net_revenue"
    assert analysis_data["current_value"] > 0
    assert analysis_data["baseline_value"] > 0
    assert analysis_data["delta"] == pytest.approx(
        analysis_data["current_value"] - analysis_data["baseline_value"],
        abs=0.02,
    )
    assert analysis_data["contributions"]

    report = _parse_sse(
        client.post(
            "/api/v1/chat/turns",
            json={"message": "生成上周净收入简报"},
            headers=headers,
        ).text
    )
    report_blocks = _completed_blocks(report)
    assert [block["block_type"] for block in report_blocks] == ["text", "report"]
    report_id = report_blocks[1]["report_id"]
    stored = client.get(f"/api/v1/reports/{report_id}")
    assert stored.status_code == 200
    assert stored.json()["sections"][0]["heading"] == "核心结论"


def test_governance_row_filter_and_metric_mask_apply_before_execution(
    client: TestClient,
) -> None:
    admin_headers = {"X-User-Id": "admin@example.com", "X-Role": "admin"}
    client.post(
        "/api/v1/governance/row-policies",
        json={
            "name": "Analyst sees East China",
            "model_id": "commerce",
            "role": "analyst",
            "filters": [{"field": "region", "operator": "eq", "value": "华东"}],
        },
        headers=admin_headers,
    )
    client.post(
        "/api/v1/governance/resource-policies",
        json={
            "name": "Mask net revenue for analyst",
            "resource_type": "metric",
            "resource_id": "net_revenue",
            "role": "analyst",
            "effect": "mask",
        },
        headers=admin_headers,
    )

    response = client.post(
        "/api/v1/semantic/query",
        json={
            "model_ids": [{"model_id": "commerce"}],
            "metrics": [{"metric_id": "net_revenue"}],
            "dimensions": [{"name": "channel"}],
            "order_by": [{"field": "net_revenue", "direction": "desc"}],
        },
        headers={"X-User-Id": "analyst@example.com", "X-Role": "analyst"},
    )

    assert response.status_code == 200
    result = response.json()
    assert {row["channel"] for row in result["rows"]} == {
        "线上",
        "门店",
        "分销",
        "第三方外卖",
    }
    assert {row["net_revenue"] for row in result["rows"]} == {"***"}
    run = client.get(f"/api/v1/query-runs/{result['query_run_id']}").json()
    assert run["spec"]["filters"][0]["field"] == "region"
    assert run["compiled_query"]["applied_policies"]


def test_warehouse_and_robot_execution_are_traceable(client: TestClient) -> None:
    created = client.post(
        "/api/v1/warehouse/models",
        json={
            "transformation_id": "channel_summary",
            "name": "渠道销售汇总",
            "sql_text": (
                "SELECT channel, SUM(paid_amount_cents) AS paid_cents "
                "FROM sales_fact GROUP BY channel"
            ),
            "output_table": "channel_summary",
        },
    )
    assert created.status_code == 200
    run = client.post("/api/v1/warehouse/models/channel_summary/run")
    assert run.status_code == 200
    assert run.json()["rows_written"] == 4

    robot_run = client.post(
        "/api/v1/robots/weekly_revenue_query/run",
        headers={"X-User-Id": "portal@bi-agent.local"},
    )
    assert robot_run.status_code == 200
    assert robot_run.json()["status"] == "succeeded"

    graph = client.get(
        "/api/v1/lineage/graph",
        params={"node_id": "table:channel_summary", "depth": 2},
    )
    assert graph.status_code == 200
    node_ids = {node["node_id"] for node in graph.json()["nodes"]}
    assert "transformation:channel_summary" in node_ids


def _parse_sse(body: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for frame in body.strip().split("\n\n"):
        data = "\n".join(
            line.removeprefix("data:").strip()
            for line in frame.splitlines()
            if line.startswith("data:")
        )
        if data:
            event = ChatStreamEvent.model_validate(json.loads(data))
            events.append(event.model_dump(mode="json", exclude_none=True))
    return events


def _completed_blocks(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [event["block"] for event in events if event["event"] == "block.completed"]
