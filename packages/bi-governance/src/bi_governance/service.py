"""Resource grants, access groups, row filters, and query governance."""

from collections.abc import Callable
from datetime import datetime, timezone
from uuid import uuid4

from bi_contracts import (
    AccessCapability,
    AccessDecision,
    AccessGrantEffect,
    AccessGroup,
    AccessGroupCreateRequest,
    AccessGroupMember,
    AccessGroupMemberCreateRequest,
    AccessRequirement,
    AccessSubjectType,
    BiAgentError,
    ConflictError,
    DataAccessGrant,
    DataAccessGrantCreateRequest,
    EffectiveAccessSummary,
    NotFoundError,
    PolicyEffect,
    PolicyResourceType,
    Principal,
    QueryAccessDecision,
    QuerySpec,
    ResourcePolicy,
    ResourcePolicyCreateRequest,
    RowPolicy,
    RowPolicyCreateRequest,
)
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    inspect,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

resource_policies = Table(
    "resource_policies",
    metadata,
    Column("policy_id", String(36), primary_key=True),
    Column("name", String(256), nullable=False),
    Column("resource_type", String(32), nullable=False),
    Column("resource_id", String(128), nullable=False),
    Column("role", String(64), nullable=False),
    Column("action", String(32), nullable=False),
    Column("effect", String(16), nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
row_policies = Table(
    "row_policies",
    metadata,
    Column("policy_id", String(36), primary_key=True),
    Column("name", String(256), nullable=False),
    Column("model_id", String(128), nullable=False),
    Column("role", String(64), nullable=False),
    Column("filters", JSON, nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
access_groups = Table(
    "access_groups",
    metadata,
    Column("tenant_id", String(128), primary_key=True),
    Column("group_id", String(128), primary_key=True),
    Column("name", String(128), nullable=False),
    Column("description", String(512), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
access_group_members = Table(
    "access_group_members",
    metadata,
    Column("tenant_id", String(128), primary_key=True),
    Column("group_id", String(128), primary_key=True),
    Column("user_id", String(320), primary_key=True),
    Column("added_at", DateTime(timezone=True), nullable=False),
)
data_access_grants = Table(
    "data_access_grants",
    metadata,
    Column("grant_id", String(36), primary_key=True),
    Column("tenant_id", String(128), nullable=False),
    Column("subject_type", String(16), nullable=False),
    Column("subject_id", String(320), nullable=False),
    Column("resource_type", String(32), nullable=False),
    Column("resource_id", String(128), nullable=False),
    Column("parent_model_id", String(128)),
    Column("capability", String(16), nullable=False),
    Column("effect", String(16), nullable=False),
    Column("inherit_children", Boolean, nullable=False, default=False),
    Column("expires_at", DateTime(timezone=True)),
    Column("enabled", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", String(320)),
)

DimensionResolver = Callable[[str, str], str]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class GovernanceService:
    """Persist policies and produce deterministic access decisions."""

    def __init__(
        self,
        engine: Engine,
        *,
        dimension_resolver: DimensionResolver | None = None,
    ) -> None:
        self.engine = engine
        self._dimension_resolver = dimension_resolver or (lambda _model, name: name)
        metadata.create_all(engine)
        self._migrate_access_grant_columns()

    def _migrate_access_grant_columns(self) -> None:
        with self.engine.begin() as connection:
            columns = {
                column["name"]
                for column in inspect(connection).get_columns("data_access_grants")
            }
            if "parent_model_id" not in columns:
                connection.execute(
                    text(
                        "ALTER TABLE data_access_grants "
                        "ADD COLUMN parent_model_id VARCHAR(128)"
                    )
                )
            if "inherit_children" not in columns:
                connection.execute(
                    text(
                        "ALTER TABLE data_access_grants "
                        "ADD COLUMN inherit_children BOOLEAN NOT NULL DEFAULT 0"
                    )
                )

    def create_resource_policy(
        self,
        request: ResourcePolicyCreateRequest,
    ) -> ResourcePolicy:
        policy = ResourcePolicy(
            **request.model_dump(),
            policy_id=str(uuid4()),
            created_at=utc_now(),
        )
        with Session(self.engine) as session:
            session.execute(
                resource_policies.insert().values(
                    policy_id=policy.policy_id,
                    name=policy.name,
                    resource_type=policy.resource_type.value,
                    resource_id=policy.resource_id,
                    role=policy.role,
                    action=policy.action,
                    effect=policy.effect.value,
                    enabled=policy.enabled,
                    created_at=policy.created_at,
                )
            )
            session.commit()
        return policy

    def list_resource_policies(self) -> list[ResourcePolicy]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    resource_policies.select().order_by(
                        resource_policies.c.resource_type,
                        resource_policies.c.resource_id,
                        resource_policies.c.role,
                    )
                )
                .mappings()
                .all()
            )
        return [
            ResourcePolicy.model_validate(
                {
                    "policy_id": row["policy_id"],
                    "name": row["name"],
                    "resource_type": row["resource_type"],
                    "resource_id": row["resource_id"],
                    "role": row["role"],
                    "action": row["action"],
                    "effect": row["effect"],
                    "enabled": bool(row["enabled"]),
                    "created_at": row["created_at"],
                }
            )
            for row in rows
        ]

    def create_row_policy(self, request: RowPolicyCreateRequest) -> RowPolicy:
        policy = RowPolicy(
            **request.model_dump(),
            policy_id=str(uuid4()),
            created_at=utc_now(),
        )
        with Session(self.engine) as session:
            session.execute(
                row_policies.insert().values(
                    policy_id=policy.policy_id,
                    name=policy.name,
                    model_id=policy.model_id,
                    role=policy.role,
                    filters=[item.model_dump(mode="json") for item in policy.filters],
                    enabled=policy.enabled,
                    created_at=policy.created_at,
                )
            )
            session.commit()
        return policy

    def list_row_policies(self) -> list[RowPolicy]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    row_policies.select().order_by(
                        row_policies.c.model_id,
                        row_policies.c.role,
                    )
                )
                .mappings()
                .all()
            )
        return [
            RowPolicy.model_validate(
                {
                    "policy_id": row["policy_id"],
                    "name": row["name"],
                    "model_id": row["model_id"],
                    "role": row["role"],
                    "filters": row["filters"],
                    "enabled": bool(row["enabled"]),
                    "created_at": row["created_at"],
                }
            )
            for row in rows
        ]

    def create_group(
        self,
        request: AccessGroupCreateRequest,
        *,
        tenant_id: str,
    ) -> AccessGroup:
        group = AccessGroup(
            group_id=request.group_id or f"group_{uuid4().hex[:10]}",
            tenant_id=tenant_id,
            name=request.name,
            description=request.description,
            created_at=utc_now(),
        )
        try:
            with Session(self.engine) as session:
                session.execute(
                    access_groups.insert().values(
                        tenant_id=group.tenant_id,
                        group_id=group.group_id,
                        name=group.name,
                        description=group.description,
                        created_at=group.created_at,
                    )
                )
                session.commit()
        except Exception as exc:
            raise ConflictError(
                "access_group_already_exists",
                f"Access group {group.group_id} already exists",
            ) from exc
        return group

    def list_groups(self, *, tenant_id: str) -> list[AccessGroup]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    access_groups.select()
                    .where(access_groups.c.tenant_id == tenant_id)
                    .order_by(access_groups.c.name)
                )
                .mappings()
                .all()
            )
        return [AccessGroup.model_validate(dict(row)) for row in rows]

    def add_group_member(
        self,
        group_id: str,
        request: AccessGroupMemberCreateRequest,
        *,
        tenant_id: str,
    ) -> AccessGroupMember:
        if group_id not in {
            item.group_id for item in self.list_groups(tenant_id=tenant_id)
        }:
            raise NotFoundError(
                "access_group_not_found", f"Access group {group_id} not found"
            )
        member = AccessGroupMember(
            group_id=group_id,
            user_id=request.user_id,
            tenant_id=tenant_id,
            added_at=utc_now(),
        )
        try:
            with Session(self.engine) as session:
                session.execute(
                    access_group_members.insert().values(
                        tenant_id=tenant_id,
                        group_id=group_id,
                        user_id=member.user_id,
                        added_at=member.added_at,
                    )
                )
                session.commit()
        except Exception:
            with Session(self.engine) as session:
                existing = (
                    session.execute(
                        access_group_members.select().where(
                            (access_group_members.c.tenant_id == tenant_id)
                            & (access_group_members.c.group_id == group_id)
                            & (access_group_members.c.user_id == member.user_id)
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
            if existing is not None:
                return AccessGroupMember.model_validate(dict(existing))
            raise
        return member

    def list_group_members(
        self, group_id: str, *, tenant_id: str
    ) -> list[AccessGroupMember]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    access_group_members.select()
                    .where(
                        (access_group_members.c.tenant_id == tenant_id)
                        & (access_group_members.c.group_id == group_id)
                    )
                    .order_by(access_group_members.c.user_id)
                )
                .mappings()
                .all()
            )
        return [AccessGroupMember.model_validate(dict(row)) for row in rows]

    def create_access_grant(
        self,
        request: DataAccessGrantCreateRequest,
        *,
        tenant_id: str,
        created_by: str | None = None,
    ) -> DataAccessGrant:
        grant = DataAccessGrant(
            **request.model_dump(),
            grant_id=str(uuid4()),
            tenant_id=tenant_id,
            created_at=utc_now(),
            created_by=created_by,
        )
        with Session(self.engine) as session:
            session.execute(
                data_access_grants.insert().values(
                    grant_id=grant.grant_id,
                    tenant_id=grant.tenant_id,
                    subject_type=grant.subject_type.value,
                    subject_id=grant.subject_id,
                    resource_type=grant.resource_type.value,
                    resource_id=grant.resource_id,
                    parent_model_id=grant.parent_model_id,
                    capability=grant.capability.value,
                    effect=grant.effect.value,
                    inherit_children=grant.inherit_children,
                    expires_at=grant.expires_at,
                    enabled=grant.enabled,
                    created_at=grant.created_at,
                    created_by=grant.created_by,
                )
            )
            session.commit()
        return grant

    def list_access_grants(self, *, tenant_id: str) -> list[DataAccessGrant]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    data_access_grants.select()
                    .where(data_access_grants.c.tenant_id == tenant_id)
                    .order_by(data_access_grants.c.created_at.desc())
                )
                .mappings()
                .all()
            )
        return [DataAccessGrant.model_validate(dict(row)) for row in rows]

    def revoke_access_grant(self, grant_id: str, *, tenant_id: str) -> None:
        condition = (data_access_grants.c.tenant_id == tenant_id) & (
            data_access_grants.c.grant_id == grant_id
        )
        with Session(self.engine) as session:
            existing = session.execute(
                data_access_grants.select()
                .with_only_columns(data_access_grants.c.grant_id)
                .where(condition)
            ).first()
            if existing is None:
                raise NotFoundError(
                    "access_grant_not_found",
                    f"Access grant {grant_id} not found",
                )
            session.execute(data_access_grants.delete().where(condition))
            session.commit()

    def effective_access(self, principal: Principal) -> EffectiveAccessSummary:
        group_ids = self._group_ids(principal)
        grants = [
            grant
            for grant in self.list_access_grants(tenant_id=principal.tenant_id)
            if self._is_active(grant)
            and (
                grant.subject_type is AccessSubjectType.USER
                and grant.subject_id == principal.user_id
                or grant.subject_type is AccessSubjectType.GROUP
                and grant.subject_id in group_ids
            )
        ]
        return EffectiveAccessSummary(
            user_id=principal.user_id,
            group_ids=group_ids,
            grants=grants,
        )

    def check_access(
        self,
        principal: Principal,
        requirements: list[AccessRequirement],
    ) -> list[AccessDecision]:
        unique: list[AccessRequirement] = []
        seen: set[tuple[PolicyResourceType, str, str | None, AccessCapability]] = set()
        for requirement in requirements:
            key = (
                requirement.resource_type,
                requirement.resource_id,
                requirement.parent_model_id,
                requirement.capability,
            )
            if key not in seen:
                seen.add(key)
                unique.append(requirement)
        if principal.is_data_admin:
            return [
                AccessDecision(
                    requirement=item,
                    allowed=True,
                    reason="data_administrator",
                )
                for item in unique
            ]
        group_ids = self._group_ids(principal)
        grants = self.list_access_grants(tenant_id=principal.tenant_id)
        role_rules = (
            self.list_resource_policies() if principal.tenant_id == "default" else []
        )
        return [
            self._decision_for(
                item,
                principal=principal,
                group_ids=group_ids,
                grants=grants,
                role_rules=role_rules,
            )
            for item in unique
        ]

    def requirements_for_query(self, spec: QuerySpec) -> list[AccessRequirement]:
        if not spec.model_ids:
            return []
        model_id = spec.model_ids[0].model_id
        requirements = [
            AccessRequirement(
                resource_type=PolicyResourceType.SEMANTIC_MODEL,
                resource_id=model_id,
                capability=AccessCapability.USE,
            ),
        ]
        requirements.extend(
            AccessRequirement(
                resource_type=PolicyResourceType.METRIC,
                resource_id=metric.metric_id,
                parent_model_id=model_id,
                capability=AccessCapability.USE,
            )
            for metric in spec.metrics
        )
        dimension_names = {item.name for item in spec.dimensions}
        dimension_names.update(item.field for item in spec.filters)
        if spec.time_range is not None and spec.time_range.field is not None:
            dimension_names.add(spec.time_range.field)
        requirements.extend(
            AccessRequirement(
                resource_type=PolicyResourceType.DIMENSION,
                resource_id=self._dimension_resolver(model_id, name),
                parent_model_id=model_id,
                capability=AccessCapability.USE,
            )
            for name in sorted(dimension_names)
        )
        return requirements

    def evaluate(
        self,
        spec: QuerySpec,
        principal: Principal,
    ) -> QueryAccessDecision:
        if principal.is_data_admin:
            return QueryAccessDecision(effective_spec=spec)

        applied: list[str] = []
        masks: dict[str, str] = {}
        decisions = self.check_access(
            principal,
            self.requirements_for_query(spec),
        )
        denied = [item for item in decisions if not item.allowed]
        if denied:
            first = denied[0]
            raise BiAgentError(
                "access_denied",
                f"No access to {first.requirement.resource_type.value}:"
                f"{first.requirement.resource_id}",
                status_code=403,
            )
        for decision in decisions:
            applied.extend(decision.policy_ids)

        model_id = spec.model_ids[0].model_id
        role_rules = (
            self.list_resource_policies() if principal.tenant_id == "default" else []
        )
        for metric in spec.metrics:
            if self._has_mask(
                role_rules,
                PolicyResourceType.METRIC,
                metric.metric_id,
                principal,
            ):
                masks[metric.metric_id] = "***"
        for dimension in spec.dimensions:
            resource_id = self._dimension_resolver(model_id, dimension.name)
            if self._has_mask(
                role_rules,
                PolicyResourceType.DIMENSION,
                resource_id,
                principal,
            ):
                masks[dimension.output_name] = "***"

        matching_row_policies = [
            policy
            for policy in self.list_row_policies()
            if policy.enabled
            and principal.tenant_id == "default"
            and policy.model_id == model_id
            and policy.role in principal.roles
        ]
        mandatory_filters = [
            filter_item
            for policy in matching_row_policies
            for filter_item in policy.filters
        ]
        applied.extend(policy.policy_id for policy in matching_row_policies)
        effective = (
            spec.model_copy(update={"filters": [*spec.filters, *mandatory_filters]})
            if mandatory_filters
            else spec
        )
        return QueryAccessDecision(
            effective_spec=effective,
            applied_policy_ids=list(dict.fromkeys(applied)),
            masked_fields=masks,
        )

    def _group_ids(self, principal: Principal) -> list[str]:
        with Session(self.engine) as session:
            rows = session.execute(
                access_group_members.select()
                .with_only_columns(access_group_members.c.group_id)
                .where(
                    (access_group_members.c.tenant_id == principal.tenant_id)
                    & (access_group_members.c.user_id == principal.user_id)
                )
                .order_by(access_group_members.c.group_id)
            ).all()
        return [str(row[0]) for row in rows]

    def _decision_for(
        self,
        requirement: AccessRequirement,
        *,
        principal: Principal,
        group_ids: list[str],
        grants: list[DataAccessGrant],
        role_rules: list[ResourcePolicy],
    ) -> AccessDecision:
        relevant_grants = [
            grant
            for grant in grants
            if self._is_active(grant)
            and grant.resource_type is requirement.resource_type
            and grant.resource_id == requirement.resource_id
            and self._grant_scope_matches(grant, requirement)
            and self._capability_satisfies(
                grant.capability,
                requirement.capability,
            )
        ]
        matching_grants = [
            grant
            for grant in relevant_grants
            if (
                grant.subject_type is AccessSubjectType.USER
                and grant.subject_id == principal.user_id
                or grant.subject_type is AccessSubjectType.GROUP
                and grant.subject_id in group_ids
            )
        ]
        relevant_rules = [
            rule
            for rule in role_rules
            if rule.enabled
            and rule.resource_type is requirement.resource_type
            and rule.resource_id == requirement.resource_id
            and rule.action == "read"
        ]
        matching_rules = [
            rule for rule in relevant_rules if rule.role in principal.roles
        ]

        inherited_grants = self._inherited_model_grants(
            grants,
            requirement,
            principal=principal,
            group_ids=group_ids,
        )

        denied_ids = (
            [
                grant.grant_id
                for grant in matching_grants
                if grant.effect is AccessGrantEffect.DENY
            ]
            + [
                grant.grant_id
                for grant in inherited_grants
                if grant.effect is AccessGrantEffect.DENY
            ]
            + [
                rule.policy_id
                for rule in matching_rules
                if rule.effect is PolicyEffect.DENY
            ]
        )
        if denied_ids:
            return AccessDecision(
                requirement=requirement,
                allowed=False,
                reason="explicit_deny",
                policy_ids=list(dict.fromkeys(denied_ids)),
            )

        allowed_ids = [
            grant.grant_id
            for grant in matching_grants
            if grant.effect is AccessGrantEffect.ALLOW
        ] + [
            rule.policy_id
            for rule in matching_rules
            if rule.effect in {PolicyEffect.ALLOW, PolicyEffect.MASK}
        ]
        if allowed_ids:
            reason = (
                "grant"
                if any(
                    grant.effect is AccessGrantEffect.ALLOW for grant in matching_grants
                )
                else "role"
            )
            return AccessDecision(
                requirement=requirement,
                allowed=True,
                reason=reason,
                policy_ids=list(dict.fromkeys(allowed_ids)),
            )

        inherited_allow_ids = [
            grant.grant_id
            for grant in inherited_grants
            if grant.effect is AccessGrantEffect.ALLOW
        ]
        if inherited_allow_ids:
            return AccessDecision(
                requirement=requirement,
                allowed=True,
                reason="model_inheritance",
                policy_ids=list(dict.fromkeys(inherited_allow_ids)),
            )

        if requirement.resource_type is PolicyResourceType.SEMANTIC_MODEL:
            return AccessDecision(
                requirement=requirement,
                allowed=True,
                reason="technical_dependency",
            )
        return AccessDecision(
            requirement=requirement,
            allowed=False,
            reason="no_matching_grant",
        )

    def _has_mask(
        self,
        rules: list[ResourcePolicy],
        resource_type: PolicyResourceType,
        resource_id: str,
        principal: Principal,
    ) -> bool:
        return any(
            rule.enabled
            and rule.resource_type is resource_type
            and rule.resource_id == resource_id
            and rule.action == "read"
            and rule.effect is PolicyEffect.MASK
            and rule.role in principal.roles
            for rule in rules
        )

    @staticmethod
    def _grant_scope_matches(
        grant: DataAccessGrant,
        requirement: AccessRequirement,
    ) -> bool:
        if requirement.resource_type is PolicyResourceType.SEMANTIC_MODEL:
            return grant.parent_model_id is None
        if grant.parent_model_id is None:
            return True
        if requirement.parent_model_id is None:
            return False
        return grant.parent_model_id == requirement.parent_model_id

    def _inherited_model_grants(
        self,
        grants: list[DataAccessGrant],
        requirement: AccessRequirement,
        *,
        principal: Principal,
        group_ids: list[str],
    ) -> list[DataAccessGrant]:
        if (
            requirement.resource_type is PolicyResourceType.SEMANTIC_MODEL
            or requirement.parent_model_id is None
        ):
            return []
        return [
            grant
            for grant in grants
            if self._is_active(grant)
            and grant.resource_type is PolicyResourceType.SEMANTIC_MODEL
            and grant.resource_id == requirement.parent_model_id
            and grant.inherit_children
            and self._capability_satisfies(
                grant.capability,
                requirement.capability,
            )
            and (
                grant.subject_type is AccessSubjectType.USER
                and grant.subject_id == principal.user_id
                or grant.subject_type is AccessSubjectType.GROUP
                and grant.subject_id in group_ids
            )
        ]

    @staticmethod
    def _capability_satisfies(
        granted: AccessCapability,
        required: AccessCapability,
    ) -> bool:
        if granted is AccessCapability.MANAGE:
            return True
        if granted is AccessCapability.USE:
            return required in {
                AccessCapability.USE,
                AccessCapability.DISCOVER,
            }
        return granted is required

    @staticmethod
    def _is_active(grant: DataAccessGrant) -> bool:
        if not grant.enabled:
            return False
        if grant.expires_at is None:
            return True
        expires_at = grant.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at > utc_now()
