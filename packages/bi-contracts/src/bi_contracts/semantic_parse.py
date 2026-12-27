"""Contracts for deterministic semantic parsing, correction, and binding."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from bi_contracts.query import MetricFilterExpr, QueryMode
from bi_contracts.retrieval import RetrieverEntityType
from bi_contracts.semantic import FilterExpr


class SelectedSemanticElement(BaseModel):
    """A resolved entity reference with the business role it fills."""

    model_config = ConfigDict(extra="forbid")

    entity_type: RetrieverEntityType
    entity_id: str
    version: int | None = Field(default=None, ge=1)
    role: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ResolvedFilter(BaseModel):
    """A filter with its explicit pre- or post-aggregation position."""

    model_config = ConfigDict(extra="forbid")

    filter: FilterExpr
    position: str = "pre_aggregation"


class ResolvedMetricFilter(BaseModel):
    """An aggregate metric threshold evaluated after grouping."""

    model_config = ConfigDict(extra="forbid")

    filter: MetricFilterExpr
    position: str = "post_aggregation"


class ResolvedTimeScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: datetime
    end: datetime
    timezone: str = "Asia/Shanghai"
    source_phrase: str | None = None
    rule_version: str = "time-rules:v1"


class ResolvedComparisonScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current: ResolvedTimeScope
    baseline: ResolvedTimeScope
    alignment_dimensions: list[str] = Field(default_factory=list)
    comparison_type: str = "period_over_period"


class MissingSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot: str
    message: str
    required: bool = True


class Ambiguity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot: str
    candidate_ids: list[str] = Field(min_length=1)
    message: str


class CorrectionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    rule_version: str = "1"
    before: object | None = None
    after: object | None = None
    reason: str


class SemanticParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str = "default"
    question: str = Field(min_length=1, max_length=4000)
    context: dict[str, Any] = Field(default_factory=dict)


class SemanticParseCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parse_id: str
    question: str
    query_mode: QueryMode = QueryMode.METRIC_AGGREGATE
    dataset_id: str | None = None
    selected_elements: list[SelectedSemanticElement] = Field(default_factory=list)
    filters: list[ResolvedFilter] = Field(default_factory=list)
    metric_filters: list[ResolvedMetricFilter] = Field(default_factory=list)
    time_scope: ResolvedTimeScope | None = None
    comparison_scope: ResolvedComparisonScope | None = None
    query_options: dict[str, object] = Field(default_factory=dict)
    missing_slots: list[MissingSlot] = Field(default_factory=list)
    ambiguity: list[Ambiguity] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    correction_trace: list[CorrectionRecord] = Field(default_factory=list)


class SemanticParseSelection(BaseModel):
    """Input to the authoritative binder after parse/candidate judgment."""

    model_config = ConfigDict(extra="forbid")

    question: str
    intent: str
    query_mode: QueryMode = QueryMode.METRIC_AGGREGATE
    selected_elements: list[SelectedSemanticElement] = Field(default_factory=list)
    filters: list[ResolvedFilter] = Field(default_factory=list)
    metric_filters: list[ResolvedMetricFilter] = Field(default_factory=list)
    time_scope: ResolvedTimeScope | None = None
    comparison_scope: ResolvedComparisonScope | None = None
    query_options: dict[str, object] = Field(default_factory=dict)
    correction_trace: list[CorrectionRecord] = Field(default_factory=list)


class SemanticParseResult(SemanticParseCandidate):
    """Compatibility name used by semantic parser public APIs."""

    candidates: list[SemanticParseCandidate] = Field(default_factory=list)
