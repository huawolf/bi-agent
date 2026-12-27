"""Chat turn orchestration and structured SSE event generation."""

from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from uuid import uuid4

from bi_analysis import AnalysisService, ReportService
from bi_contracts import (
    ActionBlock,
    AnalysisBlock,
    ArtifactRefBlock,
    BiAgentError,
    ChartBlock,
    ChatAvailability,
    ChatMode,
    ChatRequest,
    ChatStreamEvent,
    ChatStreamEventType,
    ChatTurn,
    ComparisonRequest,
    Conversation,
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
    TableBlock,
    TextBlock,
)
from bi_knowledge import KnowledgeService
from bi_query import QueryService
from bi_semantic import SemanticCatalog
from bi_visual import ChartBuilder, SavedViewService
from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from bi_agent.planner import QuestionPlanner

metadata = MetaData()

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
        return self._execute_with_ids(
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
            turn = self._execute_with_ids(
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
        return Conversation(
            conversation_id=conversation_id,
            owner=str(rows[0]["owner"]) if rows[0]["owner"] is not None else None,
            turns=turns,
            updated_at=turns[-1].created_at,
        )

    def _execute_with_ids(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None,
        conversation_id: str,
        turn_id: str,
    ) -> ChatTurn:
        mode = self._resolve_mode(request)
        if mode is ChatMode.KNOWLEDGE:
            turn = self._knowledge_turn(
                request,
                owner=owner,
                conversation_id=conversation_id,
                turn_id=turn_id,
            )
        elif mode is ChatMode.ANALYSIS:
            turn = self._analysis_turn(
                request,
                owner=owner,
                principal=principal,
                conversation_id=conversation_id,
                turn_id=turn_id,
            )
        elif mode is ChatMode.REPORT:
            turn = self._report_turn(
                request,
                owner=owner,
                principal=principal,
                conversation_id=conversation_id,
                turn_id=turn_id,
            )
        else:
            turn = self._query_turn(
                request,
                owner=owner,
                principal=principal,
                conversation_id=conversation_id,
                turn_id=turn_id,
            )
        self._save_turn(turn, owner=owner)
        return turn

    def _query_turn(
        self,
        request: ChatRequest,
        *,
        owner: str | None,
        principal: Principal | None,
        conversation_id: str,
        turn_id: str,
    ) -> ChatTurn:
        query_spec = request.query_spec
        if query_spec is None:
            previous = self._previous_query_spec(conversation_id, owner)
            if previous is not None and _looks_like_follow_up(request.message):
                query_spec = self._planner.revise(request.message, previous)
            else:
                query_spec = self._planner.plan(request.message)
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
            versions = {
                item.metric_id: item.version for item in result.metric_versions
            }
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
        comparison = self._comparison_request(request)
        analysis = self._analysis_service.compare(
            comparison,
            principal=principal,
        )
        return ChatTurn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            user_text=request.message,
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
        comparison = self._comparison_request(request)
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
            created_at=utc_now(),
        )

    def _comparison_request(self, request: ChatRequest) -> ComparisonRequest:
        return request.comparison_request or self._planner.plan_comparison(
            request.message
        )

    def _resolve_mode(self, request: ChatRequest) -> ChatMode:
        if request.mode is not ChatMode.AUTO:
            return request.mode
        normalized = request.message.strip().lower()
        if any(word in normalized for word in ("报告", "简报", "report")):
            return ChatMode.REPORT
        if any(
            word in normalized
            for word in ("口径", "定义", "含义", "是什么", "怎么算", "知识", "规则")
        ):
            return ChatMode.KNOWLEDGE
        if any(
            word in normalized
            for word in ("为什么", "归因", "原因", "贡献", "对比", "下降", "增长")
        ):
            return ChatMode.ANALYSIS
        return ChatMode.QUERY

    def _previous_query_spec(
        self,
        conversation_id: str,
        owner: str | None,
    ) -> QuerySpec | None:
        try:
            conversation = self.get_conversation(conversation_id, owner=owner)
        except NotFoundError:
            return None
        for turn in reversed(conversation.turns):
            if turn.query_spec is not None:
                return turn.query_spec
        return None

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
        for selection in query_spec.dimensions:
            dimension = dimensions[selection.name]
            labels[selection.output_name] = dimension.description or dimension.name
        return labels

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


def _text_fragments(text: str, size: int = 24) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)]


def _looks_like_follow_up(message: str) -> bool:
    normalized = message.strip().lower()
    return any(
        token in normalized
        for token in (
            "只看",
            "再按",
            "换成",
            "改成",
            "按渠道拆",
            "按区域",
            "只看上周",
            "只看线上",
            "只看门店",
        )
    )


def _result_summary(
    query_spec: QuerySpec,
    result: ResultSet,
    chart_title: str,
    labels: dict[str, str],
) -> str:
    metric_names = [item.metric_id for item in query_spec.metrics]
    summary = f"{chart_title}，查询返回 {len(result.rows)} 行。"
    if result.rows:
        first_row = result.rows[0]
        dimension_fields = [item.output_name for item in query_spec.dimensions]
        first_label = (
            str(first_row[dimension_fields[0]]) if dimension_fields else "首项"
        )
        first_value = first_row.get(metric_names[0])
        formatted_value = (
            f"{first_value:.2f}" if isinstance(first_value, float) else str(first_value)
        )
        metric_label = labels.get(metric_names[0], metric_names[0])
        summary += f"排序首项为{first_label}，{metric_label}为 {formatted_value}。"
    if result.truncated:
        summary += "结果已按查询上限截断。"
    return summary


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
