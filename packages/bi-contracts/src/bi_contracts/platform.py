"""Tenant-level platform settings contracts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LlmSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint: str | None = Field(default=None, max_length=2048)
    model: str | None = Field(default=None, max_length=256)
    api_key: str | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False
    timeout_seconds: float = Field(default=30.0, gt=0, le=600)
    enabled: bool = True

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().rstrip("/")
        if not normalized:
            return None
        if not normalized.startswith(("http://", "https://")):
            raise ValueError("endpoint must use http or https")
        return normalized

    @field_validator("model")
    @classmethod
    def normalize_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class LlmSettings(BaseModel):
    tenant_id: str
    endpoint: str | None = None
    model: str | None = None
    api_key_configured: bool = False
    api_key_hint: str | None = None
    timeout_seconds: float = 30.0
    enabled: bool = True
    updated_at: datetime | None = None
    updated_by: str | None = None


class EmbeddingSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint: str | None = Field(default=None, max_length=2048)
    model: str | None = Field(default=None, max_length=256)
    revision: str | None = Field(default=None, max_length=256)
    dimension: int | None = Field(default=None, ge=1, le=16384)
    timeout_seconds: float | None = Field(default=None, gt=0, le=600)
    batch_size: int | None = Field(default=None, ge=1, le=1024)
    max_concurrency: int | None = Field(default=None, ge=1, le=64)
    enabled: bool | None = None

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().rstrip("/")
        if not normalized:
            return None
        if not normalized.startswith(("http://", "https://")):
            raise ValueError("endpoint must use http or https")
        return normalized

    @field_validator("model", "revision")
    @classmethod
    def normalize_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class EmbeddingSettings(BaseModel):
    tenant_id: str
    endpoint: str | None = None
    model: str | None = None
    revision: str | None = None
    dimension: int = 1024
    timeout_seconds: float = 8.0
    batch_size: int = 32
    max_concurrency: int = 3
    enabled: bool = True
    updated_at: datetime | None = None
    updated_by: str | None = None
