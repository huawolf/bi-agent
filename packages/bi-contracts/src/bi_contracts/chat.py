"""Structured chat blocks, turns, and SSE stream events."""

from datetime import datetime
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bi_contracts.agent import AnalysisEvent
from bi_contracts.analysis import (
    AnalysisResult,
    ComparisonRequest,
    CompiledSqlSnapshot,
)
from bi_contracts.knowledge import KnowledgeCitation
from bi_contracts.query import QuerySpec, ResultColumn, ResultSet
from bi_contracts.retrieval import SchemaCandidateRef
from bi_contracts.visual import ChartSpec, SavedView


class MessageBlockBase(BaseModel):
    block_id: str
    schema_version: Literal["1.0"] = "1.0"


class TextBlock(MessageBlockBase):
    block_type: Literal["text"] = "text"
    content: str


class TableBlock(MessageBlockBase):
    block_type: Literal["table"] = "table"
    query_run_id: str
    columns: list[ResultColumn]
    rows: list[dict[str, object]]
    total_rows: int | None = None
    truncated: bool = False


class ChartBlock(MessageBlockBase):
    block_type: Literal["chart"] = "chart"
    query_run_id: str
    chart: ChartSpec


class ActionBlock(MessageBlockBase):
    block_type: Literal["action"] = "action"
    action: Literal["save_to_workspace"]
    label: str
    suggested_name: str | None = None


class ArtifactRefBlock(MessageBlockBase):
    block_type: Literal["artifact_ref"] = "artifact_ref"
    artifact_type: Literal["saved_view"]
    artifact_id: str
    label: str


class SourcesBlock(MessageBlockBase):
    block_type: Literal["sources"] = "sources"
    citations: list[KnowledgeCitation]


class AnalysisBlock(MessageBlockBase):
    block_type: Literal["analysis"] = "analysis"
    analysis: AnalysisResult


class ReportBlock(MessageBlockBase):
    block_type: Literal["report"] = "report"
    report_id: str
    title: str
    summary: str


MessageBlock = Annotated[
    TextBlock
    | TableBlock
    | ChartBlock
    | ActionBlock
    | ArtifactRefBlock
    | SourcesBlock
    | AnalysisBlock
    | ReportBlock,
    Field(discriminator="block_type"),
]


class ChatMode(str, Enum):
    AUTO = "auto"
    QUERY = "query"
    KNOWLEDGE = "knowledge"
    ANALYSIS = "analysis"
    REPORT = "report"


class ConversationAction(str, Enum):
    AUTO = "auto"
    ANSWER = "answer"
    NEW_QUESTION = "new_question"
    RESET = "reset"


class ChatTurnStatus(str, Enum):
    COMPLETED = "completed"
    CLARIFICATION_REQUIRED = "clarification_required"
    FAILED = "failed"


class ClarificationOption(BaseModel):
    """A controlled answer that can be returned by value or natural language."""

    model_config = ConfigDict(extra="forbid")

    option_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    description: str = ""
    entity_type: str | None = None
    entity_id: str | None = None
    version: int | None = Field(default=None, ge=1)


class ClarificationRequest(BaseModel):
    """Structured state retained until the user resolves a missing slot."""

    model_config = ConfigDict(extra="forbid")

    clarification_id: str
    question_id: str | None = None
    reason_code: str
    slot: str
    mention: str | None = None
    message: str
    original_message: str
    mode: ChatMode
    options: list[ClarificationOption] = Field(default_factory=list)
    state_revision: int = Field(default=0, ge=0)


class ConversationSlotValue(BaseModel):
    """A resolved conversation slot with provenance and an optional entity binding."""

    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1)
    source: Literal["question", "answer", "selected_option", "derived"]
    mention: str | None = None
    entity: SchemaCandidateRef | None = None


class ConversationResultMemory(BaseModel):
    """Bounded result evidence supplied to the LLM while interpreting follow-ups."""

    model_config = ConfigDict(extra="forbid")

    query_run_id: str
    columns: list[ResultColumn]
    rows: list[dict[str, object]] = Field(default_factory=list, max_length=20)
    total_rows: int | None = None
    truncated: bool = False


class ConversationTurnMemory(BaseModel):
    """Structured history supplied to the LLM intent judge."""

    model_config = ConfigDict(extra="forbid")

    turn_id: str
    user_text: str
    assistant_text: str = ""
    status: ChatTurnStatus
    query_spec: QuerySpec | None = None
    comparison_request: ComparisonRequest | None = None
    clarification: ClarificationRequest | None = None
    result: ConversationResultMemory | None = None
    created_at: datetime


class ConversationContext(BaseModel):
    """Authoritative slot state used to resume a conversation without text replay."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    state_revision: int = Field(default=0, ge=0)
    active_question: str | None = None
    mode: ChatMode | None = None
    resolved_slots: dict[str, ConversationSlotValue] = Field(default_factory=dict)
    answered_slots: list[str] = Field(default_factory=list)
    pending_clarification: ClarificationRequest | None = None
    active_query_spec: QuerySpec | None = None
    active_comparison_request: ComparisonRequest | None = None
    last_successful_turn_id: str | None = None
    recent_turns: list[ConversationTurnMemory] = Field(default_factory=list)

    @field_validator("resolved_slots", mode="before")
    @classmethod
    def normalize_legacy_slots(
        cls,
        value: object,
    ) -> object:
        if not isinstance(value, dict):
            return value
        normalized: dict[str, object] = {}
        for slot, item in value.items():
            if isinstance(item, str):
                normalized[slot] = {
                    "value": item,
                    "source": "question" if slot == "question" else "answer",
                }
            else:
                normalized[slot] = item
        return normalized


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    conversation_action: ConversationAction = ConversationAction.AUTO
    question_id: str | None = None
    answers: dict[str, str] = Field(default_factory=dict)
    state_revision: int | None = Field(default=None, ge=0)
    mode: ChatMode = ChatMode.AUTO
    query_spec: QuerySpec | None = None
    comparison_request: ComparisonRequest | None = None
    save_to_workspace: bool = False
    workspace_name: str | None = Field(default=None, max_length=256)


class ChatAnalysisSaveRequest(BaseModel):
    """Options used when saving one completed chat answer as a digital Agent."""

    model_config = ConfigDict(extra="forbid")

    publish_to_dashboard: bool = True


class ChatAvailability(BaseModel):
    available: bool
    message: str


class ChatTurn(BaseModel):
    turn_id: str
    conversation_id: str
    user_text: str
    status: ChatTurnStatus = ChatTurnStatus.COMPLETED
    query_spec: QuerySpec | None = None
    comparison_request: ComparisonRequest | None = None
    blocks: list[MessageBlock]
    result: ResultSet | None = None
    saved_view: SavedView | None = None
    sql_snapshots: list[CompiledSqlSnapshot] = Field(default_factory=list)
    analysis_events: list[AnalysisEvent] = Field(default_factory=list)
    clarification: ClarificationRequest | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime


class Conversation(BaseModel):
    conversation_id: str
    owner: str | None = None
    turns: list[ChatTurn] = Field(default_factory=list)
    context: ConversationContext | None = None
    updated_at: datetime


class ConversationSummary(BaseModel):
    conversation_id: str
    title: str
    preview: str = ""
    turn_count: int = Field(ge=0)
    updated_at: datetime


class ChatStreamEventType(str, Enum):
    TURN_STARTED = "turn.started"
    BLOCK_STARTED = "block.started"
    BLOCK_DELTA = "block.delta"
    BLOCK_COMPLETED = "block.completed"
    TURN_COMPLETED = "turn.completed"
    TURN_FAILED = "turn.failed"
    ANALYSIS_STARTED = "analysis.started"
    PLAN_CREATED = "plan.created"
    TASK_STARTED = "task.started"
    TASK_PROGRESS = "task.progress"
    TASK_COMPLETED = "task.completed"
    TASK_FAILED = "task.failed"
    EVIDENCE_CREATED = "evidence.created"
    CLARIFICATION_REQUESTED = "clarification.requested"
    REPORT_COMPLETED = "report.completed"
    ANALYSIS_COMPLETED = "analysis.completed"
    ANALYSIS_FAILED = "analysis.failed"


class ChatStreamEvent(BaseModel):
    event: ChatStreamEventType
    event_id: str
    turn_id: str
    conversation_id: str
    block: MessageBlock | None = None
    analysis_event: AnalysisEvent | None = None
    clarification: ClarificationRequest | None = None
    delta: str | None = None
    response: ChatTurn | None = None
    error_code: str | None = None
    error_message: str | None = None
