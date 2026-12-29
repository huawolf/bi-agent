"""Encrypted, tenant-scoped platform settings."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from bi_contracts import (
    EmbeddingSettings,
    EmbeddingSettingsUpdateRequest,
    LlmSettings,
    LlmSettingsUpdateRequest,
)
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

llm_settings = Table(
    "llm_settings",
    metadata,
    Column("tenant_id", String(128), primary_key=True),
    Column("endpoint", String(2048)),
    Column("model", String(256)),
    Column("api_key_cipher", String(8192)),
    Column("api_key_hint", String(16)),
    Column("timeout_seconds", Float, nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("updated_by", String(320)),
)

embedding_settings = Table(
    "embedding_settings",
    metadata,
    Column("tenant_id", String(128), primary_key=True),
    Column("endpoint", String(2048)),
    Column("model", String(256)),
    Column("revision", String(256)),
    Column("dimension", Integer, nullable=False),
    Column("timeout_seconds", Float, nullable=False),
    Column("batch_size", Integer, nullable=False),
    Column("max_concurrency", Integer, nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("updated_by", String(320)),
)


@dataclass(frozen=True)
class LlmConnection:
    endpoint: str
    model: str
    api_key: str | None
    timeout_seconds: float


@dataclass(frozen=True)
class EmbeddingConnection:
    endpoint: str
    model: str
    revision: str
    dimension: int
    timeout_seconds: float
    batch_size: int
    max_concurrency: int


class PlatformSettingsService:
    """Persist platform settings and keep API keys write-only."""

    def __init__(self, engine: Engine, *, secret: str) -> None:
        if len(secret) < 16:
            raise ValueError("secret must contain at least 16 characters")
        self._engine = engine
        self._secret = secret.encode("utf-8")
        metadata.create_all(engine)

    def get_llm(self, tenant_id: str) -> LlmSettings:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    llm_settings.select().where(llm_settings.c.tenant_id == tenant_id)
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return LlmSettings(tenant_id=tenant_id)
        return LlmSettings(
            tenant_id=str(row["tenant_id"]),
            endpoint=row["endpoint"],
            model=row["model"],
            api_key_configured=bool(row["api_key_cipher"]),
            api_key_hint=row["api_key_hint"],
            timeout_seconds=float(row["timeout_seconds"]),
            enabled=bool(row["enabled"]),
            updated_at=row["updated_at"],
            updated_by=row["updated_by"],
        )

    def update_llm(
        self,
        tenant_id: str,
        request: LlmSettingsUpdateRequest,
        *,
        updated_by: str,
    ) -> LlmSettings:
        existing = self.get_llm(tenant_id)
        endpoint = (
            request.endpoint if request.endpoint is not None else existing.endpoint
        )
        model = request.model if request.model is not None else existing.model
        api_key_cipher: str | None = None
        api_key_hint = existing.api_key_hint
        if request.clear_api_key:
            api_key_hint = None
        elif request.api_key is not None and request.api_key.strip():
            api_key = request.api_key.strip()
            api_key_cipher = self._encrypt(api_key)
            api_key_hint = api_key[-4:] if len(api_key) > 4 else "***"
        elif existing.api_key_configured:
            api_key_cipher = self._get_cipher(tenant_id)
        now = datetime.now(timezone.utc)
        with Session(self._engine) as session:
            if existing.updated_at is None:
                session.execute(
                    llm_settings.insert().values(
                        tenant_id=tenant_id,
                        endpoint=endpoint,
                        model=model,
                        api_key_cipher=api_key_cipher,
                        api_key_hint=api_key_hint,
                        timeout_seconds=request.timeout_seconds,
                        enabled=request.enabled,
                        updated_at=now,
                        updated_by=updated_by,
                    )
                )
            else:
                session.execute(
                    llm_settings.update()
                    .where(llm_settings.c.tenant_id == tenant_id)
                    .values(
                        endpoint=endpoint,
                        model=model,
                        api_key_cipher=api_key_cipher,
                        api_key_hint=api_key_hint,
                        timeout_seconds=request.timeout_seconds,
                        enabled=request.enabled,
                        updated_at=now,
                        updated_by=updated_by,
                    )
                )
            session.commit()
        return self.get_llm(tenant_id)

    def get_llm_connection(
        self,
        tenant_id: str,
        *,
        fallback: LlmConnection | None = None,
    ) -> LlmConnection | None:
        settings = self.get_llm(tenant_id)
        if settings.updated_at is None:
            return fallback
        if not settings.enabled or not settings.endpoint or not settings.model:
            return None
        api_key = None
        if settings.api_key_configured:
            cipher = self._get_cipher(tenant_id)
            if cipher is not None:
                api_key = self._decrypt(cipher)
        return LlmConnection(
            endpoint=settings.endpoint,
            model=settings.model,
            api_key=api_key,
            timeout_seconds=settings.timeout_seconds,
        )

    def get_embedding(
        self,
        tenant_id: str,
        *,
        fallback: EmbeddingSettings | None = None,
    ) -> EmbeddingSettings:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    embedding_settings.select().where(
                        embedding_settings.c.tenant_id == tenant_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            if fallback is None:
                return EmbeddingSettings(tenant_id=tenant_id)
            return fallback.model_copy(update={"tenant_id": tenant_id})
        return EmbeddingSettings(
            tenant_id=str(row["tenant_id"]),
            endpoint=row["endpoint"],
            model=row["model"],
            revision=row["revision"],
            dimension=int(row["dimension"]),
            timeout_seconds=float(row["timeout_seconds"]),
            batch_size=int(row["batch_size"]),
            max_concurrency=int(row["max_concurrency"]),
            enabled=bool(row["enabled"]),
            updated_at=row["updated_at"],
            updated_by=row["updated_by"],
        )

    def update_embedding(
        self,
        tenant_id: str,
        request: EmbeddingSettingsUpdateRequest,
        *,
        updated_by: str,
        fallback: EmbeddingSettings | None = None,
    ) -> EmbeddingSettings:
        existing = self.get_embedding(tenant_id, fallback=fallback)
        now = datetime.now(timezone.utc)
        values = {
            "tenant_id": tenant_id,
            "endpoint": (
                request.endpoint if request.endpoint is not None else existing.endpoint
            ),
            "model": request.model if request.model is not None else existing.model,
            "revision": (
                request.revision if request.revision is not None else existing.revision
            ),
            "dimension": (
                request.dimension
                if request.dimension is not None
                else existing.dimension
            ),
            "timeout_seconds": (
                request.timeout_seconds
                if request.timeout_seconds is not None
                else existing.timeout_seconds
            ),
            "batch_size": (
                request.batch_size
                if request.batch_size is not None
                else existing.batch_size
            ),
            "max_concurrency": (
                request.max_concurrency
                if request.max_concurrency is not None
                else existing.max_concurrency
            ),
            "enabled": (
                request.enabled if request.enabled is not None else existing.enabled
            ),
            "updated_at": now,
            "updated_by": updated_by,
        }
        with Session(self._engine) as session:
            if existing.updated_at is None:
                session.execute(embedding_settings.insert().values(**values))
            else:
                session.execute(
                    embedding_settings.update()
                    .where(embedding_settings.c.tenant_id == tenant_id)
                    .values(**values)
                )
            session.commit()
        return self.get_embedding(tenant_id)

    def get_embedding_connection(
        self,
        tenant_id: str,
        *,
        fallback: EmbeddingConnection | None = None,
    ) -> EmbeddingConnection | None:
        settings = self.get_embedding(tenant_id)
        if settings.updated_at is None:
            return fallback
        if (
            not settings.enabled
            or not settings.endpoint
            or not settings.model
            or not settings.revision
        ):
            return None
        return EmbeddingConnection(
            endpoint=settings.endpoint,
            model=settings.model,
            revision=settings.revision,
            dimension=settings.dimension,
            timeout_seconds=settings.timeout_seconds,
            batch_size=settings.batch_size,
            max_concurrency=settings.max_concurrency,
        )

    def _get_cipher(self, tenant_id: str) -> str | None:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    llm_settings.select()
                    .with_only_columns(llm_settings.c.api_key_cipher)
                    .where(llm_settings.c.tenant_id == tenant_id)
                )
                .mappings()
                .one_or_none()
            )
        return None if row is None else row["api_key_cipher"]

    def _encrypt(self, value: str) -> str:
        plain = value.encode("utf-8")
        nonce = secrets.token_bytes(16)
        cipher = self._xor_stream(nonce, plain)
        tag = hmac.new(self._key(), nonce + cipher, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(nonce + tag + cipher).decode("ascii")

    def _decrypt(self, value: str) -> str:
        raw = base64.urlsafe_b64decode(value.encode("ascii"))
        nonce, tag, cipher = raw[:16], raw[16:48], raw[48:]
        expected = hmac.new(self._key(), nonce + cipher, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            raise ValueError("stored LLM credential failed integrity validation")
        return self._xor_stream(nonce, cipher).decode("utf-8")

    def _xor_stream(self, nonce: bytes, value: bytes) -> bytes:
        output = bytearray()
        for counter in range((len(value) + 31) // 32):
            block = hmac.new(
                self._key(),
                nonce + counter.to_bytes(4, "big"),
                hashlib.sha256,
            ).digest()
            output.extend(
                value[index] ^ block[index % 32]
                for index in range(
                    counter * 32,
                    min((counter + 1) * 32, len(value)),
                )
            )
        return bytes(output)

    def _key(self) -> bytes:
        return hashlib.sha256(self._secret + b"\0llm-settings-v1").digest()
