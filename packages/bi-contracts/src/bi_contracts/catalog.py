"""Data source and catalog snapshot contracts."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from bi_contracts.semantic import Identifier


class DataSourceKind(str, Enum):
    DUCKDB = "duckdb"


class DataSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source_id: Identifier
    name: str = Field(min_length=1, max_length=256)
    kind: DataSourceKind
    connection_ref: str
    snapshot_version: int | None = Field(default=None, ge=1)
    last_sync_at: datetime | None = None


class CatalogColumn(BaseModel):
    name: str
    data_type: str
    nullable: bool
    ordinal_position: int = Field(ge=1)


class CatalogTable(BaseModel):
    schema_name: str
    table_name: str
    columns: list[CatalogColumn] = Field(default_factory=list)


class CatalogSnapshot(BaseModel):
    data_source_id: Identifier
    version: int = Field(ge=1)
    captured_at: datetime
    tables: list[CatalogTable] = Field(default_factory=list)
