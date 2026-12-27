"""Application service for semantic models and versioned metrics."""

from uuid import uuid4

from bi_contracts import (
    BiAgentError,
    MetricCreateRequest,
    MetricDefinition,
    MetricDraft,
    MetricDraftUpdate,
    MetricPublishRequest,
    MetricRef,
    MetricVersion,
    SemanticModelDefinition,
    SemanticModelVersion,
)
from sqlalchemy.engine import Engine

from bi_semantic.storage import SemanticStore


class SemanticCatalog:
    """Owns semantic model versions and the metric publish lifecycle."""

    def __init__(self, engine: Engine) -> None:
        self._store = SemanticStore(engine)

    def publish_model(
        self,
        definition: SemanticModelDefinition,
        published_by: str | None = None,
    ) -> SemanticModelVersion:
        return self._store.publish_model(definition, published_by)

    def get_model(
        self,
        model_id: str,
        version: int | None = None,
    ) -> SemanticModelVersion:
        return self._store.get_model(model_id, version)

    def list_models(self) -> list[SemanticModelVersion]:
        return self._store.list_models()

    def resolve_dimension_id(self, model_id: str, name: str) -> str:
        model = self.get_model(model_id)
        for dimension in model.definition.dimensions:
            if dimension.name == name:
                return dimension.resource_id
        raise BiAgentError(
            "dimension_not_found",
            f"Dimension {name} does not exist in {model_id}",
        )

    def create_metric(self, request: MetricCreateRequest) -> MetricDraft:
        self._validate_definition(request.definition)
        metric_id = request.metric_id or f"metric_{uuid4().hex[:12]}"
        return self._store.create_metric(metric_id, request.definition)

    def update_metric_draft(
        self,
        metric_id: str,
        request: MetricDraftUpdate,
    ) -> MetricDraft:
        self._validate_definition(request.definition)
        return self._store.update_metric_draft(
            metric_id,
            request.definition,
            request.expected_revision,
        )

    def get_metric_draft(self, metric_id: str) -> MetricDraft:
        return self._store.get_metric_draft(metric_id)

    def publish_metric(
        self,
        metric_id: str,
        request: MetricPublishRequest,
    ) -> MetricVersion:
        draft = self._store.get_metric_draft(metric_id)
        definition = self._pin_base_metric_versions(draft.definition)
        return self._store.publish_metric(
            metric_id,
            definition,
            request.expected_revision,
            request.change_note,
            request.published_by,
        )

    def get_metric(
        self,
        metric_id: str,
        version: int | None = None,
    ) -> MetricVersion:
        return self._store.get_metric_version(metric_id, version)

    def list_metrics(self, model_id: str | None = None) -> list[MetricVersion]:
        return self._store.list_latest_metrics(model_id=model_id)

    def _validate_definition(self, definition: MetricDefinition) -> None:
        model = self._store.get_model(definition.model_id)
        dimensions = {item.name: item for item in model.definition.dimensions}
        if (
            definition.time_dimension is not None
            and definition.time_dimension not in dimensions
        ):
            raise BiAgentError(
                "metric_time_dimension_not_found",
                f"Unknown time dimension {definition.time_dimension}",
            )
        for name in [
            *(item for item in (definition.cumulative_time_dimension,) if item),
            *definition.cumulative_partition_dimensions,
        ]:
            if name not in dimensions:
                raise BiAgentError(
                    "metric_dimension_not_found",
                    f"Unknown metric dimension {name}",
                )
        for item in definition.filters:
            if item.field not in dimensions:
                raise BiAgentError(
                    "metric_filter_field_not_found",
                    f"Unknown filter dimension {item.field}",
                )
        for name in [
            *definition.supported_dimensions,
            *definition.excluded_dimensions,
        ]:
            if name not in dimensions:
                raise BiAgentError(
                    "metric_compatibility_dimension_not_found",
                    f"Unknown compatibility dimension {name}",
                )

    def _pin_base_metric_versions(
        self,
        definition: MetricDefinition,
    ) -> MetricDefinition:
        def pin(reference: MetricRef) -> MetricRef:
            base = self._store.get_metric_version(
                reference.metric_id, reference.version
            )
            if base.definition.model_id != definition.model_id:
                raise BiAgentError(
                    "metric_model_mismatch",
                    "Composite metric dependencies must use the same semantic model",
                )
            return MetricRef(metric_id=base.metric_id, version=base.version)

        return definition.model_copy(
            update={
                "base_metrics": [pin(item) for item in definition.base_metrics],
                "numerator": (
                    pin(definition.numerator)
                    if definition.numerator is not None
                    else None
                ),
                "denominator": (
                    pin(definition.denominator)
                    if definition.denominator is not None
                    else None
                ),
                "base_metric": (
                    pin(definition.base_metric)
                    if definition.base_metric is not None
                    else None
                ),
            }
        )
