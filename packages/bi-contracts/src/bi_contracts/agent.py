"""Contracts for evidence-led analysis runs and bounded sub-Agent execution."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bi_contracts.governance import Principal
from bi_contracts.knowledge import KnowledgeCitation
from bi_contracts.query import QueryMode


class VersionedRef(BaseModel):
    """Stable reference to a published semantic asset."""

    model_config = ConfigDict(extra="forbid")

    resource_type: str
    resource_id: str
    version: int | None = Field(default=None, ge=1)


class KnowledgeRef(BaseModel):
    """Pointer to a published knowledge document or chunk."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    chunk_id: str | None = None
    version: str | None = None
    citation: KnowledgeCitation | None = None


class TimeScope(BaseModel):
    """Resolved half-open time interval and its provenance."""

    model_config = ConfigDict(extra="forbid")

    start: datetime
    end: datetime
    timezone: str = "Asia/Shanghai"
    source_phrase: str | None = None
    rule_version: str = "time-rules:v1"


class ComparisonScope(BaseModel):
    """Resolved current and baseline intervals."""

    model_config = ConfigDict(extra="forbid")

    current: TimeScope
    baseline: TimeScope
    alignment_dimensions: list[str] = Field(default_factory=list)
    comparison_type: str = "period_over_period"


class ValueConstraint(BaseModel):
    """Validated dimension member constraint with optional hierarchy path."""

    model_config = ConfigDict(extra="forbid")

    model_id: str
    dimension_id: str
    value: str
    normalized_value: str | None = None
    hierarchy_path: list[str] = Field(default_factory=list)
    version: int | None = Field(default=None, ge=1)


class UnresolvedSlot(BaseModel):
    """Condition required before a query or plan may execute."""

    model_config = ConfigDict(extra="forbid")

    slot: str
    question: str
    candidates: list[str] = Field(default_factory=list)


class SemanticBinding(BaseModel):
    """Authoritative, version-pinned semantic objects resolved from candidates."""

    model_config = ConfigDict(extra="forbid")

    intent: str
    query_mode: QueryMode = QueryMode.METRIC_AGGREGATE
    model_refs: list[VersionedRef] = Field(default_factory=list)
    metric_refs: list[VersionedRef] = Field(default_factory=list)
    dimension_refs: list[VersionedRef] = Field(default_factory=list)
    value_constraints: list[ValueConstraint] = Field(default_factory=list)
    time_scope: TimeScope | None = None
    comparison_scope: ComparisonScope | None = None
    unresolved_slots: list[UnresolvedSlot] = Field(default_factory=list)
    evidence_refs: list[KnowledgeRef] = Field(default_factory=list)


class EvidenceType(str, Enum):
    QUERY_RESULT = "query_result"
    CALCULATION = "calculation"
    QUALITY_CHECK = "quality_check"
    KNOWLEDGE_CITATION = "knowledge_citation"


class FindingType(str, Enum):
    OBSERVATION = "observation"
    CALCULATION = "calculation"
    CORRELATION = "correlation"
    VERIFIED_CAUSE = "verified_cause"
    HYPOTHESIS = "hypothesis"


class Evidence(BaseModel):
    """An immutable supporting item referenced by findings and reports."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    evidence_type: EvidenceType
    query_run_id: str | None = None
    calculation_id: str | None = None
    knowledge_ref: KnowledgeRef | None = None
    metric_versions: list[VersionedRef] = Field(default_factory=list)
    summary: str = ""
    limitations: list[str] = Field(default_factory=list)
    created_by_task_id: str | None = None
    created_at: datetime | None = None

    @model_validator(mode="after")
    def validate_source(self) -> Evidence:
        if not any(
            (
                self.query_run_id,
                self.calculation_id,
                self.knowledge_ref,
            )
        ):
            raise ValueError("evidence requires a query, calculation, or knowledge ref")
        return self


class HypothesisStatus(str, Enum):
    UNVERIFIED = "unverified"
    PARTIALLY_SUPPORTED = "partially_supported"
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    INCONCLUSIVE = "inconclusive"


class Hypothesis(BaseModel):
    """Structured explanation whose observations map to approved checks."""

    model_config = ConfigDict(extra="forbid")

    hypothesis_id: str
    claim: str
    mechanism: str = ""
    expected_observations: list[str] = Field(default_factory=list)
    status: HypothesisStatus = HypothesisStatus.UNVERIFIED
    evidence_ids: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ExecutionBudget(BaseModel):
    """Deterministic limits for one analysis run or sub-task."""

    model_config = ConfigDict(extra="forbid")

    max_parallel: int = Field(default=3, ge=1, le=3)
    max_subtasks: int = Field(default=6, ge=0, le=20)
    max_depth: int = Field(default=1, ge=0, le=3)
    max_steps: int = Field(default=4, ge=1, le=20)
    timeout_seconds: float = Field(default=30.0, gt=0)
    model_call_limit: int | None = Field(default=None, ge=1)


class TaskStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class TaskNode(BaseModel):
    """An auditable node in an analysis task DAG."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    kind: str
    title: str = ""
    depends_on: list[str] = Field(default_factory=list)
    input_refs: list[str] = Field(default_factory=list)
    output_schema: str | None = None
    allowed_tools: list[str] = Field(default_factory=list)
    budget: ExecutionBudget | None = None
    attempt: int = Field(default=0, ge=0)
    status: TaskStatus = TaskStatus.PENDING


class AnalysisPlan(BaseModel):
    """A bounded, dependency-aware plan generated by the primary Agent."""

    model_config = ConfigDict(extra="forbid")

    plan_id: str
    intent: str
    question: str
    nodes: list[TaskNode] = Field(default_factory=list)
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)
    clarification: str | None = None

    @model_validator(mode="after")
    def validate_dag(self) -> AnalysisPlan:
        ids = [node.task_id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("task ids must be unique")
        known = set(ids)
        for node in self.nodes:
            unknown = set(node.depends_on) - known
            if unknown:
                raise ValueError(
                    f"task {node.task_id} depends on unknown tasks: "
                    + ", ".join(sorted(unknown))
                )
            if node.task_id in node.depends_on:
                raise ValueError(f"task {node.task_id} cannot depend on itself")
        if _has_cycle(self.nodes):
            raise ValueError("analysis plan contains a dependency cycle")
        return self


class AgentDefinition(BaseModel):
    """Versioned capability boundary for a primary or child Agent."""

    model_config = ConfigDict(extra="forbid")

    agent_type: str
    version: str
    system_instruction_ref: str
    allowed_tools: list[str] = Field(default_factory=list)
    allowed_resource_scope: list[str] = Field(default_factory=list)
    max_steps: int = Field(default=4, ge=1)
    timeout_seconds: float = Field(default=30.0, gt=0)
    output_schema_ref: str
    model_policy_ref: str
    read_only: bool = True


class SubAgentContext(BaseModel):
    """Isolated input for a read-only child Agent."""

    model_config = ConfigDict(extra="forbid")

    parent_run_id: str
    task_id: str
    principal: Principal
    task_brief: str
    resource_refs: list[VersionedRef] = Field(default_factory=list)
    input_evidence_refs: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)
    trace_id: str


class SubAgentResult(BaseModel):
    """Structured child output; it never includes mutable conversation state."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    status: TaskStatus
    summary: str = ""
    conclusion: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    error_code: str | None = None
    cost: dict[str, float] = Field(default_factory=dict)


class AnalysisRunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AnalysisRun(BaseModel):
    """Persistent state of one evidence-led analysis execution."""

    model_config = ConfigDict(extra="forbid")

    analysis_run_id: str
    question: str
    intent: str
    status: AnalysisRunStatus = AnalysisRunStatus.PENDING
    plan: AnalysisPlan | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    task_results: dict[str, SubAgentResult] = Field(default_factory=dict)
    error_code: str | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None


class AnalysisEventType(str, Enum):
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


class AnalysisEvent(BaseModel):
    """Public, secret-free analysis progress event."""

    model_config = ConfigDict(extra="forbid")

    event: AnalysisEventType
    run_id: str
    sequence: int = Field(ge=1)
    task_id: str | None = None
    title: str | None = None
    status: TaskStatus | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    message: str | None = None
    error_code: str | None = None


def _has_cycle(nodes: list[TaskNode]) -> bool:
    dependencies = {node.task_id: set(node.depends_on) for node in nodes}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(task_id: str) -> bool:
        if task_id in visiting:
            return True
        if task_id in visited:
            return False
        visiting.add(task_id)
        for dependency in dependencies[task_id]:
            if visit(dependency):
                return True
        visiting.remove(task_id)
        visited.add(task_id)
        return False

    return any(visit(task_id) for task_id in dependencies)
