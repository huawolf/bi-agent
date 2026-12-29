"""Controlled chart specifications and saved workspace views."""

from datetime import datetime
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from bi_contracts.query import MetricVersionCitation, QuerySpec

FieldName = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
        min_length=1,
        max_length=128,
    ),
]


class ChartType(str, Enum):
    BAR = "bar"
    LINE = "line"
    PIE = "pie"
    METRIC_CARD = "metric_card"
    TABLE = "table"
    SCATTER = "scatter"
    FUNNEL = "funnel"


class ChartEncoding(BaseModel):
    x: FieldName | None = None
    y: list[FieldName] = Field(min_length=1)
    color: FieldName | None = None


class ChartSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chart_type: ChartType
    title: str = Field(min_length=1, max_length=256)
    encoding: ChartEncoding
    labels: dict[str, str] = Field(default_factory=dict)


class SaveViewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    query_spec: QuerySpec
    chart_spec: ChartSpec
    query_run_id: str | None = None


class SavedView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view_id: str
    name: str
    description: str
    owner: str | None = None
    query_spec: QuerySpec
    chart_spec: ChartSpec
    query_run_id: str | None = None
    metric_versions: list[MetricVersionCitation] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
