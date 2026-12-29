"""Cross-resource lineage graph contracts."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LineageNodeType(str, Enum):
    DATASOURCE = "datasource"
    TABLE = "table"
    FIELD = "field"
    SEMANTIC_MODEL = "semantic_model"
    METRIC = "metric"
    TRANSFORMATION = "transformation"
    CHART = "chart"
    DASHBOARD = "dashboard"
    REPORT = "report"
    DATA_PRODUCT = "data_product"
    ROBOT = "robot"


class LineageEvidenceType(str, Enum):
    DECLARED = "declared"
    SQL_PARSED = "sql_parsed"
    RUNTIME = "runtime"
    INFERRED = "inferred"


class LineageNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: LineageNodeType
    name: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class LineageEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    target_id: str
    evidence_type: LineageEvidenceType
    evidence: str = ""


class LineageGraph(BaseModel):
    nodes: list[LineageNode] = Field(default_factory=list)
    edges: list[LineageEdge] = Field(default_factory=list)
