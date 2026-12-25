from collections.abc import Iterator
from pathlib import Path

import pytest
from bi_agent_api import create_app
from bi_agent_api.settings import Settings
from bi_contracts import AuthSession, Principal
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
    assert len(metrics.json()) == 37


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
