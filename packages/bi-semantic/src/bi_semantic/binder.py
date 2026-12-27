"""Authoritative re-resolution of candidate selections into pinned bindings."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from bi_contracts import (
    BiAgentError,
    ComparisonScope,
    DimensionSelection,
    FilterExpr,
    FilterOperator,
    MetricFilterExpr,
    MetricRef,
    MetricVersion,
    ModelRef,
    OrderTerm,
    Principal,
    QuerySpec,
    RetrievalCandidate,
    RetrieverEntityType,
    SelectedSemanticElement,
    SemanticBinding,
    SemanticModelVersion,
    SemanticParseSelection,
    TimeRange,
    TimeScope,
    UnresolvedSlot,
    ValueConstraint,
    VersionedRef,
)

from bi_semantic.catalog import SemanticCatalog

AccessChecker = Callable[[str, str, Principal | None], bool]


class SemanticBinder:
    """Resolve candidate IDs against authoritative published catalog versions."""

    def __init__(
        self,
        catalog: SemanticCatalog,
        *,
        access_checker: AccessChecker | None = None,
    ) -> None:
        self._catalog = catalog
        self._access_checker = access_checker

    def bind(
        self,
        selection: SemanticParseSelection,
        *,
        candidates: Sequence[RetrievalCandidate] | None = None,
        principal: Principal | None = None,
    ) -> SemanticBinding:
        candidate_lookup = (
            {
                (
                    offered.entity_type.value,
                    offered.entity_id,
                    offered.version,
                ): offered
                for offered in candidates
            }
            if candidates is not None
            else None
        )
        candidate_by_id = (
            {
                (offered.entity_type.value, offered.entity_id): offered
                for offered in candidates
            }
            if candidates is not None
            else {}
        )
        candidate_counts: dict[tuple[str, str], int] = {}
        for offered in candidates or ():
            key = (offered.entity_type.value, offered.entity_id)
            candidate_counts[key] = candidate_counts.get(key, 0) + 1
        model_refs: dict[tuple[str, int | None], VersionedRef] = {}
        metric_refs: list[VersionedRef] = []
        dimension_refs: list[VersionedRef] = []
        value_constraints: list[ValueConstraint] = []

        for selected in selection.selected_elements:
            candidate: RetrievalCandidate | None = None
            if candidate_lookup is not None:
                candidate = candidate_lookup.get(
                    (
                        selected.entity_type.value,
                        selected.entity_id,
                        selected.version,
                    )
                )
                if (
                    candidate is None
                    and candidate_counts.get(
                        (selected.entity_type.value, selected.entity_id),
                        0,
                    )
                    == 1
                ):
                    candidate = candidate_by_id.get(
                        (selected.entity_type.value, selected.entity_id)
                    )
                if candidate is None:
                    raise BiAgentError(
                        "selection_outside_candidates",
                        f"Candidate {selected.entity_id} was not offered to the model",
                        status_code=422,
                    )
            if selected.entity_type is RetrieverEntityType.METRIC:
                metric = self._resolve_metric(
                    selected.entity_id, selected.version, candidate
                )
                self._check_access("metric", metric.metric_id, principal)
                candidate_model_version = (
                    candidate.metadata.get("model_version")
                    if candidate is not None
                    else None
                )
                model = self._catalog.get_model(
                    metric.definition.model_id,
                    candidate_model_version
                    if isinstance(candidate_model_version, int)
                    else None,
                )
                self._check_access(
                    "semantic_model", model.definition.model_id, principal
                )
                model_refs[(model.definition.model_id, model.version)] = VersionedRef(
                    resource_type="semantic_model",
                    resource_id=model.definition.model_id,
                    version=model.version,
                )
                metric_refs.append(
                    VersionedRef(
                        resource_type="metric",
                        resource_id=metric.metric_id,
                        version=metric.version,
                    )
                )
            elif selected.entity_type is RetrieverEntityType.SEMANTIC_MODEL:
                model = self._catalog.get_model(
                    selected.entity_id,
                    selected.version or _candidate_version(candidate),
                )
                self._check_access(
                    "semantic_model", model.definition.model_id, principal
                )
                model_refs[(model.definition.model_id, model.version)] = VersionedRef(
                    resource_type="semantic_model",
                    resource_id=model.definition.model_id,
                    version=model.version,
                )
            elif selected.entity_type is RetrieverEntityType.DIMENSION:
                model, dimension_id = self._resolve_dimension(selected, candidate)
                self._check_access("dimension", dimension_id, principal)
                model_refs[(model.definition.model_id, model.version)] = VersionedRef(
                    resource_type="semantic_model",
                    resource_id=model.definition.model_id,
                    version=model.version,
                )
                dimension_refs.append(
                    VersionedRef(
                        resource_type="dimension",
                        resource_id=dimension_id,
                        version=model.version,
                    )
                )
            elif selected.entity_type is RetrieverEntityType.DIMENSION_VALUE:
                constraint = self._resolve_dimension_value(selected, candidate)
                value_constraints.append(constraint)
                model = self._catalog.get_model(
                    constraint.model_id,
                    constraint.version,
                )
                self._check_access("dimension", constraint.dimension_id, principal)
                model_refs[(model.definition.model_id, model.version)] = VersionedRef(
                    resource_type="semantic_model",
                    resource_id=model.definition.model_id,
                    version=model.version,
                )
            elif selected.entity_type is RetrieverEntityType.RELATION:
                raise BiAgentError(
                    "relation_binding_not_supported",
                    "当前语义模型尚未发布关系定义，不能绑定关系候选",
                    status_code=422,
                )

        unresolved = self._unresolved_slots(selection)
        return SemanticBinding(
            intent=selection.intent,
            query_mode=selection.query_mode,
            model_refs=list(model_refs.values()),
            metric_refs=_dedupe_refs(metric_refs),
            dimension_refs=_dedupe_refs(dimension_refs),
            value_constraints=_dedupe_constraints(value_constraints),
            time_scope=(
                TimeScope(
                    start=selection.time_scope.start,
                    end=selection.time_scope.end,
                    timezone=selection.time_scope.timezone,
                    source_phrase=selection.time_scope.source_phrase,
                    rule_version=selection.time_scope.rule_version,
                )
                if selection.time_scope is not None
                else None
            ),
            comparison_scope=(
                ComparisonScope(
                    current=TimeScope(
                        start=selection.comparison_scope.current.start,
                        end=selection.comparison_scope.current.end,
                        timezone=selection.comparison_scope.current.timezone,
                        source_phrase=selection.comparison_scope.current.source_phrase,
                        rule_version=selection.comparison_scope.current.rule_version,
                    ),
                    baseline=TimeScope(
                        start=selection.comparison_scope.baseline.start,
                        end=selection.comparison_scope.baseline.end,
                        timezone=selection.comparison_scope.baseline.timezone,
                        source_phrase=selection.comparison_scope.baseline.source_phrase,
                        rule_version=selection.comparison_scope.baseline.rule_version,
                    ),
                    alignment_dimensions=list(
                        selection.comparison_scope.alignment_dimensions
                    ),
                    comparison_type=selection.comparison_scope.comparison_type,
                )
                if selection.comparison_scope is not None
                else None
            ),
            unresolved_slots=unresolved,
        )

    def to_query_spec(
        self,
        binding: SemanticBinding,
        *,
        dimensions: Sequence[DimensionSelection] | None = None,
        order_by: Sequence[OrderTerm] = (),
        limit: int = 100,
        metric_filters: Sequence[MetricFilterExpr] = (),
    ) -> QuerySpec:
        if binding.unresolved_slots:
            slots = ", ".join(item.slot for item in binding.unresolved_slots)
            raise BiAgentError(
                "semantic_binding_incomplete",
                f"分析条件不完整，需要补充：{slots}",
                status_code=422,
            )
        if len(binding.model_refs) != 1:
            raise BiAgentError(
                "semantic_model_incomplete",
                "查询必须绑定且只绑定一个语义模型",
                status_code=422,
            )
        if not binding.metric_refs:
            raise BiAgentError(
                "metric_required",
                "当前查询缺少指标",
                status_code=422,
            )
        model_ref = binding.model_refs[0]
        resolved_dimensions = list(dimensions or ())
        filters: list[FilterExpr] = []
        for constraint in binding.value_constraints:
            filters.append(
                FilterExpr(
                    field=constraint.dimension_id,
                    operator=FilterOperator.EQ,
                    value=constraint.normalized_value or constraint.value,
                )
            )
        time_range = None
        if binding.time_scope is not None:
            time_range = TimeRange(
                start=binding.time_scope.start,
                end=binding.time_scope.end,
                timezone=binding.time_scope.timezone,
            )
        return QuerySpec(
            model_ids=[
                ModelRef(
                    model_id=model_ref.resource_id,
                    version=model_ref.version,
                )
            ],
            metrics=[
                MetricRef(
                    metric_id=item.resource_id,
                    version=item.version,
                )
                for item in binding.metric_refs
            ],
            query_mode=binding.query_mode,
            dimensions=_dedupe_dimensions(resolved_dimensions),
            filters=filters,
            metric_filters=list(metric_filters),
            time_range=time_range,
            order_by=list(order_by),
            limit=limit,
        )

    def _resolve_metric(
        self,
        entity_id: str,
        version: int | None,
        candidate: RetrievalCandidate | None,
    ) -> MetricVersion:
        resolved_version = version or _candidate_version(candidate)
        metric = self._catalog.get_metric(entity_id, resolved_version)
        if resolved_version is not None and metric.version != resolved_version:
            raise BiAgentError(
                "metric_version_mismatch",
                f"Metric {entity_id} version changed during binding",
                status_code=409,
            )
        return metric

    def _resolve_dimension(
        self,
        selected: SelectedSemanticElement,
        candidate: RetrievalCandidate | None,
    ) -> tuple[SemanticModelVersion, str]:
        entity_id = selected.entity_id
        version = selected.version or _candidate_version(candidate)
        metadata = candidate.metadata if candidate is not None else {}
        model_id = metadata.get("model_id")
        dimension_id = metadata.get("dimension_id") or metadata.get("dimension_name")
        if ":" in entity_id:
            prefix, remainder = entity_id.split(":", 1)
            model_id = model_id or prefix
            dimension_id = dimension_id or remainder
        if model_id is None:
            model_ids = [
                model.definition.model_id for model in self._catalog.list_models()
            ]
            matches = []
            for candidate_model_id in model_ids:
                model = self._catalog.get_model(candidate_model_id, version)
                for dimension in model.definition.dimensions:
                    if entity_id in {dimension.resource_id, dimension.name}:
                        matches.append((model, dimension.resource_id))
            if len(matches) != 1:
                raise BiAgentError(
                    "ambiguous_dimension_binding",
                    f"无法确定维度 {entity_id} 所属语义模型",
                    status_code=422,
                )
            return matches[0]
        model = self._catalog.get_model(str(model_id), version)
        requested = str(dimension_id or entity_id)
        for dimension in model.definition.dimensions:
            if requested in {dimension.resource_id, dimension.name}:
                return model, dimension.resource_id
        raise BiAgentError(
            "dimension_not_found",
            f"维度 {requested} 不存在于语义模型 {model_id}",
            status_code=422,
        )

    def _resolve_dimension_value(
        self,
        selected: SelectedSemanticElement,
        candidate: RetrievalCandidate | None,
    ) -> ValueConstraint:
        metadata = candidate.metadata if candidate is not None else {}
        model_id = metadata.get("model_id") or metadata.get("semantic_model")
        dimension_id = metadata.get("dimension_id") or metadata.get("dimension_name")
        if not model_id or not dimension_id:
            raise BiAgentError(
                "dimension_value_binding_incomplete",
                "维值候选缺少模型或维度元数据，无法回源绑定",
                status_code=422,
            )
        model = self._catalog.get_model(str(model_id))
        if not any(
            dimension.resource_id == dimension_id
            for dimension in model.definition.dimensions
        ):
            raise BiAgentError(
                "dimension_value_not_found",
                f"维度 {dimension_id} 不存在于语义模型 {model_id}",
                status_code=422,
            )
        display_name = (
            candidate.display_name if candidate is not None else selected.entity_id
        )
        raw_path = metadata.get("hierarchy_path", metadata.get("dimension_path", []))
        hierarchy_path = (
            [str(item) for item in raw_path] if isinstance(raw_path, list) else []
        )
        normalized_value = metadata.get("normalized_value")
        return ValueConstraint(
            model_id=model.definition.model_id,
            dimension_id=str(dimension_id),
            value=display_name,
            normalized_value=(
                str(normalized_value) if normalized_value is not None else display_name
            ),
            hierarchy_path=hierarchy_path,
            version=model.version,
        )

    def _check_access(
        self,
        resource_type: str,
        resource_id: str,
        principal: Principal | None,
    ) -> None:
        if self._access_checker is None:
            return
        if not self._access_checker(resource_type, resource_id, principal):
            raise BiAgentError(
                "binding_access_denied",
                f"无权使用资源 {resource_id}",
                status_code=403,
            )

    @staticmethod
    def _unresolved_slots(selection: SemanticParseSelection) -> list[UnresolvedSlot]:
        unresolved: list[UnresolvedSlot] = []
        metrics = [
            item
            for item in selection.selected_elements
            if item.entity_type is RetrieverEntityType.METRIC
        ]
        if not metrics:
            unresolved.append(
                UnresolvedSlot(
                    slot="metric",
                    question="请明确需要分析的指标",
                )
            )
        if selection.query_mode.value == "period_comparison" and (
            selection.comparison_scope is None
        ):
            unresolved.append(
                UnresolvedSlot(
                    slot="comparison_period",
                    question="请明确本期和比较基期",
                )
            )
        return unresolved


def _candidate_version(candidate: RetrievalCandidate | None) -> int | None:
    return candidate.version if candidate is not None else None


def _dedupe_refs(refs: list[VersionedRef]) -> list[VersionedRef]:
    seen: set[tuple[str, str, int | None]] = set()
    result: list[VersionedRef] = []
    for ref in refs:
        key = (ref.resource_type, ref.resource_id, ref.version)
        if key not in seen:
            seen.add(key)
            result.append(ref)
    return result


def _dedupe_constraints(items: list[ValueConstraint]) -> list[ValueConstraint]:
    seen: set[tuple[str, str, str]] = set()
    result: list[ValueConstraint] = []
    for item in items:
        key = (item.model_id, item.dimension_id, item.normalized_value or item.value)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _dedupe_dimensions(
    dimensions: list[DimensionSelection],
) -> list[DimensionSelection]:
    seen: set[str] = set()
    result: list[DimensionSelection] = []
    for dimension in dimensions:
        if dimension.output_name not in seen:
            seen.add(dimension.output_name)
            result.append(dimension)
    return result
