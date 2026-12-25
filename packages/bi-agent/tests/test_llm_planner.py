import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bi_agent import DeterministicQuestionPlanner, OpenAICompatiblePlanner
from bi_contracts import (
    DataType,
    DimensionDefinition,
    MetricAggregation,
    MetricCreateRequest,
    MetricDefinition,
    MetricPublishRequest,
    QuerySpec,
    SemanticModelDefinition,
)
from bi_semantic import SemanticCatalog
from sqlalchemy import create_engine


def _catalog(tmp_path: Path) -> SemanticCatalog:
    catalog = SemanticCatalog(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    catalog.publish_model(
        SemanticModelDefinition(
            model_id="commerce",
            name="电商",
            dataset_name="commerce",
            table_name="sales_fact",
            default_time_dimension="order_date",
            timezone="Asia/Shanghai",
            dimensions=[
                DimensionDefinition(
                    name="order_date",
                    expression="order_date",
                    data_type=DataType.DATETIME,
                ),
                DimensionDefinition(name="channel", expression="channel"),
                DimensionDefinition(name="region", expression="region"),
            ],
        )
    )
    catalog.create_metric(
        MetricCreateRequest(
            metric_id="net_revenue",
            definition=MetricDefinition(
                model_id="commerce",
                name="净收入",
                aggregation=MetricAggregation.SUM,
                expression="net_amount_cents",
            ),
        )
    )
    catalog.publish_metric(
        "net_revenue",
        MetricPublishRequest(expected_revision=1),
    )
    return catalog


def _query_payload(*, metric_id: str = "net_revenue") -> dict[str, Any]:
    return {
        "model_ids": [{"model_id": "commerce"}],
        "metrics": [{"metric_id": metric_id}],
        "dimensions": [{"name": "channel"}],
        "filters": [],
        "time_range": {
            "start": "2026-12-14T00:00:00+08:00",
            "end": "2026-12-21T00:00:00+08:00",
            "timezone": "Asia/Shanghai",
        },
        "order_by": [{"field": metric_id, "direction": "desc"}],
        "limit": 100,
    }


def _comparison_payload() -> dict[str, Any]:
    return {
        "model_id": "commerce",
        "metric_id": "net_revenue",
        "dimension": {"name": "channel"},
        "current_time_range": {
            "start": "2026-12-14T00:00:00+08:00",
            "end": "2026-12-21T00:00:00+08:00",
            "timezone": "Asia/Shanghai",
        },
        "baseline_time_range": {
            "start": "2026-12-07T00:00:00+08:00",
            "end": "2026-12-14T00:00:00+08:00",
            "timezone": "Asia/Shanghai",
        },
        "filters": [],
        "top_n": 5,
    }


def _completion(content: dict[str, Any]) -> dict[str, Any]:
    return {
        "choices": [
            {
                "message": {
                    "content": json.dumps(content, ensure_ascii=False),
                }
            }
        ]
    }


def test_openai_compatible_planner_parses_query_revision_and_comparison(
    tmp_path: Path,
) -> None:
    responses = iter(
        [
            _completion(_query_payload()),
            _completion(_query_payload()),
            _completion(_comparison_payload()),
        ]
    )
    requests: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def transport(
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> dict[str, Any]:
        requests.append((url, payload, headers))
        return next(responses)

    planner = OpenAICompatiblePlanner(
        semantic_catalog=_catalog(tmp_path),
        base_url="http://model.local/v1/",
        model="bi-planner",
        api_key="test-secret",
        transport=transport,
    )

    spec = planner.plan("按渠道查看上周净收入")
    revised = planner.revise("只看门店", spec)
    comparison = planner.plan_comparison("为什么上周净收入变化")

    assert isinstance(spec, QuerySpec)
    assert spec.metrics[0].metric_id == "net_revenue"
    assert revised.time_range == spec.time_range
    assert comparison.metric_id == "net_revenue"
    assert comparison.dimension.name == "channel"
    assert len(requests) == 3
    assert requests[0][0] == "http://model.local/v1/chat/completions"
    assert requests[0][2]["Authorization"] == "Bearer test-secret"
    messages = requests[0][1]["messages"]
    assert "Never generate SQL" in messages[0]["content"]
    first_context = json.loads(messages[1]["content"])
    assert first_context["published_metrics"][0]["metric_id"] == "net_revenue"
    revision_context = json.loads(requests[1][1]["messages"][1]["content"])
    assert revision_context["current_query_spec"]["metrics"][0]["metric_id"] == (
        "net_revenue"
    )


def test_openai_compatible_planner_falls_back_on_unknown_metric(
    tmp_path: Path,
) -> None:
    def transport(
        _url: str,
        _payload: dict[str, Any],
        _headers: dict[str, str],
    ) -> dict[str, Any]:
        return _completion(_query_payload(metric_id="invented_metric"))

    fallback = DeterministicQuestionPlanner(
        clock=lambda: datetime(2026, 12, 25, tzinfo=timezone.utc).date()
    )
    planner = OpenAICompatiblePlanner(
        semantic_catalog=_catalog(tmp_path),
        base_url="http://model.local/v1",
        model="bi-planner",
        transport=transport,
        fallback=fallback,
    )

    spec = planner.plan("按渠道查看上周净收入")

    assert spec.metrics[0].metric_id == "net_revenue"
    assert spec.filters == []
    assert spec.time_range is not None
    assert spec.time_range.start.isoformat() == "2026-12-14T00:00:00+08:00"
