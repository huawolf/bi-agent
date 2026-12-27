"""Structured chat blocks, turns, and SSE stream events."""

from datetime import datetime
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from bi_contracts.analysis import AnalysisResult, ComparisonRequest
from bi_contracts.knowledge import KnowledgeCitation
from bi_contracts.query import QuerySpec, ResultColumn, ResultSet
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


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    mode: ChatMode = ChatMode.AUTO
    query_spec: QuerySpec | None = None
    comparison_request: ComparisonRequest | None = None
    save_to_workspace: bool = False
    workspace_name: str | None = Field(default=None, max_length=256)


class ChatAvailability(BaseModel):
    available: bool
    message: str


class ChatTurn(BaseModel):
    turn_id: str
    conversation_id: str
    user_text: str
    query_spec: QuerySpec | None = None
    blocks: list[MessageBlock]
    result: ResultSet | None = None
    saved_view: SavedView | None = None
    created_at: datetime


class Conversation(BaseModel):
    conversation_id: str
    owner: str | None = None
    turns: list[ChatTurn] = Field(default_factory=list)
    updated_at: datetime


class ChatStreamEventType(str, Enum):
    TURN_STARTED = "turn.started"
    BLOCK_STARTED = "block.started"
    BLOCK_DELTA = "block.delta"
    BLOCK_COMPLETED = "block.completed"
    TURN_COMPLETED = "turn.completed"
    TURN_FAILED = "turn.failed"


class ChatStreamEvent(BaseModel):
    event: ChatStreamEventType
    event_id: str
    turn_id: str
    conversation_id: str
    block: MessageBlock | None = None
    delta: str | None = None
    response: ChatTurn | None = None
    error_code: str | None = None
    error_message: str | None = None
