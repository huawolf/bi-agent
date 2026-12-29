"""Candidate-retrieved semantic planning without sending the full catalog to an LLM."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

from bi_contracts import (
    BiAgentError,
    CandidateJudgment,
    CandidateReasonCode,
    CandidateSelection,
    ChatMode,
    ComparisonRequest,
    ConversationContext,
    ConversationOperation,
    ConversationSlotValue,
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
    SchemaAmbiguityGroup,
    SchemaCandidateRef,
    SchemaMappingResult,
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
from bi_agent.chat_mode_router import ChatModeRouter
from bi_agent.schema_mapper import DeterministicSchemaMapper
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
        schema_mapper: DeterministicSchemaMapper | None = None,
        time_parser: DeterministicTimeParser | None = None,
        mode_router: ChatModeRouter | None = None,
        tenant_id: str = "default",
        visibility_filter: Callable[[RetrievalCandidate, Principal | None], bool]
        | None = None,
    ) -> None:
        self._catalog = semantic_catalog
        self._pipeline = retrieval_pipeline
        self._judge = candidate_judge
        self._binder = semantic_binder or SemanticBinder(semantic_catalog)
        self._schema_mapper = schema_mapper or DeterministicSchemaMapper()
        self._time_parser = time_parser or DeterministicTimeParser()
        self._mode_router = mode_router
        self._tenant_id = tenant_id
        self._visibility_filter = visibility_filter

    def resolve_mode(
        self,
        question: str,
        *,
        conversation_context: ConversationContext | None = None,
    ) -> ChatMode | None:
        if self._mode_router is None:
            return None
        return self._mode_router.resolve(
            question,
            conversation_context=conversation_context,
        )

    def plan(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        slot_values = _slot_values(conversation_context)
        _, judgment, candidates = self._retrieve_and_judge(
            question,
            principal=principal,
            slot_values=slot_values,
            conversation_context=conversation_context,
        )
        return self._new_query_spec(
            question,
            judgment=judgment,
            candidates=candidates,
            principal=principal,
            conversation_context=conversation_context,
        )

    def plan_turn(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        """Let the semantic judge decide whether this is new or a refinement."""
        active_spec = _active_query_spec(conversation_context)
        if active_spec is None:
            return self.plan(
                question,
                principal=principal,
                conversation_context=conversation_context,
            )

        _, judgment, candidates = self._retrieve_and_judge(
            question,
            principal=principal,
            slot_values=_slot_values(conversation_context),
            conversation_context=conversation_context,
        )
        if _resolve_conversation_operation(judgment) is ConversationOperation.NEW_QUERY:
            return self._new_query_spec(
                question,
                judgment=judgment,
                candidates=candidates,
                principal=principal,
                conversation_context=conversation_context,
            )
        return self._revise_from_judgment(
            question,
            base=active_spec,
            judgment=judgment,
            candidates=candidates,
            conversation_context=conversation_context,
        )

    def _new_query_spec(
        self,
        question: str,
        *,
        judgment: CandidateJudgment,
        candidates: Sequence[RetrievalCandidate],
        principal: Principal | None,
        conversation_context: ConversationContext | None,
    ) -> QuerySpec:
        slot_values = _slot_values(conversation_context)
        query_mode = judgment.query_mode or infer_query_mode(question)
        time_scope = self._time_scope(question, slot_values)
        comparison_scope = self._comparison_scope(question, slot_values)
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
        order_by = self._order_terms(
            question,
            query_mode,
            metric_ids,
            dimensions,
            ranking_direction=judgment.ranking_direction,
        )
        limit = judgment.ranking_limit or parse_top_n(question) or 100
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
        conversation_context: ConversationContext | None = None,
    ) -> ComparisonRequest:
        slot_values = _slot_values(conversation_context)
        active_comparison = _active_comparison_request(conversation_context)
        _, judgment, candidates = self._retrieve_and_judge(
            question,
            principal=principal,
            slot_values=slot_values,
            conversation_context=conversation_context,
        )
        if (
            active_comparison is not None
            and _resolve_conversation_operation(judgment)
            is ConversationOperation.REFINE_QUERY
        ):
            return self._revise_comparison_from_judgment(
                question,
                base=active_comparison,
                judgment=judgment,
                candidates=candidates,
                slot_values=slot_values,
            )
        return self._new_comparison_from_judgment(
            question,
            judgment=judgment,
            candidates=candidates,
            principal=principal,
            slot_values=slot_values,
        )

    def _new_comparison_from_judgment(
        self,
        question: str,
        *,
        judgment: CandidateJudgment,
        candidates: Sequence[RetrievalCandidate],
        principal: Principal | None,
        slot_values: Mapping[str, object],
    ) -> ComparisonRequest:
        comparison_scope = self._comparison_scope(question, slot_values)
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
            options = []
            for reference in binding.metric_refs:
                metric = self._catalog.get_metric(
                    reference.resource_id,
                    reference.version,
                )
                definition = metric.definition
                detail = definition.description or definition.formula_description
                label = definition.name or metric.metric_id
                options.append(f"{label}（{detail}）" if detail else label)
            raise BiAgentError(
                "semantic_clarification_required",
                "存在多个可能的指标口径。可选：" + "、".join(options),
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
            top_n=judgment.ranking_limit or parse_top_n(question) or 5,
        )

    def _revise_comparison_from_judgment(
        self,
        question: str,
        *,
        base: ComparisonRequest,
        judgment: CandidateJudgment,
        candidates: Sequence[RetrievalCandidate],
        slot_values: Mapping[str, object],
    ) -> ComparisonRequest:
        candidate_by_id = _candidate_by_id(candidates)
        metric = self._catalog.get_metric(base.metric_id, base.metric_version)
        model = self._catalog.get_model(metric.definition.model_id)
        metric_selections = [
            item
            for item in judgment.selections
            if item.entity_type is RetrieverEntityType.METRIC
        ]
        if len(metric_selections) > 1:
            raise BiAgentError(
                "semantic_clarification_required",
                "当前追问同时选择了多个指标，请明确要分析的指标。",
                status_code=422,
            )
        if metric_selections:
            selection = metric_selections[0]
            if selection.entity_id not in candidate_by_id:
                raise BiAgentError(
                    "candidate_judgment_invalid",
                    "模型引用了未召回的指标候选",
                    status_code=502,
                )
            metric = self._catalog.get_metric(
                selection.entity_id,
                selection.version,
            )
            model = self._catalog.get_model(metric.definition.model_id)

        filters = self._overlay_filters(
            base.filters,
            judgment=judgment,
            candidates=candidates,
        )
        selected_dimension = next(
            (
                item
                for item in judgment.selections
                if item.entity_type is RetrieverEntityType.DIMENSION
                and item.role.lower()
                not in {"filter", "filter_dimension", "time_dimension"}
            ),
            None,
        )
        model_dimension_names = {item.name for item in model.definition.dimensions}
        if (
            selected_dimension is not None
            or base.dimension.name not in model_dimension_names
        ):
            dimension = self._comparison_dimension(
                judgment,
                candidates,
                model_id=model.definition.model_id,
                excluded_dimensions={item.field for item in filters},
            )
        else:
            dimension = base.dimension

        comparison_scope = self._comparison_scope(question, slot_values)
        if comparison_scope is None:
            current_time_range = base.current_time_range
            baseline_time_range = base.baseline_time_range
        else:
            current_time_range = TimeRange(
                start=comparison_scope.current.start,
                end=comparison_scope.current.end,
                timezone=comparison_scope.current.timezone,
            )
            baseline_time_range = TimeRange(
                start=comparison_scope.baseline.start,
                end=comparison_scope.baseline.end,
                timezone=comparison_scope.baseline.timezone,
            )
        return base.model_copy(
            update={
                "model_id": model.definition.model_id,
                "metric_id": metric.metric_id,
                "metric_version": metric.version,
                "dimension": dimension,
                "current_time_range": current_time_range,
                "baseline_time_range": baseline_time_range,
                "filters": filters,
                "top_n": (
                    judgment.ranking_limit or parse_top_n(question) or base.top_n
                ),
            }
        )

    def revise(
        self,
        question: str,
        base: QuerySpec,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        """Overlay only newly resolved conditions onto an authoritative prior spec."""

        _, judgment, candidates = self._retrieve_and_judge(
            question,
            model_ids=[item.model_id for item in base.model_ids],
            principal=principal,
            slot_values=_slot_values(conversation_context),
            conversation_context=conversation_context,
        )
        return self._revise_from_judgment(
            question,
            base=base,
            judgment=judgment,
            candidates=candidates,
            conversation_context=conversation_context,
        )

    def _revise_from_judgment(
        self,
        question: str,
        *,
        base: QuerySpec,
        judgment: CandidateJudgment,
        candidates: Sequence[RetrievalCandidate],
        conversation_context: ConversationContext | None,
    ) -> QuerySpec:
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

        query_mode = judgment.query_mode or base.query_mode
        dimensions = [] if judgment.clear_dimensions else list(base.dimensions)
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
                    query_mode=query_mode,
                    binding_model_id=model_ref.model_id,
                    question=question,
                )
                or dimensions
            )
        elif query_mode is QueryMode.TREND:
            grain = judgment.time_grain or infer_time_grain(question)
            model = self._catalog.get_model(model_ref.model_id, model_ref.version)
            time_dimension_names = {
                dimension.name
                for dimension in model.definition.dimensions
                if dimension.data_type in {DataType.DATE, DataType.DATETIME}
            }
            dimensions = [
                item.model_copy(update={"grain": grain})
                if item.name in time_dimension_names
                else item
                for item in dimensions
            ]
            if not any(item.name in time_dimension_names for item in dimensions):
                dimensions.insert(
                    0,
                    DimensionSelection(
                        name=model.definition.default_time_dimension,
                        grain=grain,
                    ),
                )

        parsed_time = self._time_scope(question, _slot_values(conversation_context))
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

        filters = self._overlay_filters(
            base.filters,
            judgment=judgment,
            candidates=candidates,
        )

        order_by = base.order_by
        if (
            judgment.query_mode is not None
            or judgment.ranking_direction is not None
            or query_mode is QueryMode.TREND
        ):
            order_by = self._order_terms(
                question,
                query_mode,
                [metric_ref.metric_id],
                dimensions,
                ranking_direction=judgment.ranking_direction,
            )
        limit = judgment.ranking_limit or parse_top_n(question) or base.limit
        return base.model_copy(
            update={
                "model_ids": [model_ref],
                "metrics": [metric_ref],
                "query_mode": query_mode,
                "dimensions": dimensions,
                "filters": filters,
                "time_range": time_range,
                "order_by": order_by,
                "limit": limit,
            }
        )

    def _retrieve_and_judge(
        self,
        question: str,
        *,
        model_ids: Sequence[str] = (),
        principal: Principal | None = None,
        slot_values: Mapping[str, object] | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> tuple[RetrievalResult, CandidateJudgment, list[RetrievalCandidate]]:
        slot_entities = _slot_entities(conversation_context)
        mention_entities = _mention_entities(conversation_context)
        request = RetrievalRequest(
            tenant_id=(
                principal.tenant_id if principal is not None else self._tenant_id
            ),
            question=_retrieval_query(
                question,
                slot_values,
                conversation_context=conversation_context,
            ),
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
        schema_mapping = self._schema_mapper.map(
            question,
            retrieved.candidates,
            slot_values=slot_values,
            slot_entities=slot_entities,
            mention_entities=mention_entities,
        )
        _validate_explicit_slot_constraints(question, retrieved.candidates)
        blocking_mapping = next(
            (group for group in schema_mapping.ambiguity_groups if group.candidates),
            None,
        )
        if blocking_mapping is not None:
            raise _schema_mapping_ambiguity_error(
                blocking_mapping,
                retrieved.candidates,
            )
        judgment = self._judge.judge(
            question,
            retrieved.candidates,
            intent_hint=None,
            context=_candidate_context(
                schema_mapping=schema_mapping,
                slot_values=slot_values,
                slot_entities=slot_entities,
                mention_entities=mention_entities,
                conversation_context=conversation_context,
            ),
        )
        validated = CandidateJudgmentValidator(retrieved.candidates).validate(judgment)
        validated = _apply_slot_entity_constraints(
            validated,
            slot_entities,
            retrieved.candidates,
        )
        validated = _apply_deterministic_metric_matches(
            validated,
            schema_mapping,
        )
        validated = _apply_deterministic_dimension_value_matches(
            validated,
            schema_mapping,
        )
        _validate_deterministic_dimensions_bound(
            validated,
            schema_mapping,
        )
        _validate_unresolved_judgment_terms(
            validated,
            question=question,
            candidates=retrieved.candidates,
            time_parser=self._time_parser,
        )
        if _has_blocking_ambiguity(validated):
            clarification = validated.clarification or _ambiguity_message(
                validated,
                retrieved.candidates,
            )
            raise BiAgentError(
                "semantic_clarification_required",
                clarification,
                status_code=422,
                details=_ambiguity_details(validated, retrieved.candidates),
            )
        return retrieved, validated, retrieved.candidates

    def _time_scope(
        self,
        question: str,
        slot_values: Mapping[str, object],
    ) -> ResolvedTimeScope | None:
        parsed = self._time_parser.parse(question)
        for slot in ("time", "time_range", "relative_time", "date_range"):
            value = slot_values.get(slot)
            if not isinstance(value, str):
                continue
            override = self._time_parser.parse(value)
            if override is not None:
                parsed = override
        return parsed

    def _comparison_scope(
        self,
        question: str,
        slot_values: Mapping[str, object],
    ) -> ResolvedComparisonScope | None:
        comparison = self._time_parser.comparison_for(question)
        for slot in ("comparison_period", "comparison_time"):
            value = slot_values.get(slot)
            if not isinstance(value, str):
                continue
            override = self._time_parser.comparison_for(value)
            if override is not None:
                comparison = override
        return comparison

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
                grain = judgment.time_grain or infer_time_grain(question)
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
                        grain=judgment.time_grain or infer_time_grain(question),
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

    def _overlay_filters(
        self,
        base_filters: Sequence[FilterExpr],
        *,
        judgment: CandidateJudgment,
        candidates: Sequence[RetrievalCandidate],
    ) -> list[FilterExpr]:
        filters = [] if judgment.clear_filters else list(base_filters)
        candidate_by_id = _candidate_by_id(candidates)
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
        return filters

    @staticmethod
    def _order_terms(
        question: str,
        query_mode: QueryMode,
        metric_ids: list[str],
        dimensions: list[DimensionSelection],
        *,
        ranking_direction: OrderDirection | None = None,
    ) -> list[OrderTerm]:
        del question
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
                    direction=ranking_direction or OrderDirection.DESC,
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


def _slot_values(
    context: ConversationContext | None,
) -> dict[str, object]:
    if context is None:
        return {}
    result: dict[str, object] = {}
    for slot, item in context.resolved_slots.items():
        if slot == "question":
            continue
        if isinstance(item, ConversationSlotValue):
            result[slot] = item.value
    return result


def _slot_entities(
    context: ConversationContext | None,
) -> dict[str, SchemaCandidateRef]:
    if context is None:
        return {}
    return {
        slot: item.entity
        for slot, item in context.resolved_slots.items()
        if isinstance(item, ConversationSlotValue) and item.entity is not None
    }


def _active_query_spec(
    context: ConversationContext | None,
) -> QuerySpec | None:
    if context is None:
        return None
    if context.active_query_spec is not None:
        return context.active_query_spec
    for turn in reversed(context.recent_turns):
        if turn.query_spec is not None:
            return turn.query_spec
    return None


def _active_comparison_request(
    context: ConversationContext | None,
) -> ComparisonRequest | None:
    if context is None:
        return None
    if context.active_comparison_request is not None:
        return context.active_comparison_request
    for turn in reversed(context.recent_turns):
        if turn.comparison_request is not None:
            return turn.comparison_request
    return None


def _resolve_conversation_operation(
    judgment: CandidateJudgment,
) -> ConversationOperation:
    if judgment.conversation_operation is not None:
        return judgment.conversation_operation
    raise BiAgentError(
        "llm_intent_judgment_missing",
        "模型没有给出新查询或追问的结构化判断，请重试。",
        status_code=502,
    )


def _mention_entities(
    context: ConversationContext | None,
) -> dict[str, SchemaCandidateRef]:
    if context is None:
        return {}
    result: dict[str, SchemaCandidateRef] = {}
    for item in context.resolved_slots.values():
        if (
            isinstance(item, ConversationSlotValue)
            and item.mention is not None
            and item.entity is not None
        ):
            result.setdefault(item.mention, item.entity)
    return result


def _retrieval_query(
    question: str,
    slot_values: Mapping[str, object] | None,
    *,
    conversation_context: ConversationContext | None = None,
) -> str:
    values: list[str] = [
        value.strip()
        for value in (slot_values or {}).values()
        if isinstance(value, str) and value.strip()
    ]
    if conversation_context is not None:
        active_query = _active_query_spec(conversation_context)
        if active_query is not None:
            values.extend(item.metric_id for item in active_query.metrics)
            values.extend(item.name for item in active_query.dimensions)
            values.extend(item.model_id for item in active_query.model_ids)
            values.extend(item.field for item in active_query.filters)
            values.extend(str(item.value) for item in active_query.filters)
        active_comparison = _active_comparison_request(conversation_context)
        if active_comparison is not None:
            values.extend(
                (
                    active_comparison.model_id,
                    active_comparison.metric_id,
                    active_comparison.dimension.name,
                    *(item.field for item in active_comparison.filters),
                    *(str(item.value) for item in active_comparison.filters),
                )
            )
        values.extend(
            turn.user_text for turn in reversed(conversation_context.recent_turns)
        )
    return "\n".join(dict.fromkeys((question, *values)))[:4000]


def _candidate_context(
    *,
    schema_mapping: SchemaMappingResult,
    slot_values: Mapping[str, object] | None,
    slot_entities: Mapping[str, SchemaCandidateRef],
    mention_entities: Mapping[str, SchemaCandidateRef],
    conversation_context: ConversationContext | None,
) -> dict[str, object]:
    result: dict[str, object] = {
        "schema_mapping": schema_mapping.model_dump(mode="json"),
        "resolved_slots": dict(slot_values or {}),
        "resolved_slot_entities": {
            slot: entity.model_dump(mode="json")
            for slot, entity in slot_entities.items()
        },
        "resolved_mention_entities": {
            mention: entity.model_dump(mode="json")
            for mention, entity in mention_entities.items()
        },
    }
    if conversation_context is not None:
        active_query = _active_query_spec(conversation_context)
        active_comparison = _active_comparison_request(conversation_context)
        result["conversation"] = {
            "conversation_id": conversation_context.conversation_id,
            "state_revision": conversation_context.state_revision,
            "active_question": conversation_context.active_question,
            "active_mode": (
                conversation_context.mode.value
                if conversation_context.mode is not None
                else None
            ),
            "resolved_slots": {
                slot: item.model_dump(mode="json")
                for slot, item in conversation_context.resolved_slots.items()
            },
            "answered_slots": list(conversation_context.answered_slots),
            "pending_clarification": (
                conversation_context.pending_clarification.model_dump(mode="json")
                if conversation_context.pending_clarification is not None
                else None
            ),
            "active_query_spec": (
                active_query.model_dump(mode="json")
                if active_query is not None
                else None
            ),
            "active_comparison_request": (
                active_comparison.model_dump(mode="json")
                if active_comparison is not None
                else None
            ),
            "recent_turns": [
                item.model_dump(mode="json")
                for item in conversation_context.recent_turns
            ],
            "current_datetime": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        }
    return result


_EXPLICIT_GROUPING_CLAUSE = re.compile(
    r"(?:按|按照)(?P<group>[^，。,.?？\n]{1,80}?)"
    r"(?:查看|统计|拆分|拆|分组|汇总|显示|看)"
)
_GROUP_SEPARATOR = re.compile(r"(?:和|与|及|、|，|,)")
_EXPLICIT_FILTER_CLAUSE = re.compile(
    r"(?:只看|仅看|筛选(?:为|出)?|过滤(?:为|出)?|限定(?:为|在)?|限制(?:为|在)?|其中)"
    r"(?P<filter>[^，。,.?？\n]{1,80})"
)
_FILTER_TERMINATOR = re.compile(
    r"(?:的|按|按照|查看|统计|分析|拆分|拆|分组|汇总|显示|看)"
)
_TIME_BUCKET_TERMS = {
    "天",
    "日",
    "周",
    "月",
    "季度",
    "年",
    "日期",
    "时间",
    "day",
    "week",
    "month",
    "quarter",
    "year",
    "date",
    "time",
}
_RELATIVE_TIME_TERMS = re.compile(
    r"(?:今天|今日|昨天|昨日|本周|上周|本月|上月|本季度|上季度|"
    r"最近\d+[天日周月年]|近\d+[天日周月年]|过去\d+[天日周月年]|"
    r"today|yesterday|thisweek|lastweek|thismonth|lastmonth|"
    r"recent\d+days?|last\d+days?)"
)
_QUERY_STRUCTURAL_TERMS = {
    "查询",
    "查",
    "查看",
    "看",
    "显示",
    "展示",
    "统计",
    "分析",
    "计算",
    "按",
    "按照",
    "分组",
    "维度",
    "只看",
    "仅看",
    "筛选",
    "过滤",
    "同比",
    "环比",
    "对比",
    "比较",
    "变化",
    "增长",
    "下降",
    "趋势",
    "排名",
    "占比",
    "构成",
    "分布",
    "最近",
    "每天",
    "每日",
    "每周",
    "每月",
    "为什么",
    "原因",
    "归因",
}
_RANKING_LIMIT_TERM = re.compile(
    r"^(?:(?:前|top)\d{1,3}(?:名|位|个)?|第\d{1,3}(?:名|位)?)$"
)


def _validate_explicit_slot_constraints(
    question: str,
    candidates: Sequence[RetrievalCandidate],
) -> None:
    """Reject explicit grouping/filter phrases that the semantic layer cannot resolve.

    The audit is deliberately independent of a specific business field. Any
    explicit grouping or filter operand must correspond to published metadata.
    """

    dimension_terms = [
        _normalized_business_term(value)
        for candidate in candidates
        if candidate.entity_type is RetrieverEntityType.DIMENSION
        for value in _candidate_business_terms(candidate)
    ]
    dimension_terms = [value for value in dimension_terms if value]
    unresolved_dimensions: list[str] = []
    for clause in _EXPLICIT_GROUPING_CLAUSE.finditer(question):
        for raw_segment in _GROUP_SEPARATOR.split(clause.group("group")):
            segment = raw_segment.strip()
            if not segment:
                continue
            segment_key = _normalized_business_term(segment)
            if segment_key in _TIME_BUCKET_TERMS:
                continue
            if any(
                segment_key in term or term in segment_key for term in dimension_terms
            ):
                continue
            unresolved_dimensions.append(segment)
    if unresolved_dimensions:
        unknown = "、".join(dict.fromkeys(unresolved_dimensions))
        raise BiAgentError(
            "dimension_not_found",
            f"未识别或未发布的业务维度：{unknown}",
            status_code=422,
            details={
                "slot": "dimension",
                "mentions": list(dict.fromkeys(unresolved_dimensions)),
            },
        )

    filter_terms = [
        _normalized_business_term(value)
        for candidate in candidates
        if candidate.entity_type
        in {
            RetrieverEntityType.METRIC,
            RetrieverEntityType.DIMENSION,
            RetrieverEntityType.DIMENSION_VALUE,
        }
        for value in _candidate_business_terms(candidate)
    ]
    filter_terms = [value for value in filter_terms if value]
    unresolved_filters: list[str] = []
    for clause in _EXPLICIT_FILTER_CLAUSE.finditer(question):
        raw_filter = _FILTER_TERMINATOR.split(clause.group("filter"), maxsplit=1)[0]
        for segment in _GROUP_SEPARATOR.split(raw_filter):
            cleaned = segment.strip()
            if not cleaned:
                continue
            key = _normalized_business_term(cleaned)
            if cleaned.startswith("前") or cleaned.lower().startswith("top"):
                continue
            if _RELATIVE_TIME_TERMS.search(key):
                continue
            if any(key in term or term in key for term in filter_terms):
                continue
            unresolved_filters.append(cleaned)
    if unresolved_filters:
        unknown = "、".join(dict.fromkeys(unresolved_filters))
        raise BiAgentError(
            "dimension_value_binding_incomplete",
            f"未识别或未发布的筛选条件：{unknown}",
            status_code=422,
            details={
                "slot": "dimension_value",
                "mentions": list(dict.fromkeys(unresolved_filters)),
            },
        )


def _candidate_business_terms(candidate: RetrievalCandidate) -> list[str]:
    metadata = candidate.metadata
    aliases = metadata.get("aliases", [])
    terms: list[object] = [
        candidate.display_name,
        metadata.get("canonical_name"),
        metadata.get("english_name"),
        metadata.get("dimension_name"),
        metadata.get("description"),
    ]
    if isinstance(aliases, list):
        terms.extend(aliases)
    return [value for value in terms if isinstance(value, str) and value.strip()]


def _normalized_business_term(value: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFKC", value).casefold()
        if not character.isspace()
    )


def _apply_slot_entity_constraints(
    judgment: CandidateJudgment,
    slot_entities: Mapping[str, SchemaCandidateRef],
    candidates: Sequence[RetrievalCandidate],
) -> CandidateJudgment:
    if not slot_entities:
        return judgment
    offered = {
        (
            candidate.entity_type.value,
            candidate.entity_id,
            candidate.version,
        )
        for candidate in candidates
    }
    selections = list(judgment.selections)
    for slot, entity in slot_entities.items():
        key = (entity.entity_type.value, entity.entity_id, entity.version)
        if key not in offered:
            raise BiAgentError(
                "resolved_slot_candidate_unavailable",
                f"槽位 {slot} 选择的候选已不可用，请重新确认",
                status_code=409,
                details={"slot": slot},
            )

    pinned_types = {entity.entity_type for entity in slot_entities.values()}
    for entity_type in pinned_types:
        if entity_type in {
            RetrieverEntityType.METRIC,
            RetrieverEntityType.SEMANTIC_MODEL,
        }:
            selections = [
                item for item in selections if item.entity_type is not entity_type
            ]
            continue
        selections = [
            item
            for item in selections
            if not (
                item.entity_type is entity_type
                and item.reason_code is CandidateReasonCode.AMBIGUOUS
            )
        ]

    for entity in slot_entities.values():
        exact = next(
            (
                item
                for item in selections
                if (
                    item.entity_type is entity.entity_type
                    and item.entity_id == entity.entity_id
                    and item.version == entity.version
                )
            ),
            None,
        )
        if exact is not None:
            continue
        selections.append(
            CandidateSelection(
                entity_id=entity.entity_id,
                version=entity.version,
                entity_type=entity.entity_type,
                role=_default_role(entity.entity_type),
                confidence=1.0,
                reason_code=CandidateReasonCode.NAME_MATCH,
            )
        )

    return judgment.model_copy(update={"selections": selections})


def _default_role(entity_type: RetrieverEntityType) -> str:
    return {
        RetrieverEntityType.METRIC: "metric",
        RetrieverEntityType.DIMENSION: "dimension",
        RetrieverEntityType.DIMENSION_VALUE: "dimension_value",
        RetrieverEntityType.SEMANTIC_MODEL: "semantic_model",
    }.get(entity_type, "semantic_entity")


def _apply_deterministic_metric_matches(
    judgment: CandidateJudgment,
    mapping: SchemaMappingResult,
) -> CandidateJudgment:
    required: list[tuple[str, int | None]] = []
    seen: set[tuple[str, int | None]] = set()
    for match in mapping.matches:
        if len(match.candidates) != 1:
            continue
        candidate = match.candidates[0]
        if candidate.entity_type is not RetrieverEntityType.METRIC:
            continue
        key = (candidate.entity_id, candidate.version)
        if key in seen:
            continue
        seen.add(key)
        required.append(key)
    if not required:
        return judgment
    if len(required) > 1 and judgment.ambiguous_groups:
        return judgment

    non_metrics = [
        selection
        for selection in judgment.selections
        if selection.entity_type is not RetrieverEntityType.METRIC
    ]
    deterministic_metrics = [
        CandidateSelection(
            entity_id=metric_id,
            version=version,
            entity_type=RetrieverEntityType.METRIC,
            role="metric",
            confidence=1.0,
            reason_code=CandidateReasonCode.NAME_MATCH,
        )
        for metric_id, version in required
    ]
    return judgment.model_copy(
        update={"selections": [*deterministic_metrics, *non_metrics]}
    )


def _apply_deterministic_dimension_value_matches(
    judgment: CandidateJudgment,
    mapping: SchemaMappingResult,
) -> CandidateJudgment:
    selections = list(judgment.selections)
    seen = {
        (item.entity_type.value, item.entity_id, item.version)
        for item in selections
        if item.entity_type is not None
    }
    for match in mapping.matches:
        if len(match.candidates) != 1:
            continue
        candidate = match.candidates[0]
        if candidate.entity_type is not RetrieverEntityType.DIMENSION_VALUE:
            continue
        key = (
            candidate.entity_type.value,
            candidate.entity_id,
            candidate.version,
        )
        if key in seen:
            continue
        seen.add(key)
        selections.append(
            CandidateSelection(
                entity_id=candidate.entity_id,
                version=candidate.version,
                entity_type=candidate.entity_type,
                role="dimension_value",
                confidence=1.0,
                reason_code=CandidateReasonCode.NAME_MATCH,
            )
        )
    return judgment.model_copy(update={"selections": selections})


def _validate_unresolved_judgment_terms(
    judgment: CandidateJudgment,
    *,
    question: str,
    candidates: Sequence[RetrievalCandidate],
    time_parser: DeterministicTimeParser,
) -> None:
    known_terms = [
        _normalized_business_term(value)
        for candidate in candidates
        for value in _candidate_business_terms(candidate)
    ]
    known_terms = [item for item in known_terms if item]
    time_scope = time_parser.parse(question)
    time_phrase = (
        _normalized_business_term(time_scope.source_phrase)
        if time_scope is not None and time_scope.source_phrase
        else ""
    )
    unresolved: list[str] = []
    for item in judgment.unresolved_terms:
        if not isinstance(item, str) or not item.strip():
            continue
        normalized = _normalized_business_term(item)
        if not normalized:
            continue
        if any(normalized in term for term in known_terms):
            continue
        if time_phrase and (normalized in time_phrase or time_phrase in normalized):
            continue
        if normalized in _QUERY_STRUCTURAL_TERMS or _RANKING_LIMIT_TERM.fullmatch(
            normalized
        ):
            continue
        unresolved.append(item.strip())
    if not unresolved:
        return
    terms = list(dict.fromkeys(unresolved))
    raise BiAgentError(
        "semantic_clarification_required",
        "以下业务术语未映射到已发布语义资产：" + "、".join(terms),
        status_code=422,
        details={"slot": "semantic_entity", "terms": terms},
    )


def _validate_deterministic_dimensions_bound(
    judgment: CandidateJudgment,
    mapping: SchemaMappingResult,
) -> None:
    selected = {
        (item.entity_type.value, item.entity_id, item.version)
        for item in judgment.selections
        if item.entity_type is not None
    }
    missing: list[str] = []
    for match in mapping.matches:
        if len(match.candidates) != 1:
            continue
        candidate = match.candidates[0]
        if candidate.entity_type is not RetrieverEntityType.DIMENSION:
            continue
        key = (
            candidate.entity_type.value,
            candidate.entity_id,
            candidate.version,
        )
        if key not in selected:
            missing.append(match.mention)
    if not missing:
        return
    terms = list(dict.fromkeys(missing))
    raise BiAgentError(
        "semantic_binding_incomplete",
        "显式业务维度未被语义绑定：" + "、".join(terms),
        status_code=422,
        details={"slot": "dimension", "mentions": terms},
    )


def _schema_mapping_ambiguity_error(
    group: SchemaAmbiguityGroup,
    candidates: Sequence[RetrievalCandidate],
) -> BiAgentError:
    options = _clarification_options(group.candidates, candidates)
    labels = [item["label"] for item in options]
    message = f"业务术语“{group.mention}”对应多个已发布候选。可选：" + "、".join(
        label for label in labels if isinstance(label, str)
    )
    return BiAgentError(
        "semantic_clarification_required",
        message,
        status_code=422,
        details={
            "slot": group.slot or _slot_for_entity_type(group.entity_type),
            "mention": group.mention,
            "options": options,
        },
    )


def _ambiguity_details(
    judgment: CandidateJudgment,
    candidates: Sequence[RetrievalCandidate],
) -> dict[str, object]:
    selected_ids = {
        selection.entity_id
        for selection in judgment.selections
        if selection.reason_code is not CandidateReasonCode.AMBIGUOUS
    }
    unresolved = next(
        (
            group
            for group in judgment.ambiguous_groups
            if len([item for item in group if item in selected_ids]) != 1
        ),
        [],
    )
    option_candidates = [
        candidate for candidate in candidates if candidate.entity_id in unresolved
    ]
    return {
        "slot": "semantic_entity",
        "options": _ambiguity_options(option_candidates),
    }


def _clarification_options(
    refs: Sequence[SchemaCandidateRef],
    candidates: Sequence[RetrievalCandidate],
) -> list[dict[str, object]]:
    by_identity = {
        (
            candidate.entity_type.value,
            candidate.entity_id,
            candidate.version,
        ): candidate
        for candidate in candidates
    }
    result: list[dict[str, object]] = []
    seen: set[tuple[str, str, int | None]] = set()
    for ref in refs:
        type_value = ref.entity_type.value
        key = (type_value, ref.entity_id, ref.version)
        if key in seen:
            continue
        seen.add(key)
        candidate = by_identity.get(key)
        if candidate is not None:
            result.append(_candidate_option(candidate))
    return _distinct_option_labels(result)


def _ambiguity_options(
    candidates: Sequence[RetrievalCandidate],
) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    seen: set[tuple[str, str, int | None]] = set()
    for candidate in candidates:
        key = (
            candidate.entity_type.value,
            candidate.entity_id,
            candidate.version,
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(_candidate_option(candidate))
    return _distinct_option_labels(result)


def _distinct_option_labels(
    options: list[dict[str, object]],
) -> list[dict[str, object]]:
    counts: dict[str, int] = {}
    for option in options:
        label = str(option.get("label", ""))
        counts[label] = counts.get(label, 0) + 1
    used: set[str] = set()
    result: list[dict[str, object]] = []
    for option in options:
        base_label = str(option.get("label", ""))
        label = base_label
        if counts.get(base_label, 0) > 1:
            description = str(option.get("description", "")).strip()
            fallback = str(option.get("entity_id", option.get("option_id", "")))
            detail = description or fallback
            version = option.get("version")
            if isinstance(version, int):
                detail = f"{detail} · v{version}"
            label = f"{base_label}（{detail}）"
        if label in used:
            label = f"{label} [{option.get('option_id', '')}]"
        used.add(label)
        result.append({**option, "label": label})
    return result


def _candidate_option(candidate: RetrievalCandidate) -> dict[str, object]:
    description = candidate.metadata.get(
        "description",
        candidate.metadata.get("formula", ""),
    )
    return {
        "option_id": (
            f"{candidate.entity_type.value}:{candidate.entity_id}"
            + (f"@{candidate.version}" if candidate.version is not None else "")
        ),
        "label": candidate.display_name,
        "description": str(description).strip(),
        "entity_type": candidate.entity_type.value,
        "entity_id": candidate.entity_id,
        "version": candidate.version,
    }


def _slot_for_entity_type(entity_type: RetrieverEntityType | None) -> str:
    if entity_type is RetrieverEntityType.METRIC:
        return "metric"
    if entity_type is RetrieverEntityType.DIMENSION:
        return "dimension"
    if entity_type is RetrieverEntityType.DIMENSION_VALUE:
        return "dimension_value"
    if entity_type is RetrieverEntityType.SEMANTIC_MODEL:
        return "semantic_model"
    return "semantic_entity"


def _ambiguity_message(
    judgment: CandidateJudgment,
    candidates: Sequence[RetrievalCandidate],
) -> str:
    grouped_ids = {
        entity_id for group in judgment.ambiguous_groups for entity_id in group
    }
    options = _ambiguity_options(
        [candidate for candidate in candidates if candidate.entity_id in grouped_ids]
    )
    if not options:
        return "存在多个可能的业务口径，请明确需要使用的指标或维度。"
    return "存在多个可能的业务口径。可选：" + "、".join(
        str(item["label"]) for item in options
    )
