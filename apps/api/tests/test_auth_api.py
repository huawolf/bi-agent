from collections.abc import Iterator
from pathlib import Path

import pytest
from bi_agent_api import create_app
from bi_agent_api.settings import Settings
from bi_contracts import AuthSession, Principal, UserAccount
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        control_database_url=f"sqlite:///{tmp_path / 'control.db'}",
        duckdb_path=tmp_path / "analytics.duckdb",
        auth_secret="test-secret-that-is-long-enough",
        require_auth=True,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_login_issues_bearer_token_for_portal(client: TestClient) -> None:
    login = client.post(
        "/api/v1/auth/login",
        json={
            "user_id": "portal@bi-agent.local",
            "password": "bi-agent-demo",
        },
    )

    assert login.status_code == 200
    session = AuthSession.model_validate(login.json())
    headers = {"Authorization": f"Bearer {session.access_token}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    metrics = client.get("/api/v1/metrics", headers=headers)

    assert me.status_code == 200
    assert Principal.model_validate(me.json()).roles == ["admin", "analyst"]
    assert metrics.status_code == 200
    assert len(metrics.json()) == 92


def test_strict_auth_rejects_missing_and_trusted_headers(client: TestClient) -> None:
    missing = client.get("/api/v1/metrics")
    trusted_header = client.get(
        "/api/v1/metrics",
        headers={"X-User-Id": "analyst@example.com"},
    )

    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "authentication_required"
    assert trusted_header.status_code == 401


def test_bad_password_returns_stable_auth_error(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={
            "user_id": "portal@bi-agent.local",
            "password": "not-the-password",
        },
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_cors_preflight_allows_access_grant_revocation(
    client: TestClient,
) -> None:
    response = client.options(
        "/api/v1/governance/access-grants/example",
        headers={
            "Origin": "http://127.0.0.1:3101",
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert "DELETE" in response.headers["access-control-allow-methods"]


def test_demo_users_groups_members_and_grants_are_seeded(
    client: TestClient,
) -> None:
    ops_login = client.post(
        "/api/v1/auth/login",
        json={
            "user_id": "ops-east@bi-agent.local",
            "password": "bi-agent-demo",
        },
    )
    assert ops_login.status_code == 200
    ops_session = AuthSession.model_validate(ops_login.json())
    assert ops_session.principal.roles == ["business_user"]
    ops_headers = {"Authorization": f"Bearer {ops_session.access_token}"}
    effective = client.get("/api/v1/governance/me", headers=ops_headers)
    assert effective.status_code == 200
    assert set(effective.json()["group_ids"]) == {
        "east_operations",
        "fulfillment_operations",
        "supply_chain_operations",
    }
    assert any(
        grant["subject_type"] == "user" and grant["resource_id"] == "waste_rate"
        for grant in effective.json()["grants"]
    )

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "user_id": "portal@bi-agent.local",
            "password": "bi-agent-demo",
        },
    )
    admin = {
        "Authorization": f"Bearer {admin_login.json()['access_token']}",
    }
    users = client.get("/api/v1/admin/users", headers=admin)
    groups = client.get("/api/v1/governance/groups", headers=admin)
    grants = client.get("/api/v1/governance/access-grants", headers=admin)
    members = client.get(
        "/api/v1/governance/groups/east_operations/members",
        headers=admin,
    )

    assert users.status_code == 200
    assert {
        "portal@bi-agent.local",
        "ops-east@bi-agent.local",
        "marketing@bi-agent.local",
        "logistics@bi-agent.local",
        "supply@bi-agent.local",
        "regional-viewer@bi-agent.local",
    } == {UserAccount.model_validate(item).user_id for item in users.json()}
    assert groups.status_code == 200
    assert {item["group_id"] for item in groups.json()} == {
        "east_operations",
        "marketing_growth",
        "regional_viewers",
        "fulfillment_operations",
        "supply_chain_operations",
    }
    assert grants.status_code == 200
    assert any(item["subject_type"] == "group" for item in grants.json())
    assert any(item["subject_type"] == "user" for item in grants.json())
    assert any(item["effect"] == "deny" for item in grants.json())
    assert any(item["expires_at"] is not None for item in grants.json())
    assert members.status_code == 200
    assert {item["user_id"] for item in members.json()} == {
        "ops-east@bi-agent.local",
        "regional-viewer@bi-agent.local",
    }
