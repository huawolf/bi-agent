"""Semantic model and metric-center contracts."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identifier = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
        min_length=1,
        max_length=128,
    ),
]
Expression = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MetricType(str, Enum):
    ATOMIC = "atomic"
    DERIVED = "derived"
    RATIO = "ratio"
    CUMULATIVE = "cumulative"
    CONVERSION = "conversion"


class MetricAggregation(str, Enum):
    SUM = "sum"
    AVG = "avg"
    MIN = "min"
    MAX = "max"
    COUNT = "count"
    COUNT_DISTINCT = "count_distinct"


class MetricStatus(str, Enum):
    DRAFT = "draft"
    REVIEWED = "reviewed"
    PUBLISHED = "published"
    DEPRECATED = "deprecated"


class RelationCardinality(str, Enum):
    ONE_TO_ONE = "1:1"
    MANY_TO_ONE = "N:1"
    ONE_TO_MANY = "1:N"
    MANY_TO_MANY = "N:N"


class JoinType(str, Enum):
    INNER = "inner"
    LEFT = "left"
    RIGHT = "right"
    FULL = "full"


class DataType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"


class MetricRef(BaseModel):
    metric_id: Identifier
    version: int | None = Field(default=None, ge=1)


class FilterOperator(str, Enum):
    EQ = "eq"
    NE = "ne"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    NOT_IN = "not_in"
    IS_NULL = "is_null"
    NOT_NULL = "not_null"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"


class FilterExpr(BaseModel):
    field: Identifier
    operator: FilterOperator
    value: object | list[object] | None = None


class DimensionValueDefinition(BaseModel):
    """Published controlled member used for dimension-value recall."""

    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=256)
    display_name: str | None = Field(default=None, max_length=256)
    aliases: list[str] = Field(default_factory=list)
    hierarchy_path: list[str] = Field(default_factory=list)


class DimensionDefinition(BaseModel):
    dimension_id: Identifier | None = None
    name: Identifier
    expression: Expression
    data_type: DataType = DataType.STRING
    description: str = ""
    synonyms: list[str] = Field(default_factory=list)
    values: list[DimensionValueDefinition] = Field(default_factory=list)

    @property
    def resource_id(self) -> str:
        return self.dimension_id or self.name


class SemanticModelDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: Identifier
    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    dataset_name: Identifier
    table_name: Identifier
    default_time_dimension: Identifier
    timezone: str = "UTC"
    dimensions: list[DimensionDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_model(self) -> SemanticModelDefinition:
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown timezone: {self.timezone}") from exc
        names = [dimension.name for dimension in self.dimensions]
        if len(names) != len(set(names)):
            raise ValueError("dimension names must be unique")
        resource_ids = [dimension.resource_id for dimension in self.dimensions]
        if len(resource_ids) != len(set(resource_ids)):
            raise ValueError("dimension ids must be unique")
        if self.default_time_dimension not in names:
            raise ValueError("default_time_dimension must reference a dimension")
        for dimension in self.dimensions:
            values = [item.value for item in dimension.values]
            if len(values) != len(set(values)):
                raise ValueError(
                    f"dimension {dimension.name} contains duplicate controlled values"
                )
        default = next(
            dimension
            for dimension in self.dimensions
            if dimension.name == self.default_time_dimension
        )
        if default.data_type not in {DataType.DATE, DataType.DATETIME}:
            raise ValueError("default_time_dimension must be a date or datetime")
        return self


class SemanticModelVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    definition: SemanticModelDefinition
    version: int = Field(ge=1)
    published_at: datetime
    published_by: str | None = None


class SemanticModelRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: Identifier
    version: int | None = Field(default=None, ge=1)


class RelationJoinKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    left_field: Identifier
    right_field: Identifier


class SemanticRelationDefinition(BaseModel):
    """Published relationship with explicit cardinality and join safety rules."""

    model_config = ConfigDict(extra="forbid")

    relation_id: Identifier
    version: int = Field(default=1, ge=1)
    left_model: SemanticModelRef
    right_model: SemanticModelRef
    join_keys: list[RelationJoinKey] = Field(min_length=1)
    cardinality: RelationCardinality
    allowed_join_types: list[JoinType] = Field(default_factory=lambda: [JoinType.LEFT])
    filters: list[FilterExpr] = Field(default_factory=list)
    priority: int = Field(default=0, ge=0)
    enabled: bool = True

    @model_validator(mode="after")
    def validate_relation(self) -> SemanticRelationDefinition:
        if self.left_model.model_id == self.right_model.model_id:
            raise ValueError("relationship models must be different")
        if not self.allowed_join_types:
            raise ValueError("relationship must allow at least one join type")
        return self


class SemanticDatasetDefinition(BaseModel):
    """Queryable business domain over one or more versioned semantic models."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: Identifier
    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    owner: str | None = None
    model_refs: list[SemanticModelRef] = Field(min_length=1)
    relation_ids: list[Identifier] = Field(default_factory=list)
    timezone: str = "Asia/Shanghai"
    allowed_time_grains: list[str] = Field(default_factory=list)
    allowed_query_modes: list[str] = Field(default_factory=list)
    row_limit: int = Field(default=10000, ge=1)
    required_slots: list[str] = Field(default_factory=list)
    visible_scopes: list[str] = Field(default_factory=lambda: ["default"])

    @model_validator(mode="after")
    def validate_dataset(self) -> SemanticDatasetDefinition:
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown timezone: {self.timezone}") from exc
        model_ids = [item.model_id for item in self.model_refs]
        if len(model_ids) != len(set(model_ids)):
            raise ValueError("dataset model refs must be unique")
        return self


class SemanticDatasetVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    definition: SemanticDatasetDefinition
    version: int = Field(ge=1)
    published_at: datetime
    published_by: str | None = None


class MetricDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: Identifier
    name: str = Field(min_length=1, max_length=256)
    display_name: str | None = Field(default=None, max_length=256)
    english_name: str | None = Field(default=None, max_length=256)
    synonyms: list[str] = Field(default_factory=list)
    description: str = ""
    formula_description: str = ""
    metric_type: MetricType = MetricType.ATOMIC
    aggregation: MetricAggregation | None = None
    expression: Expression | None = None
    base_metrics: list[MetricRef] = Field(default_factory=list)
    numerator: MetricRef | None = None
    denominator: MetricRef | None = None
    zero_denominator: str = "null"
    base_metric: MetricRef | None = None
    cumulative_time_dimension: Identifier | None = None
    cumulative_window: int | None = Field(default=None, ge=1)
    cumulative_partition_dimensions: list[Identifier] = Field(default_factory=list)
    conversion_entity_key: Identifier | None = None
    conversion_start_event: Identifier | None = None
    conversion_end_event: Identifier | None = None
    conversion_window: str | None = None
    filters: list[FilterExpr] = Field(default_factory=list)
    time_dimension: Identifier | None = None
    timezone: str | None = None
    unit: str | None = None
    currency: str | None = None
    owner: str | None = None
    approver: str | None = None
    domain: str | None = None
    business_line: str | None = None
    tags: list[str] = Field(default_factory=list)
    tier: str | None = None
    sensitivity: str = "internal"
    precision: int | None = Field(default=None, ge=0, le=8)
    null_policy: str = "preserve"
    additivity: str = "additive"
    supported_dimensions: list[Identifier] = Field(default_factory=list)
    excluded_dimensions: list[Identifier] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_definition(self) -> MetricDefinition:
        if self.metric_type is MetricType.ATOMIC:
            if self.aggregation is None:
                raise ValueError("atomic metrics require an aggregation")
            if self.expression is None:
                raise ValueError("atomic metrics require an expression")
            if self.base_metrics or self.numerator or self.denominator:
                raise ValueError("atomic metrics cannot declare composite metric refs")
        elif self.metric_type is MetricType.DERIVED:
            if self.aggregation is not None:
                raise ValueError("derived metrics cannot declare an aggregation")
            if not self.base_metrics:
                raise ValueError("derived metrics require base_metrics")
            if self.expression is None:
                raise ValueError("derived metrics require an expression")
        elif self.metric_type is MetricType.RATIO:
            if self.aggregation is not None or self.base_metrics:
                raise ValueError("ratio metrics use numerator and denominator refs")
            if self.numerator is None or self.denominator is None:
                raise ValueError("ratio metrics require numerator and denominator")
            if self.zero_denominator not in {"null", "error"}:
                raise ValueError("zero_denominator must be 'null' or 'error'")
        elif self.metric_type is MetricType.CUMULATIVE:
            if self.aggregation is not None or self.base_metrics:
                raise ValueError("cumulative metrics use base_metric")
            if self.base_metric is None:
                raise ValueError("cumulative metrics require base_metric")
        else:
            if self.aggregation is not None or self.base_metrics:
                raise ValueError("conversion metrics declare event-based semantics")
            required = (
                self.conversion_entity_key,
                self.conversion_start_event,
                self.conversion_end_event,
                self.conversion_window,
            )
            if any(item is None for item in required):
                raise ValueError(
                    "conversion metrics require entity, events, and window"
                )
        if self.timezone is not None:
            try:
                ZoneInfo(self.timezone)
            except ZoneInfoNotFoundError as exc:
                raise ValueError(f"unknown timezone: {self.timezone}") from exc
        overlap = set(self.supported_dimensions) & set(self.excluded_dimensions)
        if overlap:
            raise ValueError(
                "dimensions cannot be both supported and excluded: "
                + ", ".join(sorted(overlap))
            )
        return self


class MetricCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_id: Identifier | None = None
    definition: MetricDefinition
    created_by: str | None = None


class MetricDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_id: Identifier
    draft_revision: int = Field(ge=1)
    definition: MetricDefinition
    status: MetricStatus
    latest_published_version: int | None = Field(default=None, ge=1)
    updated_at: datetime


class MetricDraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    definition: MetricDefinition
    expected_revision: int | None = Field(default=None, ge=1)


class MetricPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int | None = Field(default=None, ge=1)
    change_note: str = ""
    published_by: str | None = None


class MetricVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_id: Identifier
    version: int = Field(ge=1)
    definition: MetricDefinition
    change_note: str = ""
    published_at: datetime
    published_by: str | None = None

    @property
    def citation(self) -> str:
        return f"metric::{self.metric_id}@v{self.version}"
