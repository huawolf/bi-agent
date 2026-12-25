from datetime import datetime, timedelta, timezone
from pathlib import Path

from bi_contracts import (
    AccessCapability,
    AccessGrantEffect,
    AccessGroupCreateRequest,
    AccessGroupMemberCreateRequest,
    AccessRequirement,
    AccessSubjectType,
    DataAccessGrantCreateRequest,
    DimensionSelection,
    FilterExpr,
    FilterOperator,
    MetricRef,
    ModelRef,
    PolicyEffect,
    PolicyResourceType,
    Principal,
    QuerySpec,
    ResourcePolicyCreateRequest,
    RowPolicyCreateRequest,
)
from bi_governance import GovernanceService
from sqlalchemy import create_engine


def test_query_governance_injects_rows_and_masks_metrics(tmp_path: Path) -> None:
    service = GovernanceService(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    service.create_resource_policy(
        ResourcePolicyCreateRequest(
            name="Analyst model access",
            resource_type=PolicyResourceType.SEMANTIC_MODEL,
            resource_id="commerce",
            role="analyst",
            effect=PolicyEffect.ALLOW,
        )
    )
    service.create_resource_policy(
        ResourcePolicyCreateRequest(
            name="Mask revenue",
            resource_type=PolicyResourceType.METRIC,
            resource_id="net_revenue",
            role="analyst",
            effect=PolicyEffect.MASK,
        )
    )
    service.create_resource_policy(
        ResourcePolicyCreateRequest(
            name="Analyst channel access",
            resource_type=PolicyResourceType.DIMENSION,
            resource_id="channel",
            role="analyst",
            effect=PolicyEffect.ALLOW,
        )
    )
    service.create_row_policy(
        RowPolicyCreateRequest(
            name="East China only",
            model_id="commerce",
            role="analyst",
            filters=[
                FilterExpr(
                    field="region",
                    operator=FilterOperator.EQ,
                    value="华东",
                )
            ],
        )
    )
    spec = QuerySpec(
        model_ids=[ModelRef(model_id="commerce")],
        metrics=[MetricRef(metric_id="net_revenue")],
        dimensions=[DimensionSelection(name="channel")],
    )
    decision = service.evaluate(
        spec,
        Principal(user_id="analyst", roles=["analyst"]),
    )

    assert decision.effective_spec.filters[0].field == "region"
    assert decision.masked_fields == {"net_revenue": "***"}
    assert len(decision.applied_policy_ids) == 4


def test_group_grant_expiry_is_checked_at_query_time(tmp_path: Path) -> None:
    service = GovernanceService(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    service.create_group(
        AccessGroupCreateRequest(group_id="analysts", name="Analysts"),
        tenant_id="default",
    )
    service.add_group_member(
        "analysts",
        AccessGroupMemberCreateRequest(user_id="lin@example.com"),
        tenant_id="default",
    )
    requirement = AccessRequirement(
        resource_type=PolicyResourceType.METRIC,
        resource_id="net_revenue",
        capability=AccessCapability.USE,
    )
    principal = Principal(user_id="lin@example.com", roles=["guest"])

    service.create_access_grant(
        DataAccessGrantCreateRequest(
            subject_type=AccessSubjectType.USER,
            subject_id="lin@example.com",
            resource_type=PolicyResourceType.METRIC,
            resource_id="net_revenue",
            capability=AccessCapability.USE,
            effect=AccessGrantEffect.ALLOW,
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        ),
        tenant_id="default",
    )
    assert service.check_access(principal, [requirement])[0].allowed is False

    service.create_access_grant(
        DataAccessGrantCreateRequest(
            subject_type=AccessSubjectType.GROUP,
            subject_id="analysts",
            resource_type=PolicyResourceType.METRIC,
            resource_id="net_revenue",
            capability=AccessCapability.USE,
            effect=AccessGrantEffect.ALLOW,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        ),
        tenant_id="default",
    )
    assert service.check_access(principal, [requirement])[0].allowed is True

    service.create_access_grant(
        DataAccessGrantCreateRequest(
            subject_type=AccessSubjectType.USER,
            subject_id="lin@example.com",
            resource_type=PolicyResourceType.METRIC,
            resource_id="net_revenue",
            capability=AccessCapability.USE,
            effect=AccessGrantEffect.DENY,
        ),
        tenant_id="default",
    )
    assert service.check_access(principal, [requirement])[0].allowed is False
