"""Local login sessions and authenticated principal contracts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bi_contracts.governance import Principal


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=256)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)


class AuthSession(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    principal: Principal


class UserAccount(BaseModel):
    user_id: str
    tenant_id: str
    display_name: str
    roles: list[str]
    enabled: bool
    created_at: datetime
