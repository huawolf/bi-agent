"""Identity context and query-governance contracts."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bi_contracts.query import QuerySpec
from bi_contracts.semantic import FilterExpr, Identifier


class Principal(BaseModel):
    tenant_id: str = "default"
    user_id: str
    roles: list[str] = Field(default_factory=lambda: ["analyst"])

    @property
    def is_admin(self) -> bool:
        return "admin" in self.roles

    @property
    def is_data_admin(self) -> bool:
        return bool({"admin", "data_steward"} & set(self.roles))


class PolicyResourceType(str, Enum):
    SEMANTIC_MODEL = "semantic_model"
    METRIC = "metric"
    DIMENSION = "dimension"


class PolicyEffect(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    MASK = "mask"


class AccessCapability(str, Enum):
    DISCOVER = "discover"
    USE = "use"
    MANAGE = "manage"


class AccessSubjectType(str, Enum):
    USER = "user"
    GROUP = "group"


class AccessGrantEffect(str, Enum):
    ALLOW = "allow"
    DENY = "deny"


class ResourcePolicyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=256)
    resource_type: PolicyResourceType
    resource_id: Identifier
    role: str = Field(min_length=1, max_length=64)
    action: str = "read"
    effect: PolicyEffect = PolicyEffect.ALLOW
    enabled: bool = True


class ResourcePolicy(ResourcePolicyCreateRequest):
    policy_id: str
    created_at: datetime


class RowPolicyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=256)
    model_id: Identifier
    role: str = Field(min_length=1, max_length=64)
    filters: list[FilterExpr] = Field(min_length=1)
    enabled: bool = True


class RowPolicy(RowPolicyCreateRequest):
    policy_id: str
    created_at: datetime


class AccessGroupCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: Identifier | None = None
    name: str = Field(min_length=1, max_length=128)
    description: str = ""


class AccessGroup(BaseModel):
    group_id: str
    tenant_id: str
    name: str
    description: str = ""
    created_at: datetime


class AccessGroupMemberCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=320)


class AccessGroupMember(BaseModel):
    group_id: str
    user_id: str
    tenant_id: str
    added_at: datetime


class DataAccessGrantCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: AccessSubjectType
    subject_id: str = Field(min_length=1, max_length=320)
    resource_type: PolicyResourceType
    resource_id: Identifier
    parent_model_id: Identifier | None = None
    capability: AccessCapability = AccessCapability.USE
    effect: AccessGrantEffect = AccessGrantEffect.ALLOW
    inherit_children: bool = False
    expires_at: datetime | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def validate_scope(self) -> "DataAccessGrantCreateRequest":
        if (
            self.resource_type is PolicyResourceType.SEMANTIC_MODEL
            and self.parent_model_id is not None
        ):
            raise ValueError("semantic model grants cannot have parent_model_id")
        if (
            self.resource_type is not PolicyResourceType.SEMANTIC_MODEL
            and self.inherit_children
        ):
            raise ValueError("only semantic model grants can inherit children")
        return self


class DataAccessGrant(DataAccessGrantCreateRequest):
    grant_id: str
    tenant_id: str
    created_at: datetime
    created_by: str | None = None


class AccessRequirement(BaseModel):
    resource_type: PolicyResourceType
    resource_id: Identifier
    parent_model_id: Identifier | None = None
    capability: AccessCapability = AccessCapability.USE


class AccessDecision(BaseModel):
    requirement: AccessRequirement
    allowed: bool
    reason: str
    policy_ids: list[str] = Field(default_factory=list)


class EffectiveAccessSummary(BaseModel):
    user_id: str
    group_ids: list[str] = Field(default_factory=list)
    grants: list[DataAccessGrant] = Field(default_factory=list)


class QueryAccessDecision(BaseModel):
    effective_spec: QuerySpec
    applied_policy_ids: list[str] = Field(default_factory=list)
    masked_fields: dict[str, str] = Field(default_factory=dict)
