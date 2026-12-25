"""Warehouse transformation and materialization contracts."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from bi_contracts.semantic import Identifier


class TransformationModelCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transformation_id: Identifier | None = None
    data_source_id: Identifier = "commerce"
    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    sql_text: str = Field(min_length=1)
    output_table: Identifier
    schedule: str | None = None


class TransformationModel(BaseModel):
    transformation_id: Identifier
    data_source_id: Identifier
    name: str
    description: str
    sql_text: str
    input_tables: list[str]
    output_table: str
    schedule: str | None = None
    created_at: datetime


class MaterializationStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class MaterializationRun(BaseModel):
    run_id: str
    transformation_id: Identifier
    status: MaterializationStatus
    rows_written: int | None = None
    duration_ms: int = Field(ge=0)
    error: str | None = None
    started_at: datetime
    completed_at: datetime
