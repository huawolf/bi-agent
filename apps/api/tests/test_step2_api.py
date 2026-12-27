import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from bi_agent import DeterministicQuestionPlanner
from bi_agent_api import create_app
from bi_agent_api.demo import DEMO_COLUMN_NAMES
from bi_agent_api.settings import Settings
from bi_contracts import CatalogSnapshot, ChatStreamEvent, SavedView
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


def test_catalog_snapshot_is_available(client: TestClient) -> None:
    sources = client.get("/api/v1/catalog/datasources")
    snapshot = client.get("/api/v1/catalog/datasources/commerce/snapshot")

    assert sources.status_code == 200
    assert sources.json()[0]["data_source_id"] == "commerce"
    assert snapshot.status_code == 200
    parsed = CatalogSnapshot.model_validate(snapshot.json())
    tables = {table.table_name: table for table in parsed.tables}
    assert {
        "sales_fact",
        "fact_order",
        "fact_marketing",
        "fact_delivery",
        "fact_supply",
        "dim_customer",
        "dim_sku",
        "dim_warehouse",
    } <= set(tables)
    assert len(tables["sales_fact"].columns) == len(DEMO_COLUMN_NAMES)


def test_chat_stream_produces_table_chart_and_saved_workspace_view(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/chat/turns",
        json={
            "message": "按渠道查看上周净收入",
            "save_to_workspace": True,
        },
        headers={"X-User-Id": "analyst@example.com"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(response.text)
    event_types = [event["event"] for event in events]
    assert event_types[0] == "turn.started"
    assert "block.delta" in event_types
    assert event_types[-1] == "turn.completed"

    completed_blocks = [
        event["block"] for event in events if event["event"] == "block.completed"
    ]
    block_types = [block["block_type"] for block in completed_blocks]
    assert block_types == ["text", "table", "chart", "artifact_ref"]

    table = next(block for block in completed_blocks if block["block_type"] == "table")
    assert {row["channel"] for row in table["rows"]} == {
        "线上",
        "门店",
        "分销",
        "第三方外卖",
    }
    values = [row["net_revenue"] for row in table["rows"]]
    assert values == sorted(values, reverse=True)
    assert all(value > 0 for value in values)
    chart = next(block for block in completed_blocks if block["block_type"] == "chart")
    assert chart["chart"]["chart_type"] == "bar"
    assert chart["chart"]["title"] == "净收入（按销售渠道）"

    turn = events[-1]["response"]
    conversation = client.get(
        f"/api/v1/conversations/{turn['conversation_id']}",
        headers={"X-User-Id": "analyst@example.com"},
    )
    assert conversation.status_code == 200
    assert len(conversation.json()["turns"]) == 1

    views = client.get(
        "/api/v1/workspace/views",
        headers={"X-User-Id": "analyst@example.com"},
    )
    assert views.status_code == 200
    saved = SavedView.model_validate(views.json()[0])
    assert saved.name == "净收入（按销售渠道）"
    assert saved.query_spec.metrics[0].version == 1
    assert saved.metric_versions[0].citation == "metric::net_revenue@v1"


def test_workspace_endpoint_saves_chat_result_selected_in_portal(
    client: TestClient,
) -> None:
    chat_response = client.post(
        "/api/v1/chat/turns",
        json={"message": "按渠道查看上周净收入"},
        headers={"X-User-Id": "portal@bi-agent.local"},
    )
    events = _parse_sse(chat_response.text)
    turn = events[-1]["response"]
    chart = next(block for block in turn["blocks"] if block["block_type"] == "chart")

    save_response = client.post(
        "/api/v1/workspace/views",
        json={
            "name": chart["chart"]["title"],
            "query_spec": turn["query_spec"],
            "chart_spec": chart["chart"],
            "query_run_id": chart["query_run_id"],
        },
        headers={"X-User-Id": "portal@bi-agent.local"},
    )

    assert save_response.status_code == 200
    saved = SavedView.model_validate(save_response.json())
    assert saved.query_spec.metrics[0].metric_id == "net_revenue"
    assert saved.query_spec.metrics[0].version == 1
    assert saved.chart_spec.chart_type.value == "bar"
    assert saved.metric_versions[0].citation == "metric::net_revenue@v1"


def test_daily_revenue_trend_executes_end_to_end(client: TestClient) -> None:
    response = client.post(
        "/api/v1/chat/turns",
        json={"message": "最近7天每天净收入趋势"},
        headers={"X-User-Id": "analyst@example.com"},
    )

    assert response.status_code == 200
    events = _parse_sse(response.text)
    assert events[-1]["event"] == "turn.completed"
    turn = events[-1]["response"]
    assert len(turn["result"]["rows"]) == 7
    assert str(turn["result"]["rows"][0]["order_date"]).startswith("2026-12-19")
    chart = next(block for block in turn["blocks"] if block["block_type"] == "chart")
    assert chart["chart"]["chart_type"] == "line"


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
