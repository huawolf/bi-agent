from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from bi_contracts import LoginRequest, UnauthorizedError
from bi_platform import AuthService
from sqlalchemy import create_engine


def test_password_login_bearer_token_and_expiry(tmp_path: Path) -> None:
    now = [datetime(2026, 12, 25, 1, 0, tzinfo=timezone.utc)]
    service = AuthService(
        create_engine(f"sqlite:///{tmp_path / 'control.db'}"),
        token_secret="test-secret-that-is-long-enough",
        token_ttl_seconds=60,
        clock=lambda: now[0],
    )
    service.create_user(
        user_id="analyst@example.com",
        password="correct horse battery staple",
        roles=["analyst"],
        tenant_id="tenant-a",
    )

    session = service.login(
        LoginRequest(
            user_id="analyst@example.com",
            password="correct horse battery staple",
            tenant_id="tenant-a",
        )
    )

    assert session.principal.user_id == "analyst@example.com"
    assert session.principal.tenant_id == "tenant-a"
    assert service.authenticate(session.access_token) == session.principal

    now[0] += timedelta(seconds=61)
    with pytest.raises(UnauthorizedError) as error:
        service.authenticate(session.access_token)
    assert error.value.code == "invalid_token"


def test_wrong_password_and_tenant_are_rejected(tmp_path: Path) -> None:
    service = AuthService(
        create_engine(f"sqlite:///{tmp_path / 'control.db'}"),
        token_secret="test-secret-that-is-long-enough",
    )
    service.create_user(user_id="user@example.com", password="correct password")

    for request in [
        LoginRequest(user_id="user@example.com", password="wrong password"),
        LoginRequest(
            user_id="user@example.com",
            password="correct password",
            tenant_id="other-tenant",
        ),
    ]:
        with pytest.raises(UnauthorizedError) as error:
            service.login(request)
        assert error.value.code == "invalid_credentials"
