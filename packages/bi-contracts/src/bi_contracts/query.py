"""Structured semantic query and execution contracts."""

from datetime import datetime
from enum import Enum
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from bi_contracts.semantic import (
    FilterExpr,
    FilterOperator,
    Identifier,
    MetricRef,
)

OutputName = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
        min_length=1,
        max_length=128,
    ),
]


class TimeGrain(str, Enum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


class QueryMode(str, Enum):
    """Explicit query shape selected before SQL compilation."""

    METRIC_AGGREGATE = "metric_aggregate"
    DETAIL = "detail"
    TREND = "trend"
    RANKING = "ranking"
    DISTRIBUTION = "distribution"
    PERIOD_COMPARISON = "period_comparison"
    ATTRIBUTION = "attribution"


def distribution_share_name(metric_id: str) -> str:
    """Return the deterministic output name for a distribution share."""

    return f"share_{metric_id}"


class OrderDirection(str, Enum):
    ASC = "asc"
    DESC = "desc"


class ModelRef(BaseModel):
    model_id: Identifier
    version: int | None = Field(default=None, ge=1)


class DimensionSelection(BaseModel):
    name: Identifier
    alias: OutputName | None = None
    grain: TimeGrain | None = None

    @property
    def output_name(self) -> str:
        return self.alias or self.name


class OrderTerm(BaseModel):
    field: OutputName
    direction: OrderDirection = OrderDirection.ASC


class MetricFilterExpr(BaseModel):
    """A threshold applied to an aggregate metric after grouping."""

    model_config = ConfigDict(extra="forbid")

    metric_id: Identifier
    operator: FilterOperator = FilterOperator.GT
    value: float


class CorrectionRecord(BaseModel):
    """A deterministic semantic correction applied before SQL compilation."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    rule_version: str = "1"
    before: object | None = None
    after: object | None = None
    reason: str


class TimeRange(BaseModel):
    start: datetime
    end: datetime
    timezone: str = "UTC"
    field: Identifier | None = None

    @model_validator(mode="after")
    def validate_range(self) -> "TimeRange":
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown timezone: {self.timezone}") from exc
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("time range boundaries must include a timezone")
        if self.start >= self.end:
            raise ValueError("time range start must be before end")
        return self


class QuerySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_ids: list[ModelRef] = Field(min_length=1)
    metrics: list[MetricRef] = Field(min_length=1)
    query_mode: QueryMode = QueryMode.METRIC_AGGREGATE
    dimensions: list[DimensionSelection] = Field(default_factory=list)
    filters: list[FilterExpr] = Field(default_factory=list)
    metric_filters: list[MetricFilterExpr] = Field(default_factory=list)
    time_range: TimeRange | None = None
    order_by: list[OrderTerm] = Field(default_factory=list)
    limit: int = Field(default=1000, ge=1, le=10000)

    @model_validator(mode="after")
    def validate_outputs(self) -> "QuerySpec":
        output_names = [item.output_name for item in self.dimensions]
        output_names.extend(metric.metric_id for metric in self.metrics)
        if len(output_names) != len(set(output_names)):
            raise ValueError("query output names must be unique")
        unknown_order_fields = [
            order.field for order in self.order_by if order.field not in output_names
        ]
        if unknown_order_fields:
            raise ValueError(
                "order fields must reference selected outputs: "
                + ", ".join(unknown_order_fields)
            )
        selected_metric_ids = {metric.metric_id for metric in self.metrics}
        unknown_metric_filters = [
            item.metric_id
            for item in self.metric_filters
            if item.metric_id not in selected_metric_ids
        ]
        if unknown_metric_filters:
            raise ValueError(
                "metric filters must reference selected metrics: "
                + ", ".join(unknown_metric_filters)
            )
        return self


class MetricVersionCitation(BaseModel):
    metric_id: Identifier
    version: int = Field(ge=1)
    citation: str


class CompiledQuery(BaseModel):
    dialect: str
    sql: str
    parameters: dict[str, object] = Field(default_factory=dict)
    applied_metric_versions: list[MetricVersionCitation] = Field(default_factory=list)
    applied_policies: list[str] = Field(default_factory=list)
    corrections: list[CorrectionRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ResultColumn(BaseModel):
    name: str
    data_type: str


class ResultSet(BaseModel):
    query_run_id: str
    columns: list[ResultColumn]
    rows: list[dict[str, object]]
    total_rows: int | None = None
    truncated: bool = False
    metric_versions: list[MetricVersionCitation] = Field(default_factory=list)
    time_range: TimeRange | None = None
    source_snapshot: str | None = None
    execution_time_ms: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


class QueryRunStatus(str, Enum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class QueryRun(BaseModel):
    query_run_id: str
    status: QueryRunStatus
    requested_by: str | None = None
    spec: QuerySpec
    compiled_query: CompiledQuery | None = None
    row_count: int | None = Field(default=None, ge=0)
    truncated: bool = False
    duration_ms: int = Field(ge=0)
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
