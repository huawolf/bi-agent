"""SQLite-backed local users and HMAC-signed bearer tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from bi_contracts import (
    AuthSession,
    ConflictError,
    LoginRequest,
    Principal,
    UnauthorizedError,
    UserAccount,
)
from pydantic import ValidationError
from sqlalchemy import JSON, Boolean, Column, DateTime, MetaData, String, Table
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("user_id", String(320), primary_key=True),
    Column("tenant_id", String(128), primary_key=True),
    Column("display_name", String(256), nullable=False),
    Column("password_hash", String(512), nullable=False),
    Column("roles", JSON, nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

_PASSWORD_ITERATIONS = 310_000


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _PASSWORD_ITERATIONS,
    )
    salt_text = base64.urlsafe_b64encode(salt).decode("ascii")
    digest_text = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"pbkdf2_sha256${_PASSWORD_ITERATIONS}${salt_text}${digest_text}"


def _verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_text, salt_text, expected_text = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected = base64.urlsafe_b64decode(expected_text.encode("ascii"))
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            int(iterations_text),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


class AuthService:
    """Manage local accounts and authenticate signed bearer tokens."""

    def __init__(
        self,
        engine: Engine,
        *,
        token_secret: str,
        token_ttl_seconds: int = 8 * 60 * 60,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if len(token_secret) < 16:
            raise ValueError("token_secret must contain at least 16 characters")
        if token_ttl_seconds <= 0:
            raise ValueError("token_ttl_seconds must be positive")
        self._engine = engine
        self._secret = token_secret.encode("utf-8")
        self._token_ttl = timedelta(seconds=token_ttl_seconds)
        self._clock = clock or _utc_now
        metadata.create_all(engine)

    def create_user(
        self,
        *,
        user_id: str,
        password: str,
        tenant_id: str = "default",
        roles: list[str] | None = None,
        display_name: str | None = None,
    ) -> Principal:
        principal = Principal(
            tenant_id=tenant_id,
            user_id=user_id,
            roles=roles or ["analyst"],
        )
        try:
            with Session(self._engine) as session:
                session.execute(
                    users.insert().values(
                        user_id=user_id,
                        tenant_id=tenant_id,
                        display_name=display_name or user_id,
                        password_hash=_hash_password(password),
                        roles=principal.roles,
                        enabled=True,
                        created_at=self._clock(),
                    )
                )
                session.commit()
        except Exception as exc:
            raise ConflictError(
                "user_already_exists",
                f"User {user_id} already exists in tenant {tenant_id}",
            ) from exc
        return principal

    def list_users(self, tenant_id: str = "default") -> list[UserAccount]:
        with Session(self._engine) as session:
            rows = (
                session.execute(
                    users.select()
                    .where(users.c.tenant_id == tenant_id)
                    .order_by(users.c.created_at, users.c.user_id)
                )
                .mappings()
                .all()
            )
        return [
            UserAccount(
                user_id=str(row["user_id"]),
                tenant_id=str(row["tenant_id"]),
                display_name=str(row["display_name"]),
                roles=[str(role) for role in row["roles"]],
                enabled=bool(row["enabled"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def login(self, request: LoginRequest) -> AuthSession:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    users.select().where(
                        (users.c.user_id == request.user_id)
                        & (users.c.tenant_id == request.tenant_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if (
            row is None
            or not bool(row["enabled"])
            or not _verify_password(request.password, str(row["password_hash"]))
        ):
            raise UnauthorizedError(
                "invalid_credentials",
                "User ID, password, or tenant is incorrect",
            )
        principal = Principal(
            tenant_id=str(row["tenant_id"]),
            user_id=str(row["user_id"]),
            roles=[str(role) for role in row["roles"]],
        )
        now = self._clock()
        expires_at = now + self._token_ttl
        return AuthSession(
            access_token=self._issue_token(principal, now, expires_at),
            expires_at=expires_at,
            principal=principal,
        )

    def authenticate(self, token: str) -> Principal:
        try:
            encoded_payload, encoded_signature = token.split(".", 1)
            payload_bytes = _decode_urlsafe(encoded_payload)
            signature = _decode_urlsafe(encoded_signature)
            expected = hmac.new(
                self._secret,
                payload_bytes,
                hashlib.sha256,
            ).digest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError("invalid token signature")
            payload = json.loads(payload_bytes.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("invalid token payload")
            expires_at = datetime.fromtimestamp(float(payload["exp"]), timezone.utc)
            if expires_at <= self._clock():
                raise ValueError("expired token")
            return Principal.model_validate(
                {
                    "tenant_id": payload["tenant_id"],
                    "user_id": payload["user_id"],
                    "roles": payload["roles"],
                }
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise UnauthorizedError(
                "invalid_token",
                "Access token is invalid or expired",
            ) from exc

    def _issue_token(
        self,
        principal: Principal,
        issued_at: datetime,
        expires_at: datetime,
    ) -> str:
        payload = {
            "user_id": principal.user_id,
            "tenant_id": principal.tenant_id,
            "roles": principal.roles,
            "iat": int(issued_at.timestamp()),
            "exp": int(expires_at.timestamp()),
        }
        payload_bytes = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        signature = hmac.new(self._secret, payload_bytes, hashlib.sha256).digest()
        return f"{_encode_urlsafe(payload_bytes)}.{_encode_urlsafe(signature)}"


def _encode_urlsafe(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode_urlsafe(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))
