"""Contracts for versioned multi-channel retrieval and candidate judgment."""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bi_contracts.query import OrderDirection, QueryMode, TimeGrain


class RetrieverEntityType(str, Enum):
    """Entity kinds produced by semantic, value, and knowledge retrievers."""

    SEMANTIC_MODEL = "semantic_model"
    METRIC = "metric"
    DIMENSION = "dimension"
    DIMENSION_VALUE = "dimension_value"
    RELATION = "relation"
    KNOWLEDGE_CHUNK = "knowledge_chunk"
    ANALYSIS_CASE = "analysis_case"


EntityType = RetrieverEntityType


class RetrievalContext(BaseModel):
    """Conversation context allowed to influence candidate recall."""

    model_config = ConfigDict(extra="allow")

    conversation_id: str | None = None
    user_id: str | None = None
    previous_entity_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class RetrievalFilters(BaseModel):
    """Index partition constraints applied before candidates reach a model."""

    model_config = ConfigDict(extra="forbid")

    model_ids: list[str] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=list)
    business_lines: list[str] = Field(default_factory=list)
    access_scopes: list[str] = Field(default_factory=list)


class RetrievalDocument(BaseModel):
    """Rebuildable index projection of an authoritative BI object."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = "default"
    entity_type: RetrieverEntityType
    entity_id: str = Field(min_length=1)
    version: int | None = Field(default=None, ge=1)
    display_name: str = Field(min_length=1)
    canonical_name: str = ""
    english_name: str | None = None
    aliases: list[str] = Field(default_factory=list)
    description: str = ""
    domain: str | None = None
    business_line: str | None = None
    semantic_model: str | None = None
    dimension_path: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    access_scope: str = "default"
    metadata: dict[str, Any] = Field(default_factory=dict)
    index_version: str = "unversioned"

    @model_validator(mode="after")
    def validate_identity(self) -> RetrievalDocument:
        if not self.canonical_name:
            self.canonical_name = self.display_name
        return self

    def searchable_fields(self) -> dict[str, str]:
        """Return deduplicated weighted fields consumed by lexical retrieval."""

        return {
            "identity": _join_unique_text(
                (
                    self.display_name,
                    self.canonical_name,
                    self.english_name,
                    *self.aliases,
                )
            ),
            "aliases": _join_unique_text(self.aliases),
            "dimension_path": _join_unique_text(self.dimension_path),
            "description": _join_unique_text(
                (self.description, self.metadata.get("formula"))
            ),
            "tags": _join_unique_text((self.domain, self.business_line, *self.tags)),
        }

    def embedding_text(self) -> str:
        """Return one deduplicated text input for semantic vector retrieval."""

        return _join_unique_text(
            (
                self.display_name,
                self.canonical_name,
                self.english_name,
                *self.aliases,
                *self.dimension_path,
                self.description,
                self.metadata.get("formula"),
                self.domain,
                self.business_line,
                *self.tags,
            )
        )


def _join_unique_text(values: Iterable[object]) -> str:
    unique: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            continue
        value = " ".join(raw.split())
        if not value:
            continue
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    return " ".join(unique)


class RetrievalRequest(BaseModel):
    """A tenant-scoped multi-channel retrieval request."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = "default"
    question: str = Field(min_length=1, max_length=4000)
    entity_types: list[RetrieverEntityType] = Field(
        default_factory=lambda: list(RetrieverEntityType)
    )
    context: RetrievalContext = Field(default_factory=RetrievalContext)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    top_k_by_type: dict[str, int] = Field(default_factory=dict)
    profile: str = "analysis_default"
    trace_id: str | None = None

    def limit_for(self, entity_type: RetrieverEntityType | str) -> int:
        key = (
            entity_type.value
            if isinstance(entity_type, RetrieverEntityType)
            else entity_type
        )
        defaults = {
            RetrieverEntityType.METRIC.value: 40,
            RetrieverEntityType.DIMENSION.value: 30,
            RetrieverEntityType.DIMENSION_VALUE.value: 40,
            RetrieverEntityType.SEMANTIC_MODEL.value: 12,
            RetrieverEntityType.RELATION.value: 20,
            RetrieverEntityType.KNOWLEDGE_CHUNK.value: 20,
            RetrieverEntityType.ANALYSIS_CASE.value: 10,
        }
        return int(self.top_k_by_type.get(key, defaults.get(key, 20)))


class RetrievalCandidate(BaseModel):
    """A single channel result before fusion; scores are channel-local."""

    model_config = ConfigDict(extra="forbid")

    entity_type: RetrieverEntityType
    entity_id: str = Field(min_length=1)
    version: int | None = Field(default=None, ge=1)
    display_name: str = Field(min_length=1)
    matched_text: str = ""
    channel: str = Field(min_length=1)
    channel_rank: int = Field(ge=1)
    raw_score: float
    index_version: str = "unversioned"
    metadata: dict[str, Any] = Field(default_factory=dict)
    diagnostics: dict[str, Any] = Field(default_factory=dict)

    @property
    def identity_key(self) -> tuple[str, str, int | None]:
        return (self.entity_type.value, self.entity_id, self.version)


class ChannelResult(BaseModel):
    """Bounded output of one independently versioned retriever."""

    model_config = ConfigDict(extra="forbid")

    retriever: str
    retriever_version: str
    candidates: list[RetrievalCandidate] = Field(default_factory=list)
    elapsed_ms: int = Field(default=0, ge=0)
    truncated: bool = False
    error_code: str | None = None
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class RetrievalResult(BaseModel):
    """Fused, type-budgeted candidates with channel provenance."""

    model_config = ConfigDict(extra="forbid")

    candidates: list[RetrievalCandidate] = Field(default_factory=list)
    channel_results: list[ChannelResult] = Field(default_factory=list)
    degraded_channels: list[str] = Field(default_factory=list)
    used_index_versions: list[str] = Field(default_factory=list)
    duration_ms: int = Field(default=0, ge=0)
    trace_id: str | None = None
    config_revision: str = "analysis_default:v1"


class EmbeddingSpec(BaseModel):
    """Complete identity for an embedding model and its vector contract."""

    model_config = ConfigDict(extra="forbid")

    provider: str = "openai-compatible"
    model: str = Field(min_length=1)
    revision: str = "unversioned"
    dimension: int = Field(ge=1)
    distance_metric: str = "cosine"
    normalize: bool = True
    endpoint_ref: str | None = None
    adapter_version: str = "1"

    @property
    def fingerprint(self) -> str:
        return ":".join(
            (
                self.provider,
                self.model,
                self.revision,
                str(self.dimension),
                self.distance_metric,
                self.adapter_version,
            )
        )


class IndexBuildStatus(str, Enum):
    BUILDING = "building"
    READY = "ready"
    ACTIVE = "active"
    FAILED = "failed"
    RETIRED = "retired"


class RetrievalIndexBuild(BaseModel):
    """Control-plane record for an immutable index generation."""

    model_config = ConfigDict(extra="forbid")

    build_id: str
    tenant_id: str = "default"
    corpus_type: str
    corpus_digest: str
    analyzer_version: str
    embedding_spec: EmbeddingSpec | None = None
    status: IndexBuildStatus = IndexBuildStatus.BUILDING
    document_count: int = Field(default=0, ge=0)


class RetrievalIndexAlias(BaseModel):
    """Atomically switchable active index pointer."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = "default"
    corpus_type: str
    build_id: str


class CandidateReasonCode(str, Enum):
    NAME_MATCH = "name_match"
    DEFINITION_MATCH = "definition_match"
    DIMENSION_ROLE_MATCH = "dimension_role_match"
    TIME_CONDITION_MATCH = "time_condition_match"
    CONTEXT_REFERENCE = "context_reference"
    AMBIGUOUS = "ambiguous"
    MISSING_SLOT = "missing_slot"
    NO_SUITABLE_CANDIDATE = "no_suitable_candidate"


class CandidateSelection(BaseModel):
    """A model's reference to a candidate ID from its controlled shortlist."""

    model_config = ConfigDict(extra="forbid")

    entity_id: str
    role: str = Field(min_length=1, max_length=128)
    confidence: float = Field(ge=0.0, le=1.0)
    reason_code: CandidateReasonCode
    version: int | None = Field(default=None, ge=1)
    entity_type: RetrieverEntityType | None = None


class ConversationOperation(str, Enum):
    """Whether the current question starts or refines a query turn."""

    NEW_QUERY = "new_query"
    REFINE_QUERY = "refine_query"


class CandidateJudgment(BaseModel):
    """Validated candidate interpretation returned by an LLM judge."""

    model_config = ConfigDict(extra="forbid")

    selections: list[CandidateSelection] = Field(default_factory=list)
    ambiguous_groups: list[list[str]] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)
    unresolved_terms: list[str] = Field(default_factory=list)
    conversation_operation: ConversationOperation | None = None
    query_mode: QueryMode | None = None
    time_grain: TimeGrain | None = None
    ranking_direction: OrderDirection | None = None
    ranking_limit: int | None = Field(default=None, ge=1, le=1000)
    clear_dimensions: bool | None = None
    clear_filters: bool | None = None
    clarification: str | None = None
    judgment: str = ""

    @model_validator(mode="after")
    def validate_ambiguity_groups(self) -> CandidateJudgment:
        if any(not group for group in self.ambiguous_groups):
            raise ValueError("ambiguous groups must contain candidate ids")
        return self


class SchemaCandidateRef(BaseModel):
    """A version-pinned reference used by deterministic schema mapping."""

    model_config = ConfigDict(extra="forbid")

    entity_type: RetrieverEntityType
    entity_id: str = Field(min_length=1)
    version: int | None = Field(default=None, ge=1)


class SchemaEntityMatch(BaseModel):
    """An exact or Unicode/case-normalized business term match in the question."""

    model_config = ConfigDict(extra="forbid")

    mention: str = Field(min_length=1)
    normalized_mention: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    strictness: str = Field(pattern=r"^(strict|normalized)$")
    slot: str | None = None
    candidates: list[SchemaCandidateRef] = Field(min_length=1)


class SchemaAmbiguityGroup(BaseModel):
    """Multiple authoritative candidates for the same deterministic mention."""

    model_config = ConfigDict(extra="forbid")

    mention: str = Field(min_length=1)
    normalized_mention: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    slot: str | None = None
    entity_type: RetrieverEntityType | None = None
    candidates: list[SchemaCandidateRef] = Field(min_length=2)


class SchemaMappingResult(BaseModel):
    """Deterministic business-term matches that constrain the LLM judge."""

    model_config = ConfigDict(extra="forbid")

    mapping_version: str = "deterministic-schema-mapping:v1"
    matches: list[SchemaEntityMatch] = Field(default_factory=list)
    ambiguity_groups: list[SchemaAmbiguityGroup] = Field(default_factory=list)
    explicit_model_ids: list[str] = Field(default_factory=list)
    inferred_model_ids: list[str] = Field(default_factory=list)
