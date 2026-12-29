"""Chat turn orchestration and structured SSE event generation."""

import asyncio
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from bi_analysis import AnalysisService, ReportService
from bi_contracts import (
    ActionBlock,
    AnalysisBlock,
    AnalysisEvent,
    AnalysisEventType,
    AnalysisPlan,
    AnalysisRunStatus,
    ArtifactRefBlock,
    BiAgentError,
    ChartBlock,
    ChatAvailability,
    ChatMode,
    ChatRequest,
    ChatStreamEvent,
    ChatStreamEventType,
    ChatTurn,
    ChatTurnStatus,
    ClarificationRequest,
    ComparisonRequest,
    CompiledSqlSnapshot,
    Conversation,
    ConversationAction,
    ConversationContext,
    ConversationResultMemory,
    ConversationSummary,
    ConversationTurnMemory,
    DimensionSelection,
    ExecutionBudget,
    KnowledgeQuestion,
    MessageBlock,
    NotFoundError,
    Principal,
    QuerySpec,
    ReportBlock,
    ReportGenerateRequest,
    ResultSet,
    SavedView,
    SaveViewRequest,
    SourcesBlock,
    SubAgentContext,
    SubAgentResult,
    TableBlock,
    TaskNode,
    TaskStatus,
    TextBlock,
)
from bi_knowledge import KnowledgeService
from bi_query import QueryService
from bi_semantic import SemanticCatalog
from bi_visual import ChartBuilder, SavedViewService
from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from bi_agent.conversation_state import (
    ConversationStateManager,
    ConversationStateStore,
)
from bi_agent.planner import QuestionPlanner
from bi_agent.scheduler import AnalysisScheduler

metadata = MetaData()

_CONVERSATION_HISTORY_LIMIT = 12
_CONVERSATION_RESULT_ROW_LIMIT = 20

chat_turns = Table(
    "chat_turns",
    metadata,
    Column("conversation_id", String(36), primary_key=True),
    Column("turn_id", String(36), primary_key=True),
    Column("owner", String(128)),
    Column("user_text", Text, nullable=False),
    Column("response", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

_CLARIFICATION_ERRORS = {
    "ambiguous_dimension_binding",
    "candidate_judgment_ambiguous",
    "comparison_period_required",
    "dimension_not_found",
    "distribution_dimension_required",
    "dimension_value_binding_incomplete",
    "metric_required",
    "question_not_understood",
    "ranking_dimension_required",
    "ranking_order_required",
    "resolved_slot_candidate_unavailable",
    "semantic_binding_incomplete",
    "semantic_clarification_required",
    "semantic_model_incomplete",
    "trend_time_dimension_required",
}


class ChatService:
    """Route chat turns to query, knowledge, analysis, or report capabilities."""

    def __init__(
        self,
        *,
        engine: Engine,
        semantic_catalog: SemanticCatalog,
        query_service: QueryService,
        saved_views: SavedViewService,
        planner: QuestionPlanner,
        chart_builder: ChartBuilder | None = None,
        knowledge_service: KnowledgeService | None = None,
        analysis_service: AnalysisService | None = None,
        report_service: ReportService | None = None,
        on_view_saved: Callable[[SavedView], None] | None = None,
        availability_provider: Callable[[], ChatAvailability] | None = None,
    ) -> None:
        self._semantic_catalog = semantic_catalog
        self._query_service = query_service
        self._saved_views = saved_views
        self._planner = planner
        self._chart_builder = chart_builder or ChartBuilder()
        self._knowledge_service = knowledge_service
        self._analysis_service = analysis_service
        self._report_service = report_service
        self._on_view_saved = on_view_saved
        self._availability_provider = availability_provider
        self._scheduler = AnalysisScheduler(max_parallel=2)
        self._conversation_state_manager = ConversationStateManager()
        self._conversation_state_store = ConversationStateStore(engine)
        metadata.create_all(engine)
        self._engine = engine

    def get_availability(self) -> ChatAvailability:
        if self._availability_provider is None:
            return ChatAvailability(
                available=True,
                message="分析服务已就绪。",
            )
        return self._availability_provider()

    def execute(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None = None,
    ) -> ChatTurn:
        return self._run_tracked_turn(
            request,
            owner=owner,
            principal=principal,
            conversation_id=request.conversation_id or str(uuid4()),
            turn_id=str(uuid4()),
        )

    def stream(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None = None,
    ) -> Iterator[str]:
        conversation_id = request.conversation_id or str(uuid4())
        turn_id = str(uuid4())
        yield render_sse(
            ChatStreamEvent(
                event=ChatStreamEventType.TURN_STARTED,
                event_id=str(uuid4()),
                turn_id=turn_id,
                conversation_id=conversation_id,
            )
        )
        try:
            turn = self._run_tracked_turn(
                request,
                owner=owner,
                principal=principal,
                conversation_id=conversation_id,
                turn_id=turn_id,
            )
        except BiAgentError as exc:
            yield _failed_event(
                turn_id=turn_id,
                conversation_id=conversation_id,
                code=exc.code,
                message=exc.message,
            )
            return
        except Exception as exc:  # Keep the SSE contract stable on unexpected failures.
            yield _failed_event(
                turn_id=turn_id,
                conversation_id=conversation_id,
                code="internal_error",
                message=str(exc),
            )
            return

        if turn.clarification is not None:
            yield render_sse(
                ChatStreamEvent(
                    event=ChatStreamEventType.CLARIFICATION_REQUESTED,
                    event_id=str(uuid4()),
                    turn_id=turn_id,
                    conversation_id=conversation_id,
                    response=turn,
                    clarification=turn.clarification,
                    error_code=turn.error_code,
                    error_message=turn.error_message,
                )
            )

        for analysis_event in turn.analysis_events:
            yield render_sse(
                ChatStreamEvent(
                    event=ChatStreamEventType(analysis_event.event.value),
                    event_id=str(uuid4()),
                    turn_id=turn_id,
                    conversation_id=conversation_id,
                    analysis_event=analysis_event,
                )
            )

        for block in turn.blocks:
            yield render_sse(
                ChatStreamEvent(
                    event=ChatStreamEventType.BLOCK_STARTED,
                    event_id=str(uuid4()),
                    turn_id=turn_id,
                    conversation_id=conversation_id,
                    block=block,
                )
            )
            if isinstance(block, TextBlock):
                for fragment in _text_fragments(block.content):
                    yield render_sse(
                        ChatStreamEvent(
                            event=ChatStreamEventType.BLOCK_DELTA,
                            event_id=str(uuid4()),
                            turn_id=turn_id,
                            conversation_id=conversation_id,
                            delta=fragment,
                        )
                    )
            yield render_sse(
                ChatStreamEvent(
                    event=ChatStreamEventType.BLOCK_COMPLETED,
                    event_id=str(uuid4()),
                    turn_id=turn_id,
                    conversation_id=conversation_id,
                    block=block,
                )
            )
        yield render_sse(
            ChatStreamEvent(
                event=ChatStreamEventType.TURN_COMPLETED,
                event_id=str(uuid4()),
                turn_id=turn_id,
                conversation_id=conversation_id,
                response=turn,
            )
        )

    def get_conversation(
        self,
        conversation_id: str,
        *,
        owner: str | None,
    ) -> Conversation:
        query = chat_turns.select().where(
            chat_turns.c.conversation_id == conversation_id
        )
        if owner is not None:
            query = query.where(chat_turns.c.owner == owner)
        with Session(self._engine) as session:
            rows = (
                session.execute(query.order_by(chat_turns.c.created_at))
                .mappings()
                .all()
            )
        if not rows:
            raise NotFoundError(
                "conversation_not_found",
                f"Conversation {conversation_id} not found",
            )
        turns = [ChatTurn.model_validate(dict(row)["response"]) for row in rows]
        context = self._conversation_state_store.load(
            conversation_id,
            owner=owner,
        )
        return Conversation(
            conversation_id=conversation_id,
            owner=str(rows[0]["owner"]) if rows[0]["owner"] is not None else None,
            turns=turns,
            context=context,
            updated_at=turns[-1].created_at,
        )

    def list_conversations(
        self,
        *,
        owner: str | None,
    ) -> list[ConversationSummary]:
        query = chat_turns.select()
        if owner is not None:
            query = query.where(chat_turns.c.owner == owner)
        with Session(self._engine) as session:
            rows = session.execute(query).mappings().all()
        grouped: dict[str, list[ChatTurn]] = {}
        for row in rows:
            turn = ChatTurn.model_validate(dict(row)["response"])
            grouped.setdefault(turn.conversation_id, []).append(turn)
        summaries: list[ConversationSummary] = []
        for conversation_id, turns in grouped.items():
            ordered = sorted(turns, key=lambda item: item.created_at)
            first = ordered[0]
            latest = ordered[-1]
            title = " ".join(first.user_text.split())[:80]
            preview = _conversation_preview(latest)
            summaries.append(
                ConversationSummary(
                    conversation_id=conversation_id,
                    title=title or "新会话",
                    preview=preview,
                    turn_count=len(ordered),
                    updated_at=latest.created_at,
                )
            )
        return sorted(summaries, key=lambda item: item.updated_at, reverse=True)

    def get_turn(self, turn_id: str, *, owner: str | None) -> ChatTurn:
        query = chat_turns.select().where(chat_turns.c.turn_id == turn_id)
        if owner is not None:
            query = query.where(chat_turns.c.owner == owner)
        with Session(self._engine) as session:
            row = session.execute(query).mappings().one_or_none()
        if row is None:
            raise NotFoundError("chat_turn_not_found", f"Turn {turn_id} not found")
        return ChatTurn.model_validate(dict(row)["response"])

    def _run_tracked_turn(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None,
        conversation_id: str,
        turn_id: str,
    ) -> ChatTurn:
        base_context = self._conversation_state_store.load(
            conversation_id,
            owner=owner,
        )
        history = self._conversation_turn_memory(
            conversation_id,
            owner=owner,
        )
        if history:
            base_context = base_context.model_copy(update={"recent_turns": history})
        resolved_mode = self._resolve_mode(request, base_context)
        turn_state = self._conversation_state_manager.begin_turn(
            base_context,
            request,
            mode=resolved_mode,
            has_explicit_plan=(
                request.query_spec is not None or request.comparison_request is not None
            ),
        )
        mode = turn_state.context.mode or resolved_mode
        planning_message = turn_state.question

        try:
            turn = self._execute_with_ids(
                request,
                owner=owner,
                principal=principal,
                conversation_id=conversation_id,
                turn_id=turn_id,
                planning_message=planning_message,
                mode_override=mode,
                conversation_context=turn_state.context,
            )
            completed_context = self._conversation_state_manager.with_success(
                turn_state.context,
                turn,
                mode=mode,
            )
            self._conversation_state_store.save(
                completed_context,
                owner=owner,
                expected_revision=base_context.state_revision,
            )
            self._save_turn(turn, owner=owner)
            return turn
        except BiAgentError as exc:
            if _is_clarification_error(exc):
                clarification_context = (
                    self._conversation_state_manager.with_clarification(
                        turn_state.context,
                        question_id=turn_id,
                        mode=mode,
                        error=exc,
                        original_message=planning_message,
                    )
                )
                pending = clarification_context.pending_clarification
                if pending is None:
                    raise AssertionError("clarification state is missing") from exc
                turn = self._clarification_turn(
                    request,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    clarification=pending,
                )
                self._conversation_state_store.save(
                    clarification_context,
                    owner=owner,
                    expected_revision=base_context.state_revision,
                )
                self._save_turn(turn, owner=owner)
                return turn
            self._save_failure_turn(
                request,
                conversation_id=conversation_id,
                turn_id=turn_id,
                owner=owner,
                code=exc.code,
                message=exc.message,
            )
            raise
        except Exception as exc:
            self._save_failure_turn(
                request,
                conversation_id=conversation_id,
                turn_id=turn_id,
                owner=owner,
                code="internal_error",
                message=str(exc),
            )
            raise

    def _execute_with_ids(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None,
        conversation_id: str,
        turn_id: str,
        planning_message: str,
        mode_override: ChatMode,
        conversation_context: ConversationContext,
    ) -> ChatTurn:
        prepared: dict[str, tuple[ChatMode, ChatRequest]] = {}
        answered: dict[str, ChatTurn] = {}
        failures: dict[str, BiAgentError] = {}
        prepare_task_id = "prepare_question"
        answer_task_id = "answer_question"

        async def prepare_task(
            context: SubAgentContext,
            node: TaskNode,
        ) -> SubAgentResult:
            del context, node

            def execute() -> SubAgentResult:
                mode = mode_override
                prepared["value"] = (
                    mode,
                    self._prepare_request(
                        request,
                        mode=mode,
                        principal=principal,
                        planning_message=planning_message,
                        conversation_context=conversation_context,
                    ),
                )
                return SubAgentResult(
                    task_id=prepare_task_id,
                    status=TaskStatus.SUCCEEDED,
                    summary="问题分类和语义映射已完成",
                    conclusion={"mode": mode.value},
                )

            try:
                return await asyncio.to_thread(execute)
            except BiAgentError as exc:
                failures[prepare_task_id] = exc
                raise

        async def answer_task(
            context: SubAgentContext,
            node: TaskNode,
        ) -> SubAgentResult:
            del context, node

            def execute() -> SubAgentResult:
                mode, mapped_request = prepared["value"]
                if mode is ChatMode.KNOWLEDGE:
                    turn = self._knowledge_turn(
                        mapped_request,
                        owner=owner,
                        conversation_id=conversation_id,
                        turn_id=turn_id,
                    )
                elif mode is ChatMode.ANALYSIS:
                    turn = self._analysis_turn(
                        mapped_request,
                        owner=owner,
                        principal=principal,
                        conversation_id=conversation_id,
                        turn_id=turn_id,
                    )
                elif mode is ChatMode.REPORT:
                    turn = self._report_turn(
                        mapped_request,
                        owner=owner,
                        principal=principal,
                        conversation_id=conversation_id,
                        turn_id=turn_id,
                    )
                else:
                    turn = self._query_turn(
                        mapped_request,
                        owner=owner,
                        principal=principal,
                        conversation_id=conversation_id,
                        turn_id=turn_id,
                        conversation_context=conversation_context,
                    )
                answered["value"] = turn
                return SubAgentResult(
                    task_id=answer_task_id,
                    status=TaskStatus.SUCCEEDED,
                    summary="问题已通过受控能力执行",
                    conclusion={"mode": mode.value},
                    evidence_ids=_turn_evidence_ids(turn),
                )

            try:
                return await asyncio.to_thread(execute)
            except BiAgentError as exc:
                failures[answer_task_id] = exc
                raise

        plan = AnalysisPlan(
            plan_id=f"chat:{turn_id}",
            intent="data_agent_question",
            question=planning_message,
            budget=ExecutionBudget(
                max_parallel=2,
                max_subtasks=2,
                max_depth=1,
                timeout_seconds=120.0,
            ),
            nodes=[
                TaskNode(
                    task_id=prepare_task_id,
                    kind="semantic_mapping",
                    title="理解问题并绑定语义查询",
                    allowed_tools=["semantic_mapping"],
                    budget=ExecutionBudget(
                        max_parallel=1,
                        max_subtasks=1,
                        max_depth=1,
                        timeout_seconds=120.0,
                    ),
                ),
                TaskNode(
                    task_id=answer_task_id,
                    kind="controlled_capability_execution",
                    title="执行受控查询、分析或知识任务",
                    depends_on=[prepare_task_id],
                    allowed_tools=["semantic_query"],
                    budget=ExecutionBudget(
                        max_parallel=1,
                        max_subtasks=1,
                        max_depth=1,
                        timeout_seconds=60.0,
                    ),
                ),
            ],
        )
        scheduler_principal = principal or Principal(
            user_id=owner or "anonymous",
            roles=[],
        )
        scheduled = self._scheduler.execute(
            plan,
            {
                prepare_task_id: prepare_task,
                answer_task_id: answer_task,
            },
            principal=scheduler_principal,
            parent_run_id=turn_id,
        )
        if scheduled.run.status is not AnalysisRunStatus.SUCCEEDED:
            failure = failures.get(answer_task_id) or failures.get(prepare_task_id)
            if failure is not None:
                raise failure
            task_errors = {
                task_id: result.error_code
                for task_id, result in scheduled.run.task_results.items()
                if result.error_code
            }
            raise BiAgentError(
                "analysis_run_failed",
                "数据 Agent 调度任务失败：" + str(task_errors),
                status_code=500,
            )
        turn = answered.get("value")
        if turn is None:
            raise BiAgentError(
                "analysis_run_incomplete",
                "数据 Agent 没有生成最终回答",
                status_code=500,
            )
        turn = turn.model_copy(update={"analysis_events": list(scheduled.events)})
        return turn

    def _query_turn(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None,
        conversation_id: str,
        turn_id: str,
        conversation_context: ConversationContext,
    ) -> ChatTurn:
        query_spec = request.query_spec
        if query_spec is None:
            query_spec = self._planner.plan_turn(
                request.message,
                principal=principal,
                conversation_context=conversation_context,
            )
        result = self._query_service.execute(
            query_spec,
            requested_by=owner,
            principal=principal,
        )
        chart_labels = self._chart_labels(query_spec)
        chart = self._chart_builder.build(
            query_spec,
            result,
            metric_labels=chart_labels,
        )
        blocks: list[MessageBlock] = [
            TextBlock(
                block_id=str(uuid4()),
                content=_result_summary(
                    query_spec,
                    result,
                    chart.title,
                    chart_labels,
                ),
            ),
            TableBlock(
                block_id=str(uuid4()),
                query_run_id=result.query_run_id,
                columns=result.columns,
                rows=result.rows,
                total_rows=result.total_rows,
                truncated=result.truncated,
            ),
            ChartBlock(
                block_id=str(uuid4()),
                query_run_id=result.query_run_id,
                chart=chart,
            ),
        ]
        saved_view: SavedView | None = None
        if request.save_to_workspace:
            versions = {item.metric_id: item.version for item in result.metric_versions}
            pinned_query_spec = query_spec.model_copy(
                update={
                    "metrics": [
                        metric.model_copy(
                            update={
                                "version": versions.get(
                                    metric.metric_id, metric.version
                                )
                            }
                        )
                        for metric in query_spec.metrics
                    ]
                }
            )
            saved_view = self._saved_views.save(
                SaveViewRequest(
                    name=request.workspace_name or chart.title,
                    query_spec=pinned_query_spec,
                    chart_spec=chart,
                    query_run_id=result.query_run_id,
                ),
                owner=owner,
                metric_versions=result.metric_versions,
            )
            if self._on_view_saved is not None:
                self._on_view_saved(saved_view)
            blocks.append(
                ArtifactRefBlock(
                    block_id=str(uuid4()),
                    artifact_type="saved_view",
                    artifact_id=saved_view.view_id,
                    label=f"已保存：{saved_view.name}",
                )
            )
        else:
            blocks.append(
                ActionBlock(
                    block_id=str(uuid4()),
                    action="save_to_workspace",
                    label="保存到工作台",
                    suggested_name=request.workspace_name or chart.title,
                )
            )
        return ChatTurn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            user_text=request.message,
            query_spec=query_spec,
            blocks=blocks,
            result=result,
            saved_view=saved_view,
            sql_snapshots=self._sql_snapshots(
                [(result.query_run_id, "requested_query")]
            ),
            created_at=utc_now(),
        )

    def _knowledge_turn(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        conversation_id: str,
        turn_id: str,
    ) -> ChatTurn:
        if self._knowledge_service is None:
            raise BiAgentError(
                "knowledge_unavailable",
                "Knowledge service is not configured",
                status_code=503,
            )
        answer = self._knowledge_service.ask(
            KnowledgeQuestion(question=request.message)
        )
        return ChatTurn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            user_text=request.message,
            blocks=[
                TextBlock(block_id=str(uuid4()), content=answer.answer),
                SourcesBlock(
                    block_id=str(uuid4()),
                    citations=answer.citations,
                ),
            ],
            created_at=utc_now(),
        )

    def _analysis_turn(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None,
        conversation_id: str,
        turn_id: str,
    ) -> ChatTurn:
        if self._analysis_service is None:
            raise BiAgentError(
                "analysis_unavailable",
                "Analysis service is not configured",
                status_code=503,
            )
        comparison = self._comparison_request(request, principal)
        analysis = self._analysis_service.compare(
            comparison,
            principal=principal,
        )
        analysis_events = _analysis_events(analysis)
        return ChatTurn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            user_text=request.message,
            comparison_request=comparison,
            blocks=[
                TextBlock(
                    block_id=str(uuid4()),
                    content=analysis.findings[0].statement,
                ),
                AnalysisBlock(
                    block_id=str(uuid4()),
                    analysis=analysis,
                ),
            ],
            sql_snapshots=self._sql_snapshots(
                (item.query_run_id, item.summary or "analysis_query")
                for item in analysis.evidence
                if item.query_run_id is not None
            ),
            analysis_events=analysis_events,
            created_at=utc_now(),
        )

    def _report_turn(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None,
        conversation_id: str,
        turn_id: str,
    ) -> ChatTurn:
        if self._report_service is None:
            raise BiAgentError(
                "report_unavailable",
                "Report service is not configured",
                status_code=503,
            )
        comparison = self._comparison_request(request, principal)
        title = request.message.strip()[:120]
        report = self._report_service.generate(
            ReportGenerateRequest(
                title=title,
                description="由智能分析会话生成",
                analysis=comparison,
            ),
            owner=owner,
            principal=principal,
        )
        summary = report.sections[0].content if report.sections else report.title
        return ChatTurn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            user_text=request.message,
            comparison_request=comparison,
            blocks=[
                TextBlock(
                    block_id=str(uuid4()),
                    content=f"已生成分析简报：{report.title}。",
                ),
                ReportBlock(
                    block_id=str(uuid4()),
                    report_id=report.report_id,
                    title=report.title,
                    summary=summary,
                ),
            ],
            sql_snapshots=self._sql_snapshots(
                (item.query_run_id, item.summary or "report_analysis_query")
                for item in report.analysis.evidence
                if item.query_run_id is not None
            ),
            created_at=utc_now(),
        )

    def _comparison_request(
        self,
        request: ChatRequest,
        principal: Principal | None,
    ) -> ComparisonRequest:
        return request.comparison_request or self._planner.plan_comparison(
            request.message,
            principal=principal,
        )

    def _prepare_request(
        self,
        request: ChatRequest,
        *,
        mode: ChatMode,
        principal: Principal | None,
        planning_message: str,
        conversation_context: ConversationContext,
    ) -> ChatRequest:
        if mode is ChatMode.QUERY and request.query_spec is None:
            query_spec = self._planner.plan_turn(
                planning_message,
                principal=principal,
                conversation_context=conversation_context,
            )
            return request.model_copy(update={"query_spec": query_spec})
        if mode in {ChatMode.ANALYSIS, ChatMode.REPORT}:
            comparison = request.comparison_request or self._planner.plan_comparison(
                planning_message,
                principal=principal,
                conversation_context=conversation_context,
            )
            return request.model_copy(update={"comparison_request": comparison})
        return request

    def _resolve_mode(
        self,
        request: ChatRequest,
        conversation_context: ConversationContext,
    ) -> ChatMode:
        if request.mode is not ChatMode.AUTO:
            return request.mode
        if request.query_spec is not None:
            return ChatMode.QUERY
        if request.comparison_request is not None:
            return ChatMode.ANALYSIS
        pending = conversation_context.pending_clarification
        if pending is not None and (
            request.conversation_action is ConversationAction.ANSWER
            or bool(request.answers)
            or request.question_id is not None
        ):
            return pending.mode
        resolver = getattr(self._planner, "resolve_mode", None)
        if callable(resolver):
            resolved = resolver(
                request.message,
                conversation_context=conversation_context,
            )
            if isinstance(resolved, ChatMode):
                return resolved
        return _infer_chat_mode(request.message)

    def _conversation_turn_memory(
        self,
        conversation_id: str,
        *,
        owner: str | None,
    ) -> list[ConversationTurnMemory]:
        query = chat_turns.select().where(
            chat_turns.c.conversation_id == conversation_id
        )
        if owner is not None:
            query = query.where(chat_turns.c.owner == owner)
        with Session(self._engine) as session:
            rows = (
                session.execute(
                    query.order_by(chat_turns.c.created_at.desc()).limit(
                        _CONVERSATION_HISTORY_LIMIT
                    )
                )
                .mappings()
                .all()
            )
        result: list[ConversationTurnMemory] = []
        for row in reversed(rows):
            turn = ChatTurn.model_validate(dict(row)["response"])
            result.append(
                ConversationTurnMemory(
                    turn_id=turn.turn_id,
                    user_text=turn.user_text,
                    assistant_text=_conversation_memory_text(turn),
                    status=turn.status,
                    query_spec=turn.query_spec,
                    comparison_request=turn.comparison_request,
                    clarification=turn.clarification,
                    result=_conversation_result_memory(turn.result),
                    created_at=turn.created_at,
                )
            )
        return result

    def _clarification_turn(
        self,
        request: ChatRequest,
        *,
        conversation_id: str,
        turn_id: str,
        clarification: ClarificationRequest,
    ) -> ChatTurn:
        return ChatTurn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            user_text=request.message,
            status=ChatTurnStatus.CLARIFICATION_REQUIRED,
            blocks=[
                TextBlock(
                    block_id=str(uuid4()),
                    content=clarification.message,
                )
            ],
            clarification=clarification,
            error_code=clarification.reason_code,
            error_message=clarification.message,
            created_at=utc_now(),
        )

    def _save_failure_turn(
        self,
        request: ChatRequest,
        *,
        conversation_id: str,
        turn_id: str,
        owner: str | None,
        code: str,
        message: str,
    ) -> None:
        turn = ChatTurn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            user_text=request.message,
            status=ChatTurnStatus.FAILED,
            blocks=[
                TextBlock(
                    block_id=str(uuid4()),
                    content=f"本次处理未完成：{message}",
                )
            ],
            error_code=code,
            error_message=message,
            created_at=utc_now(),
        )
        self._save_turn(turn, owner=owner)

    def _chart_labels(self, query_spec: QuerySpec) -> dict[str, str]:
        labels: dict[str, str] = {}
        for reference in query_spec.metrics:
            metric = self._semantic_catalog.get_metric(
                reference.metric_id,
                reference.version,
            )
            labels[metric.metric_id] = metric.definition.name
        model_ref = query_spec.model_ids[0]
        model = self._semantic_catalog.get_model(model_ref.model_id, model_ref.version)
        dimensions = {item.name: item for item in model.definition.dimensions}
        for dimension in model.definition.dimensions:
            labels[dimension.name] = dimension.description or dimension.name
        for selection in query_spec.dimensions:
            dimension = dimensions[selection.name]
            labels[selection.output_name] = dimension.description or dimension.name
        return labels

    def _sql_snapshots(
        self,
        references: Iterable[tuple[str, str]],
    ) -> list[CompiledSqlSnapshot]:
        snapshots: list[CompiledSqlSnapshot] = []
        seen: set[str] = set()
        for query_run_id, purpose in references:
            if query_run_id in seen:
                continue
            seen.add(query_run_id)
            run = self._query_service.get_run(query_run_id)
            compiled = run.compiled_query
            if compiled is None:
                raise BiAgentError(
                    "query_sql_unavailable",
                    f"Query {query_run_id} has no compiled SQL snapshot",
                    status_code=500,
                )
            snapshots.append(
                CompiledSqlSnapshot(
                    query_run_id=query_run_id,
                    purpose=purpose,
                    dialect=compiled.dialect,
                    sql=compiled.sql,
                    parameters=compiled.parameters,
                    metric_versions=compiled.applied_metric_versions,
                    corrections=compiled.corrections,
                    compiled_at=run.created_at,
                )
            )
        return snapshots

    def _save_turn(self, turn: ChatTurn, *, owner: str | None) -> None:
        with Session(self._engine) as session:
            session.execute(
                chat_turns.insert().values(
                    conversation_id=turn.conversation_id,
                    turn_id=turn.turn_id,
                    owner=owner,
                    user_text=turn.user_text,
                    response=turn.model_dump(mode="json"),
                    created_at=turn.created_at,
                )
            )
            session.commit()


def render_sse(event: ChatStreamEvent) -> str:
    payload = event.model_dump_json(exclude_none=True)
    return f"event: {event.event.value}\ndata: {payload}\n\n"


def _failed_event(
    *,
    turn_id: str,
    conversation_id: str,
    code: str,
    message: str,
) -> str:
    return render_sse(
        ChatStreamEvent(
            event=ChatStreamEventType.TURN_FAILED,
            event_id=str(uuid4()),
            turn_id=turn_id,
            conversation_id=conversation_id,
            error_code=code,
            error_message=message,
        )
    )


def _turn_evidence_ids(turn: ChatTurn) -> list[str]:
    evidence_ids: list[str] = []
    if turn.result is not None:
        evidence_ids.append(turn.result.query_run_id)
    for block in turn.blocks:
        if isinstance(block, AnalysisBlock):
            evidence_ids.extend(item.evidence_id for item in block.analysis.evidence)
        elif isinstance(block, ReportBlock):
            evidence_ids.append(block.report_id)
        elif isinstance(block, TableBlock):
            evidence_ids.append(block.query_run_id)
    return list(dict.fromkeys(evidence_ids))


def _conversation_preview(turn: ChatTurn) -> str:
    for block in reversed(turn.blocks):
        if isinstance(block, TextBlock):
            return " ".join(block.content.split())[:160]
    return " ".join(turn.user_text.split())[:160]


def _conversation_memory_text(turn: ChatTurn) -> str:
    parts = [
        " ".join(block.content.split())
        for block in turn.blocks
        if isinstance(block, TextBlock) and block.content.strip()
    ]
    return "\n".join(parts)[:2000]


def _conversation_result_memory(
    result: ResultSet | None,
) -> ConversationResultMemory | None:
    if result is None:
        return None
    rows = result.rows[:_CONVERSATION_RESULT_ROW_LIMIT]
    return ConversationResultMemory(
        query_run_id=result.query_run_id,
        columns=result.columns,
        rows=rows,
        total_rows=(
            result.total_rows if result.total_rows is not None else len(result.rows)
        ),
        truncated=result.truncated or len(rows) < len(result.rows),
    )


def _text_fragments(text: str, size: int = 24) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)]


def _is_clarification_error(error: BiAgentError) -> bool:
    return error.code in _CLARIFICATION_ERRORS


def _is_knowledge_question(message: str) -> bool:
    if any(
        token in message
        for token in ("口径", "定义", "含义", "是什么", "怎么算", "知识", "规则")
    ):
        return True
    has_difference_term = any(token in message for token in ("区别", "差异"))
    has_explanatory_intent = any(
        token in message
        for token in ("什么", "哪些", "如何", "怎么", "分别", "对应", "解释")
    )
    return has_difference_term and has_explanatory_intent


def _infer_chat_mode(message: str) -> ChatMode:
    normalized = message.strip().lower()
    if any(word in normalized for word in ("报告", "简报", "report")):
        return ChatMode.REPORT
    if _is_knowledge_question(normalized):
        return ChatMode.KNOWLEDGE
    if any(
        word in normalized
        for word in (
            "为什么",
            "归因",
            "原因",
            "贡献",
            "对比",
            "同比",
            "环比",
            "变化",
            "下降",
            "增长",
        )
    ):
        return ChatMode.ANALYSIS
    return ChatMode.QUERY


def _result_summary(
    query_spec: QuerySpec,
    result: ResultSet,
    chart_title: str,
    labels: dict[str, str],
) -> str:
    metric_names = [item.metric_id for item in query_spec.metrics]
    summary = f"{chart_title}，查询返回 {len(result.rows)} 行。"
    if query_spec.time_range is not None:
        time_range = query_spec.time_range
        zone = ZoneInfo(time_range.timezone)
        start = time_range.start.astimezone(zone).date()
        end = (time_range.end.astimezone(zone) - timedelta(microseconds=1)).date()
        summary += f"时间范围：{start.isoformat()} 至 {end.isoformat()}。"
    if query_spec.filters:
        filters = "、".join(
            f"{labels.get(item.field, item.field)} "
            f"{_filter_operator(item.operator.value)} {item.value}"
            for item in query_spec.filters
        )
        summary += f"筛选条件：{filters}。"
    if result.rows:
        first_row = result.rows[0]
        first_label = (
            "、".join(
                f"{labels.get(item.output_name, item.output_name)}="
                f"{_display_dimension_value(first_row.get(item.output_name), item)}"
                for item in query_spec.dimensions
            )
            if query_spec.dimensions
            else "首项"
        )
        first_value = first_row.get(metric_names[0])
        formatted_value = (
            "—"
            if first_value is None
            else f"{first_value:.2f}"
            if isinstance(first_value, float)
            else str(first_value)
        )
        metric_label = labels.get(metric_names[0], metric_names[0])
        summary += f"排序首项为{first_label}，{metric_label}为 {formatted_value}。"
    if result.truncated:
        summary += "结果已按查询上限截断。"
    if result.warnings:
        summary += " ".join(result.warnings)
    return summary


def _filter_operator(operator: str) -> str:
    return {
        "eq": "=",
        "ne": "≠",
        "gt": ">",
        "gte": ">=",
        "lt": "<",
        "lte": "<=",
        "in": "属于",
        "not_in": "不属于",
        "contains": "包含",
    }.get(operator, operator)


def _display_dimension_value(value: object, selection: DimensionSelection) -> str:
    if value is None:
        return "—"
    text = str(value)
    if selection.grain is not None and len(text) >= 10:
        return text[:10]
    return text


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _analysis_events(analysis: object) -> list[AnalysisEvent]:
    from bi_contracts import AnalysisResult

    if not isinstance(analysis, AnalysisResult):
        return []
    evidence_ids = [item.evidence_id for item in analysis.evidence]
    return [
        AnalysisEvent(
            event=AnalysisEventType.ANALYSIS_STARTED,
            run_id=analysis.analysis_run_id,
            sequence=1,
            message="开始分析指标期间变化",
        ),
        AnalysisEvent(
            event=AnalysisEventType.TASK_STARTED,
            run_id=analysis.analysis_run_id,
            sequence=2,
            task_id="period_comparison",
            title="读取当前期与基线期",
            status=TaskStatus.RUNNING,
        ),
        AnalysisEvent(
            event=AnalysisEventType.TASK_COMPLETED,
            run_id=analysis.analysis_run_id,
            sequence=3,
            task_id="period_comparison",
            title="完成维度贡献计算",
            status=TaskStatus.SUCCEEDED,
            evidence_ids=evidence_ids,
        ),
        AnalysisEvent(
            event=AnalysisEventType.EVIDENCE_CREATED,
            run_id=analysis.analysis_run_id,
            sequence=4,
            evidence_ids=evidence_ids,
        ),
        AnalysisEvent(
            event=AnalysisEventType.ANALYSIS_COMPLETED,
            run_id=analysis.analysis_run_id,
            sequence=5,
            status=TaskStatus.SUCCEEDED,
            evidence_ids=evidence_ids,
        ),
    ]
