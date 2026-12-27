from collections.abc import Iterator
from pathlib import Path

import pytest
from bi_agent_api import create_app
from bi_agent_api.settings import Settings
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        control_database_url=f"sqlite:///{tmp_path / 'control.db'}",
        duckdb_path=tmp_path / "analytics.duckdb",
        auth_secret="test-secret-that-is-long-enough",
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_custom_dashboard_checks_each_viewers_data_permissions(
    client: TestClient,
) -> None:
    admin = {"X-User-Id": "portal@bi-agent.local", "X-Role": "admin"}
    viewer = {"X-User-Id": "viewer@example.com", "X-Role": "guest"}
    views = client.get("/api/v1/workspace/views", headers=admin).json()
    assert views
    revenue_view = next(
        item
        for item in views
        if item["query_spec"]["metrics"][0]["metric_id"] == "net_revenue"
    )

    created = client.post(
        "/api/v1/dashboards",
        headers=admin,
        json={
            "name": "华东每日收入",
            "folder": "经营分析",
            "visibility": "restricted",
            "audiences": [{"subject_type": "user", "subject_id": viewer["X-User-Id"]}],
            "widgets": [
                {
                    "view_id": revenue_view["view_id"],
                    "title": revenue_view["name"],
                    "column": 0,
                    "row": 0,
                    "width": 12,
                    "height": 5,
                }
            ],
        },
    )
    assert created.status_code == 200
    dashboard_id = created.json()["dashboard_id"]
    published = client.post(
        f"/api/v1/dashboards/{dashboard_id}/publish",
        headers=admin,
        json={"change_note": "initial"},
    )
    assert published.status_code == 200

    listed = client.get("/api/v1/custom-dashboards", headers=viewer)
    assert listed.status_code == 200
    summary = next(
        item for item in listed.json() if item["dashboard_id"] == dashboard_id
    )
    assert summary["accessible_widget_count"] == 0
    assert summary["total_widget_count"] == 1

    denied = client.get(
        f"/api/v1/custom-dashboards/{dashboard_id}",
        headers=viewer,
    )
    assert denied.status_code == 200
    widget = denied.json()["widgets"][0]
    assert widget["allowed"] is False
    assert widget["query_spec"] is None
    assert {item["resource_type"] for item in widget["denied_resources"]} == {
        "metric",
        "dimension",
    }

    for resource_type, resource_id in [
        ("metric", "net_revenue"),
        ("dimension", "channel"),
    ]:
        grant = client.post(
            "/api/v1/governance/access-grants",
            headers=admin,
            json={
                "subject_type": "user",
                "subject_id": viewer["X-User-Id"],
                "resource_type": resource_type,
                "resource_id": resource_id,
                "capability": "use",
                "effect": "allow",
            },
        )
        assert grant.status_code == 200

    allowed = client.get(
        f"/api/v1/custom-dashboards/{dashboard_id}",
        headers=viewer,
    )
    assert allowed.status_code == 200
    widget = allowed.json()["widgets"][0]
    assert widget["allowed"] is True
    assert widget["query_spec"]["metrics"][0]["metric_id"] == "net_revenue"

    query = client.post(
        "/api/v1/semantic/query",
        headers=viewer,
        json=widget["query_spec"],
    )
    assert query.status_code == 200
    assert query.json()["rows"]


def test_personal_dashboard_settings_are_saved_per_user_and_filtered(
    client: TestClient,
) -> None:
    admin = {
        "X-User-Id": "portal@bi-agent.local",
        "X-Role": "admin",
    }
    other_user = {
        "X-User-Id": "marketing@bi-agent.local",
        "X-Role": "business_user",
    }

    initial = client.get("/api/v1/personal-dashboard/settings", headers=admin)
    assert initial.status_code == 200
    assert initial.json()["configured"] is False
    assert initial.json()["dashboard_ids"] == []

    dashboards = client.get("/api/v1/custom-dashboards", headers=admin).json()
    robots = client.get(
        "/api/v1/robots?available=true",
        headers=admin,
    ).json()
    dashboard_id = dashboards[0]["dashboard_id"]
    robot_id = robots[0]["robot_id"]

    updated = client.put(
        "/api/v1/personal-dashboard/settings",
        headers=admin,
        json={
            "dashboard_ids": [dashboard_id, dashboard_id, "missing-dashboard"],
            "robot_ids": [robot_id, "missing-robot"],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["configured"] is True
    assert updated.json()["dashboard_ids"] == [dashboard_id]
    assert updated.json()["robot_ids"] == [robot_id]

    stored = client.get("/api/v1/personal-dashboard/settings", headers=admin)
    assert stored.json()["dashboard_ids"] == [dashboard_id]
    assert stored.json()["robot_ids"] == [robot_id]

    other = client.get(
        "/api/v1/personal-dashboard/settings",
        headers=other_user,
    )
    assert other.status_code == 200
    assert other.json()["configured"] is False
    assert other.json()["dashboard_ids"] == []


def test_whole_domain_grant_inherits_dashboard_assets_and_keeps_deny_priority(
    client: TestClient,
) -> None:
    admin = {"X-User-Id": "portal@bi-agent.local", "X-Role": "admin"}
    viewer = {"X-User-Id": "domain-viewer@example.com", "X-Role": "guest"}
    views = client.get("/api/v1/workspace/views", headers=admin).json()
    revenue_view = next(
        item
        for item in views
        if item["query_spec"]["metrics"][0]["metric_id"] == "net_revenue"
    )
    created = client.post(
        "/api/v1/dashboards",
        headers=admin,
        json={
            "name": "业务域继承验证",
            "folder": "经营分析",
            "visibility": "restricted",
            "audiences": [{"subject_type": "user", "subject_id": viewer["X-User-Id"]}],
            "widgets": [
                {
                    "view_id": revenue_view["view_id"],
                    "title": revenue_view["name"],
                    "column": 0,
                    "row": 0,
                    "width": 12,
                    "height": 5,
                }
            ],
        },
    )
    assert created.status_code == 200
    dashboard_id = created.json()["dashboard_id"]
    published = client.post(
        f"/api/v1/dashboards/{dashboard_id}/publish",
        headers=admin,
        json={"change_note": "initial"},
    )
    assert published.status_code == 200

    domain_grant = client.post(
        "/api/v1/governance/access-grants",
        headers=admin,
        json={
            "subject_type": "user",
            "subject_id": viewer["X-User-Id"],
            "resource_type": "semantic_model",
            "resource_id": "commerce",
            "capability": "use",
            "effect": "allow",
            "inherit_children": True,
        },
    )
    assert domain_grant.status_code == 200

    inherited = client.get(
        f"/api/v1/custom-dashboards/{dashboard_id}",
        headers=viewer,
    )
    assert inherited.status_code == 200
    assert inherited.json()["widgets"][0]["allowed"] is True

    denied_metric = client.post(
        "/api/v1/governance/access-grants",
        headers=admin,
        json={
            "subject_type": "user",
            "subject_id": viewer["X-User-Id"],
            "resource_type": "metric",
            "resource_id": "net_revenue",
            "parent_model_id": "commerce",
            "capability": "use",
            "effect": "deny",
        },
    )
    assert denied_metric.status_code == 200

    denied = client.get(
        f"/api/v1/custom-dashboards/{dashboard_id}",
        headers=viewer,
    )
    assert denied.status_code == 200
    widget = denied.json()["widgets"][0]
    assert widget["allowed"] is False
    assert widget["denied_resources"][0]["resource_id"] == "net_revenue"

    forbidden_revoke = client.delete(
        f"/api/v1/governance/access-grants/{denied_metric.json()['grant_id']}",
        headers=viewer,
    )
    assert forbidden_revoke.status_code == 403

    revoked_deny = client.delete(
        f"/api/v1/governance/access-grants/{denied_metric.json()['grant_id']}",
        headers=admin,
    )
    assert revoked_deny.status_code == 204
    inherited_again = client.get(
        f"/api/v1/custom-dashboards/{dashboard_id}",
        headers=viewer,
    )
    assert inherited_again.json()["widgets"][0]["allowed"] is True

    revoked_domain = client.delete(
        f"/api/v1/governance/access-grants/{domain_grant.json()['grant_id']}",
        headers=admin,
    )
    assert revoked_domain.status_code == 204
    denied_after_revoke = client.get(
        f"/api/v1/custom-dashboards/{dashboard_id}",
        headers=viewer,
    )
    assert denied_after_revoke.status_code == 200
    assert denied_after_revoke.json()["widgets"][0]["allowed"] is False


def test_access_group_grants_are_resolved_for_members(client: TestClient) -> None:
    admin = {"X-User-Id": "admin@example.com", "X-Role": "admin"}
    member = {"X-User-Id": "member@example.com", "X-Role": "guest"}
    group = client.post(
        "/api/v1/governance/groups",
        headers=admin,
        json={"group_id": "east_ops", "name": "华东运营组"},
    )
    assert group.status_code == 200
    added = client.post(
        "/api/v1/governance/groups/east_ops/members",
        headers=admin,
        json={"user_id": member["X-User-Id"]},
    )
    assert added.status_code == 200
    granted = client.post(
        "/api/v1/governance/access-grants",
        headers=admin,
        json={
            "subject_type": "group",
            "subject_id": "east_ops",
            "resource_type": "metric",
            "resource_id": "order_count",
            "capability": "use",
            "effect": "allow",
        },
    )
    assert granted.status_code == 200

    effective = client.get("/api/v1/governance/me", headers=member)
    assert effective.status_code == 200
    assert effective.json()["group_ids"] == ["east_ops"]
    assert effective.json()["grants"][0]["resource_id"] == "order_count"

    query = client.post(
        "/api/v1/semantic/query",
        headers=member,
        json={
            "model_ids": [{"model_id": "commerce"}],
            "metrics": [{"metric_id": "order_count"}],
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "limit": 10,
        },
    )
    assert query.status_code == 200


def test_seeded_groups_support_allow_deny_and_expiring_user_grants(
    client: TestClient,
) -> None:
    ops = {
        "X-User-Id": "ops-east@bi-agent.local",
        "X-Role": "business_user",
    }
    regional = {
        "X-User-Id": "regional-viewer@bi-agent.local",
        "X-Role": "business_user",
    }

    def query(metric_id: str, model_id: str, dimension: str) -> int:
        response = client.post(
            "/api/v1/semantic/query",
            headers=ops,
            json={
                "model_ids": [{"model_id": model_id}],
                "metrics": [{"metric_id": metric_id}],
                "dimensions": [{"name": dimension}],
                "filters": [],
                "order_by": [],
                "limit": 20,
            },
        )
        return response.status_code

    assert query("net_revenue", "commerce", "channel") == 200
    assert query("refund_amount", "commerce", "channel") == 403
    assert query("waste_rate", "supply_chain", "product_category") == 200

    denied = client.post(
        "/api/v1/semantic/query",
        headers=regional,
        json={
            "model_ids": [{"model_id": "commerce"}],
            "metrics": [{"metric_id": "gross_margin_rate"}],
            "dimensions": [{"name": "channel"}],
            "filters": [],
            "order_by": [],
            "limit": 20,
        },
    )
    assert denied.status_code == 403

    expiring_user_grant = client.post(
        "/api/v1/semantic/query",
        headers=regional,
        json={
            "model_ids": [{"model_id": "marketing"}],
            "metrics": [{"metric_id": "page_view_count"}],
            "dimensions": [{"name": "campaign_type"}],
            "filters": [],
            "order_by": [],
            "limit": 20,
        },
    )
    assert expiring_user_grant.status_code == 200


def test_llm_settings_are_admin_only_and_never_return_plaintext(
    client: TestClient,
) -> None:
    admin = {"X-User-Id": "admin@example.com", "X-Role": "admin"}
    analyst = {"X-User-Id": "analyst@example.com", "X-Role": "analyst"}
    forbidden = client.get("/api/v1/admin/settings/llm", headers=analyst)
    assert forbidden.status_code == 403
    unavailable = client.get("/api/v1/chat/availability", headers=analyst)
    assert unavailable.status_code == 200
    assert unavailable.json()["available"] is False

    updated = client.put(
        "/api/v1/admin/settings/llm",
        headers=admin,
        json={
            "endpoint": "https://llm.example.com/v1",
            "model": "bi-planner",
            "api_key": "super-secret-key-9876",
            "timeout_seconds": 45,
            "enabled": True,
        },
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["api_key_configured"] is True
    assert body["api_key_hint"] == "9876"
    assert "super-secret-key-9876" not in str(body)

    loaded = client.get("/api/v1/admin/settings/llm", headers=admin)
    assert loaded.status_code == 200
    assert "super-secret-key-9876" not in loaded.text
    assert loaded.json()["endpoint"] == "https://llm.example.com/v1"

    available = client.get("/api/v1/chat/availability", headers=analyst)
    assert available.status_code == 200
    assert available.json()["available"] is True

    disabled = client.put(
        "/api/v1/admin/settings/llm",
        headers=admin,
        json={
            "endpoint": "https://llm.example.com/v1",
            "model": "bi-planner",
            "timeout_seconds": 45,
            "enabled": False,
        },
    )
    assert disabled.status_code == 200
    assert (
        client.get("/api/v1/chat/availability", headers=analyst).json()["available"]
        is False
    )


def test_metric_designer_publishes_business_metadata_and_compatibility(
    client: TestClient,
) -> None:
    admin = {"X-User-Id": "admin@example.com", "X-Role": "admin"}
    draft = client.post(
        "/api/v1/metrics",
        headers=admin,
        json={
            "metric_id": "campaign_profit",
            "definition": {
                "model_id": "commerce",
                "name": "毛利额",
                "display_name": "毛利",
                "english_name": "Gross profit",
                "synonyms": ["毛利", "GP"],
                "description": "支付金额扣除退款后的业务毛利",
                "formula_description": "按有效订单汇总净额",
                "aggregation": "sum",
                "expression": "paid_amount_cents / 100.0",
                "owner": "finance",
                "approver": "data_steward",
                "domain": "commerce",
                "business_line": "零售电商",
                "tags": ["经营", "利润"],
                "tier": "核心",
                "precision": 2,
                "additivity": "additive",
                "supported_dimensions": ["channel"],
            },
        },
    )
    assert draft.status_code == 200
    published = client.post(
        "/api/v1/metrics/campaign_profit/publish",
        headers=admin,
        json={
            "expected_revision": draft.json()["draft_revision"],
            "change_note": "首版",
        },
    )
    assert published.status_code == 200
    definition = published.json()["definition"]
    assert definition["display_name"] == "毛利"
    assert definition["precision"] == 2
    assert definition["supported_dimensions"] == ["channel"]

    incompatible = client.post(
        "/api/v1/semantic/query",
        headers=admin,
        json={
            "model_ids": [{"model_id": "commerce"}],
            "metrics": [{"metric_id": "campaign_profit"}],
            "dimensions": [{"name": "region"}],
            "filters": [],
            "order_by": [],
            "limit": 10,
        },
    )
    assert incompatible.status_code == 400
    assert incompatible.json()["error"]["code"] == "metric_dimension_incompatible"
