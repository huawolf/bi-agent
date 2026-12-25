"""Semantic model and metric-center contracts."""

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


class DimensionDefinition(BaseModel):
    dimension_id: Identifier | None = None
    name: Identifier
    expression: Expression
    data_type: DataType = DataType.STRING
    description: str = ""
    synonyms: list[str] = Field(default_factory=list)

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
    def validate_model(self) -> "SemanticModelDefinition":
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
    expression: Expression
    base_metrics: list[MetricRef] = Field(default_factory=list)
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
    def validate_definition(self) -> "MetricDefinition":
        if self.metric_type is MetricType.ATOMIC:
            if self.aggregation is None:
                raise ValueError("atomic metrics require an aggregation")
            if self.base_metrics:
                raise ValueError("atomic metrics cannot declare base_metrics")
        else:
            if self.aggregation is not None:
                raise ValueError("derived metrics cannot declare an aggregation")
            if not self.base_metrics:
                raise ValueError("derived metrics require base_metrics")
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
