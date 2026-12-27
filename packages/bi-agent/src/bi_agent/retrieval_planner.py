"""Candidate-retrieved semantic planning without sending the full catalog to an LLM."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from bi_contracts import (
    BiAgentError,
    CandidateJudgment,
    CandidateReasonCode,
    ComparisonRequest,
    DataType,
    DimensionSelection,
    FilterExpr,
    FilterOperator,
    OrderDirection,
    OrderTerm,
    Principal,
    QueryMode,
    QuerySpec,
    ResolvedComparisonScope,
    ResolvedTimeScope,
    RetrievalCandidate,
    RetrievalFilters,
    RetrievalRequest,
    RetrievalResult,
    RetrieverEntityType,
    SelectedSemanticElement,
    SemanticBinding,
    SemanticParseSelection,
    TimeGrain,
    TimeRange,
)
from bi_retrieval import RetrievalPipeline
from bi_semantic import SemanticBinder, SemanticCatalog

from bi_agent.candidate_judge import (
    CandidateJudge,
    CandidateJudgmentValidator,
)
from bi_agent.time_parser import DeterministicTimeParser

_QUERY_ENTITY_TYPES = [
    RetrieverEntityType.METRIC,
    RetrieverEntityType.DIMENSION,
    RetrieverEntityType.DIMENSION_VALUE,
    RetrieverEntityType.SEMANTIC_MODEL,
]


class RetrievalPlanner:
    """Retrieve shortlists, judge candidates, bind authority, then build QuerySpec."""

    def __init__(
        self,
        *,
        semantic_catalog: SemanticCatalog,
        retrieval_pipeline: RetrievalPipeline,
        candidate_judge: CandidateJudge,
        semantic_binder: SemanticBinder | None = None,
        time_parser: DeterministicTimeParser | None = None,
        tenant_id: str = "default",
        visibility_filter: Callable[[RetrievalCandidate, Principal | None], bool]
        | None = None,
    ) -> None:
        self._catalog = semantic_catalog
        self._pipeline = retrieval_pipeline
        self._judge = candidate_judge
        self._binder = semantic_binder or SemanticBinder(semantic_catalog)
        self._time_parser = time_parser or DeterministicTimeParser()
        self._tenant_id = tenant_id
        self._visibility_filter = visibility_filter

    def plan(
        self,
        question: str,
        *,
        principal: Principal | None = None,
    ) -> QuerySpec:
        _, judgment, candidates = self._retrieve_and_judge(
            question,
            principal=principal,
        )
        query_mode = infer_query_mode(question)
        time_scope = self._time_parser.parse(question)
        comparison_scope = self._time_parser.comparison_for(question)
        selection = _parse_selection(
            question=question,
            intent="query",
            query_mode=query_mode,
            judgment=judgment,
            time_scope=time_scope,
            comparison_scope=comparison_scope,
        )
        binding = self._binder.bind(
            selection,
            candidates=candidates,
            principal=principal,
        )
        dimensions = self._dimensions_from_judgment(
            judgment,
            candidates,
            query_mode=query_mode,
            binding_model_id=(
                binding.model_refs[0].resource_id if binding.model_refs else None
            ),
            question=question,
        )
        metric_ids = [item.resource_id for item in binding.metric_refs]
        order_by = self._order_terms(question, query_mode, metric_ids, dimensions)
        limit = parse_top_n(question) or 100
        return self._binder.to_query_spec(
            binding,
            dimensions=dimensions,
            order_by=order_by,
            limit=limit,
        )

    def plan_comparison(
        self,
        question: str,
        *,
        principal: Principal | None = None,
    ) -> ComparisonRequest:
        _, judgment, candidates = self._retrieve_and_judge(
            question,
            principal=principal,
        )
        comparison_scope = self._time_parser.comparison_for(question)
        if comparison_scope is None:
            raise BiAgentError(
                "comparison_period_required",
                "请明确用于对比或归因的时间范围",
                status_code=422,
            )
        selection = _parse_selection(
            question=question,
            intent="comparison",
            query_mode=QueryMode.PERIOD_COMPARISON,
            judgment=judgment,
            time_scope=comparison_scope.current,
            comparison_scope=comparison_scope,
        )
        binding = self._binder.bind(
            selection,
            candidates=candidates,
            principal=principal,
        )
        if not binding.metric_refs:
            raise BiAgentError(
                "metric_required",
                "请明确用于对比的指标",
                status_code=422,
            )
        if len(binding.metric_refs) != 1:
            raise BiAgentError(
                "semantic_clarification_required",
                "存在多个可能的指标口径，请明确用于对比或归因的指标。",
                status_code=422,
            )
        if len(binding.model_refs) != 1:
            raise BiAgentError(
                "semantic_model_incomplete",
                "对比分析必须绑定一个语义模型",
                status_code=422,
            )
        model_id = binding.model_refs[0].resource_id
        dimension = self._comparison_dimension(
            judgment,
            candidates,
            model_id=model_id,
            excluded_dimensions={
                item.dimension_id for item in binding.value_constraints
            },
        )
        metric_ref = binding.metric_refs[0]
        filters = self._filters_from_binding(binding)
        bound_comparison_scope = binding.comparison_scope
        if bound_comparison_scope is None:
            raise BiAgentError(
                "comparison_period_required",
                "绑定结果缺少当前期和比较基期",
                status_code=422,
            )
        return ComparisonRequest(
            model_id=model_id,
            metric_id=metric_ref.resource_id,
            metric_version=metric_ref.version,
            dimension=dimension,
            current_time_range=TimeRange(
                start=bound_comparison_scope.current.start,
                end=bound_comparison_scope.current.end,
                timezone=bound_comparison_scope.current.timezone,
            ),
            baseline_time_range=TimeRange(
                start=bound_comparison_scope.baseline.start,
                end=bound_comparison_scope.baseline.end,
                timezone=bound_comparison_scope.baseline.timezone,
            ),
            filters=filters,
            top_n=parse_top_n(question) or 5,
        )

    def revise(
        self,
        question: str,
        base: QuerySpec,
        *,
        principal: Principal | None = None,
    ) -> QuerySpec:
        """Overlay only newly resolved conditions onto an authoritative prior spec."""

        _, judgment, candidates = self._retrieve_and_judge(
            question,
            model_ids=[item.model_id for item in base.model_ids],
            principal=principal,
        )
        candidate_by_id = _candidate_by_id(candidates)
        metric_selection = next(
            (
                item
                for item in judgment.selections
                if item.entity_type is RetrieverEntityType.METRIC
            ),
            None,
        )
        metric_ref = base.metrics[0]
        model_ref = base.model_ids[0]
        if metric_selection is not None:
            candidate = candidate_by_id.get(metric_selection.entity_id)
            if candidate is None:
                raise BiAgentError(
                    "candidate_judgment_invalid",
                    "模型引用了未召回的指标候选",
                    status_code=502,
                )
            metric = self._catalog.get_metric(
                metric_selection.entity_id,
                metric_selection.version,
            )
            metric_ref = metric_ref.model_copy(
                update={
                    "metric_id": metric.metric_id,
                    "version": metric.version,
                }
            )
            model = self._catalog.get_model(metric.definition.model_id)
            model_ref = model_ref.model_copy(
                update={"model_id": model.definition.model_id, "version": model.version}
            )

        dimensions = base.dimensions
        selected_dimensions = [
            item
            for item in judgment.selections
            if item.entity_type is RetrieverEntityType.DIMENSION
            and item.role.lower()
            not in {"filter", "filter_dimension", "time_dimension"}
        ]
        if selected_dimensions:
            dimensions = (
                self._dimensions_from_judgment(
                    judgment.model_copy(update={"selections": selected_dimensions}),
                    candidates,
                    query_mode=infer_query_mode(question),
                    binding_model_id=model_ref.model_id,
                    question=question,
                )
                or dimensions
            )

        parsed_time = self._time_parser.parse(question)
        time_range = base.time_range
        if parsed_time is not None:
            time_range = (
                time_range.model_copy(
                    update={
                        "start": parsed_time.start,
                        "end": parsed_time.end,
                        "timezone": parsed_time.timezone,
                    }
                )
                if time_range is not None
                else TimeRange(
                    start=parsed_time.start,
                    end=parsed_time.end,
                    timezone=parsed_time.timezone,
                )
            )

        filters = list(base.filters)
        for selection in judgment.selections:
            if selection.entity_type is not RetrieverEntityType.DIMENSION_VALUE:
                continue
            candidate = candidate_by_id.get(selection.entity_id)
            if candidate is None:
                continue
            model_id = candidate.metadata.get("model_id") or candidate.metadata.get(
                "semantic_model"
            )
            dimension_id = candidate.metadata.get(
                "dimension_id"
            ) or candidate.metadata.get("dimension_name")
            if not isinstance(model_id, str) or not isinstance(dimension_id, str):
                continue
            model = self._catalog.get_model(model_id)
            if not any(
                item.resource_id == dimension_id or item.name == dimension_id
                for item in model.definition.dimensions
            ):
                continue
            filters = [item for item in filters if item.field != dimension_id]
            filters.append(
                FilterExpr(
                    field=dimension_id,
                    operator=FilterOperator.EQ,
                    value=candidate.metadata.get(
                        "normalized_value", candidate.display_name
                    ),
                )
            )

        return base.model_copy(
            update={
                "model_ids": [model_ref],
                "metrics": [metric_ref],
                "dimensions": dimensions,
                "filters": filters,
                "time_range": time_range,
            }
        )

    def _retrieve_and_judge(
        self,
        question: str,
        *,
        model_ids: Sequence[str] = (),
        principal: Principal | None = None,
    ) -> tuple[RetrievalResult, CandidateJudgment, list[RetrievalCandidate]]:
        request = RetrievalRequest(
            tenant_id=(
                principal.tenant_id if principal is not None else self._tenant_id
            ),
            question=question,
            entity_types=_QUERY_ENTITY_TYPES,
            filters=RetrievalFilters(model_ids=list(model_ids)),
        )
        visibility_policy = self._visibility_filter

        def allowed(
            candidate: RetrievalCandidate,
            request: RetrievalRequest,
        ) -> bool:
            del request
            return (
                visibility_policy(candidate, principal)
                if visibility_policy is not None
                else True
            )

        retrieved = self._pipeline.retrieve(
            request,
            visibility_filter=allowed if visibility_policy is not None else None,
        )
        judgment = self._judge.judge(
            question,
            retrieved.candidates,
            intent_hint=infer_query_mode(question).value,
        )
        validated = CandidateJudgmentValidator(retrieved.candidates).validate(judgment)
        if _has_blocking_ambiguity(validated):
            raise BiAgentError(
                "semantic_clarification_required",
                validated.clarification
                or "存在多个可能的业务口径，请明确需要使用的指标或维度。",
                status_code=422,
            )
        return retrieved, validated, retrieved.candidates

    def _dimensions_from_judgment(
        self,
        judgment: CandidateJudgment,
        candidates: Sequence[RetrievalCandidate],
        *,
        query_mode: QueryMode,
        binding_model_id: str | None,
        question: str,
    ) -> list[DimensionSelection]:
        candidate_by_id = _candidate_by_id(candidates)
        selections = judgment.selections
        dimensions: list[DimensionSelection] = []
        model_id = binding_model_id
        for selection in selections:
            if selection.entity_type is not RetrieverEntityType.DIMENSION:
                continue
            role = selection.role.lower()
            if role in {"filter", "filter_dimension"}:
                continue
            if role == "time_dimension" and query_mode is not QueryMode.TREND:
                continue
            candidate = candidate_by_id.get(selection.entity_id)
            if candidate is None:
                continue
            dimension_name = candidate.metadata.get("dimension_name")
            if not isinstance(dimension_name, str):
                continue
            candidate_model = candidate.metadata.get(
                "model_id"
            ) or candidate.metadata.get("semantic_model")
            if isinstance(candidate_model, str):
                model_id = candidate_model
            grain = None
            if _is_time_dimension(candidate):
                grain = infer_time_grain(question)
            dimensions.append(
                DimensionSelection(
                    name=dimension_name,
                    grain=grain,
                )
            )
        if query_mode is QueryMode.TREND and model_id is not None:
            model = self._catalog.get_model(model_id)
            if not any(
                item.name == model.definition.default_time_dimension
                for item in dimensions
            ):
                dimensions.insert(
                    0,
                    DimensionSelection(
                        name=model.definition.default_time_dimension,
                        grain=infer_time_grain(question),
                    ),
                )
        return _dedupe_dimensions(dimensions)

    def _comparison_dimension(
        self,
        judgment: CandidateJudgment,
        candidates: Sequence[RetrievalCandidate],
        *,
        model_id: str,
        excluded_dimensions: set[str],
    ) -> DimensionSelection:
        candidate_by_id = _candidate_by_id(candidates)
        for selection in judgment.selections:
            if selection.entity_type is not RetrieverEntityType.DIMENSION:
                continue
            candidate = candidate_by_id.get(selection.entity_id)
            if candidate is None or _is_time_dimension(candidate):
                continue
            dimension_name = candidate.metadata.get("dimension_name")
            dimension_id = candidate.metadata.get("dimension_id")
            if (
                isinstance(dimension_name, str)
                and dimension_id not in excluded_dimensions
            ):
                return DimensionSelection(name=dimension_name)
        model = self._catalog.get_model(model_id)
        for dimension in model.definition.dimensions:
            if (
                dimension.data_type not in {DataType.DATE, DataType.DATETIME}
                and dimension.resource_id not in excluded_dimensions
            ):
                return DimensionSelection(name=dimension.name)
        raise BiAgentError(
            "comparison_dimension_required",
            "语义模型缺少可用于对比分析的维度",
            status_code=422,
        )

    @staticmethod
    def _filters_from_binding(binding: SemanticBinding) -> list[FilterExpr]:
        filters: list[FilterExpr] = []
        for constraint in binding.value_constraints:
            filters.append(
                FilterExpr(
                    field=constraint.dimension_id,
                    operator=FilterOperator.EQ,
                    value=constraint.normalized_value or constraint.value,
                )
            )
        return filters

    @staticmethod
    def _order_terms(
        question: str,
        query_mode: QueryMode,
        metric_ids: list[str],
        dimensions: list[DimensionSelection],
    ) -> list[OrderTerm]:
        if not metric_ids:
            return []
        if query_mode is QueryMode.TREND and dimensions:
            return [
                OrderTerm(
                    field=dimensions[0].output_name,
                    direction=OrderDirection.ASC,
                )
            ]
        if query_mode in {
            QueryMode.RANKING,
            QueryMode.METRIC_AGGREGATE,
            QueryMode.DISTRIBUTION,
            QueryMode.ATTRIBUTION,
        }:
            return [
                OrderTerm(
                    field=metric_ids[0],
                    direction=OrderDirection.DESC,
                )
            ]
        return []


def infer_query_mode(question: str) -> QueryMode:
    normalized = question.strip().lower()
    if any(token in normalized for token in ("为什么", "归因", "原因")):
        return QueryMode.ATTRIBUTION
    if any(token in normalized for token in ("同比", "环比", "相比", "对比", "变化")):
        return QueryMode.PERIOD_COMPARISON
    if any(token in normalized for token in ("占比", "构成", "分布")):
        return QueryMode.DISTRIBUTION
    if any(
        token in normalized
        for token in ("趋势", "每天", "每日", "每周", "每月", "daily", "trend")
    ):
        return QueryMode.TREND
    if any(
        token in normalized for token in ("排名", "最高", "最低", "前几位", "top")
    ) or re.search(r"(?:前|top)\s*\d+", normalized):
        return QueryMode.RANKING
    if any(token in normalized for token in ("明细", "清单", "列表")):
        return QueryMode.DETAIL
    return QueryMode.METRIC_AGGREGATE


def infer_time_grain(question: str) -> TimeGrain:
    normalized = question.strip().lower()
    if any(token in normalized for token in ("按月", "每月", "月度", "monthly")):
        return TimeGrain.MONTH
    if any(token in normalized for token in ("按周", "每周", "周度", "weekly")):
        return TimeGrain.WEEK
    if any(token in normalized for token in ("按季", "每季", "季度")):
        return TimeGrain.QUARTER
    if any(token in normalized for token in ("按年", "每年", "年度")):
        return TimeGrain.YEAR
    return TimeGrain.DAY


def parse_top_n(question: str) -> int | None:
    match = re.search(r"(?:前|top)\s*(\d{1,3})", question, re.IGNORECASE)
    if match is None:
        return None
    value = int(match.group(1))
    return value if 1 <= value <= 1000 else None


def _parse_selection(
    *,
    question: str,
    intent: str,
    query_mode: QueryMode,
    judgment: CandidateJudgment,
    time_scope: ResolvedTimeScope | None,
    comparison_scope: ResolvedComparisonScope | None,
) -> SemanticParseSelection:
    elements: list[SelectedSemanticElement] = []
    for selection in judgment.selections:
        if selection.entity_type is None:
            continue
        elements.append(
            SelectedSemanticElement(
                entity_type=selection.entity_type,
                entity_id=selection.entity_id,
                version=selection.version,
                role=selection.role,
                confidence=selection.confidence,
            )
        )
    return SemanticParseSelection(
        question=question,
        intent=intent,
        query_mode=query_mode,
        selected_elements=elements,
        time_scope=time_scope,
        comparison_scope=comparison_scope,
    )


def _candidate_by_id(
    candidates: Sequence[RetrievalCandidate],
) -> dict[str, RetrievalCandidate]:
    result: dict[str, RetrievalCandidate] = {}
    for candidate in candidates:
        result.setdefault(candidate.entity_id, candidate)
    return result


def _is_time_dimension(candidate: RetrievalCandidate) -> bool:
    return candidate.metadata.get("data_type") in {"date", "datetime"} or bool(
        candidate.metadata.get("is_time_dimension")
    )


def _dedupe_dimensions(
    dimensions: Sequence[DimensionSelection],
) -> list[DimensionSelection]:
    seen: set[str] = set()
    result: list[DimensionSelection] = []
    for dimension in dimensions:
        if dimension.output_name not in seen:
            seen.add(dimension.output_name)
            result.append(dimension)
    return result


def _has_blocking_ambiguity(judgment: CandidateJudgment) -> bool:
    selected_ids = {
        selection.entity_id
        for selection in judgment.selections
        if selection.reason_code is not CandidateReasonCode.AMBIGUOUS
    }
    for group in judgment.ambiguous_groups:
        resolved = [entity_id for entity_id in group if entity_id in selected_ids]
        if len(resolved) != 1:
            return True
    return False
