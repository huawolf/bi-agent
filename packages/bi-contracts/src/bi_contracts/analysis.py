"""Comparison, contribution analysis, and report contracts."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from bi_contracts.agent import Evidence
from bi_contracts.query import (
    CorrectionRecord,
    DimensionSelection,
    MetricVersionCitation,
    TimeRange,
)
from bi_contracts.semantic import FilterExpr, Identifier


class ComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: Identifier
    metric_id: Identifier
    metric_version: int | None = Field(default=None, ge=1)
    dimension: DimensionSelection
    current_time_range: TimeRange
    baseline_time_range: TimeRange
    filters: list[FilterExpr] = Field(default_factory=list)
    top_n: int = Field(default=5, ge=1, le=100)


class CompiledSqlSnapshot(BaseModel):
    """Auditable SQL produced by one saved Agent execution."""

    model_config = ConfigDict(extra="forbid")

    query_run_id: str
    purpose: str = "analysis"
    dialect: str
    sql: str
    parameters: dict[str, object] = Field(default_factory=dict)
    metric_versions: list[MetricVersionCitation] = Field(default_factory=list)
    corrections: list[CorrectionRecord] = Field(default_factory=list)
    compiled_at: datetime


class ContributionItem(BaseModel):
    dimension_value: str
    current_value: float
    baseline_value: float
    delta: float
    growth_rate: float | None = None
    contribution_share: float | None = None
    current_query_run_id: str
    baseline_query_run_id: str


class FindingKind(str, Enum):
    OBSERVATION = "observation"
    CALCULATION = "calculation"
    HYPOTHESIS = "hypothesis"
    CONCLUSION = "conclusion"


class AnalysisFinding(BaseModel):
    finding_type: FindingKind
    title: str
    statement: str
    evidence_refs: list[str] = Field(default_factory=list)
    data: dict[str, object] = Field(default_factory=dict)


class AnalysisResult(BaseModel):
    analysis_run_id: str
    title: str
    metric_id: str
    dimension: str
    current_value: float
    baseline_value: float
    delta: float
    growth_rate: float | None = None
    contributions: list[ContributionItem] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    findings: list[AnalysisFinding] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime


class ReportGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=256)
    description: str = ""
    analysis: ComparisonRequest


class ReportSection(BaseModel):
    heading: str
    content: str
    evidence_refs: list[str] = Field(default_factory=list)


class ReportDocument(BaseModel):
    report_id: str
    title: str
    description: str
    owner: str | None = None
    analysis: AnalysisResult
    sections: list[ReportSection] = Field(default_factory=list)
    created_at: datetime
