from pathlib import Path

import pytest
from bi_contracts import (
    ConflictError,
    DataType,
    DimensionDefinition,
    FilterExpr,
    FilterOperator,
    MetricAggregation,
    MetricCreateRequest,
    MetricDefinition,
    MetricDraftUpdate,
    MetricPublishRequest,
    MetricRef,
    MetricType,
    SemanticModelDefinition,
)
from bi_semantic import SemanticCatalog
from sqlalchemy import create_engine


def _catalog(tmp_path: Path) -> SemanticCatalog:
    engine = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    catalog = SemanticCatalog(engine)
    catalog.publish_model(
        SemanticModelDefinition(
            model_id="orders",
            name="Orders",
            dataset_name="commerce",
            table_name="orders_fact",
            default_time_dimension="order_date",
            dimensions=[
                DimensionDefinition(name="channel", expression="channel"),
                DimensionDefinition(
                    name="order_date",
                    expression="order_date",
                    data_type=DataType.DATETIME,
                ),
            ],
        )
    )
    return catalog


def _atomic_metric(
    expression: str = "paid_amount_cents / 100.0",
) -> MetricCreateRequest:
    return MetricCreateRequest(
        metric_id="paid_revenue",
        definition=MetricDefinition(
            model_id="orders",
            name="Paid revenue",
            aggregation=MetricAggregation.SUM,
            expression=expression,
            filters=[
                FilterExpr(
                    field="channel",
                    operator=FilterOperator.EQ,
                    value="online",
                )
            ],
        ),
    )


def test_published_metric_version_is_immutable(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    draft = catalog.create_metric(_atomic_metric())
    first = catalog.publish_metric(
        draft.metric_id,
        MetricPublishRequest(
            expected_revision=draft.draft_revision,
            change_note="initial",
        ),
    )

    updated = catalog.update_metric_draft(
        draft.metric_id,
        MetricDraftUpdate(
            expected_revision=draft.draft_revision,
            definition=_atomic_metric("paid_amount_cents").definition,
        ),
    )
    second = catalog.publish_metric(
        draft.metric_id,
        MetricPublishRequest(expected_revision=updated.draft_revision),
    )

    assert first.version == 1
    assert second.version == 2
    assert catalog.get_metric("paid_revenue", 1).definition.expression.endswith(
        "/ 100.0"
    )
    assert catalog.get_metric("paid_revenue", 2).definition.expression.endswith("cents")
    assert catalog.get_metric("paid_revenue").version == 2


def test_derived_metric_pins_base_versions(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    base_draft = catalog.create_metric(_atomic_metric())
    catalog.publish_metric(
        base_draft.metric_id,
        MetricPublishRequest(expected_revision=base_draft.draft_revision),
    )
    derived_draft = catalog.create_metric(
        MetricCreateRequest(
            metric_id="net_revenue",
            definition=MetricDefinition(
                model_id="orders",
                name="Net revenue",
                metric_type=MetricType.DERIVED,
                expression="paid_revenue",
                base_metrics=[MetricRef(metric_id="paid_revenue")],
            ),
        )
    )
    derived = catalog.publish_metric(
        derived_draft.metric_id,
        MetricPublishRequest(expected_revision=derived_draft.draft_revision),
    )

    assert derived.definition.base_metrics == [
        MetricRef(metric_id="paid_revenue", version=1)
    ]


def test_stale_draft_revision_is_rejected(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    draft = catalog.create_metric(_atomic_metric())
    catalog.update_metric_draft(
        draft.metric_id,
        MetricDraftUpdate(
            expected_revision=draft.draft_revision,
            definition=draft.definition,
        ),
    )
    with pytest.raises(ConflictError):
        catalog.publish_metric(
            draft.metric_id,
            MetricPublishRequest(expected_revision=draft.draft_revision),
        )
