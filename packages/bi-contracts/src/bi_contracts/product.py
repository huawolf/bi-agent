"""Dashboards, data products, and digital robots."""

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bi_contracts.analysis import ComparisonRequest, CompiledSqlSnapshot
from bi_contracts.governance import AccessRequirement
from bi_contracts.query import QuerySpec
from bi_contracts.semantic import Identifier
from bi_contracts.visual import ChartSpec


class DashboardWidget(BaseModel):
    view_id: str
    title: str | None = None
    column: int = Field(default=0, ge=0, le=11)
    row: int = Field(default=0, ge=0)
    width: int = Field(default=6, ge=1, le=12)
    height: int = Field(default=4, ge=1, le=24)


class DashboardVisibility(str, Enum):
    PRIVATE = "private"
    RESTRICTED = "restricted"
    TENANT = "tenant"


class DashboardAudience(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: Literal["user", "group"]
    subject_id: str = Field(min_length=1, max_length=320)


class DashboardCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dashboard_id: Identifier | None = None
    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    folder: str = Field(default="默认文件夹", max_length=128)
    visibility: DashboardVisibility = DashboardVisibility.PRIVATE
    audiences: list[DashboardAudience] = Field(default_factory=list)
    widgets: list[DashboardWidget] = Field(min_length=1)


class DashboardDraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = None
    folder: str | None = Field(default=None, min_length=1, max_length=128)
    visibility: DashboardVisibility | None = None
    audiences: list[DashboardAudience] | None = None
    widgets: list[DashboardWidget] | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class DashboardPublishRequest(BaseModel):
    published_by: str | None = None
    change_note: str = ""


class DashboardDraft(BaseModel):
    dashboard_id: Identifier
    name: str
    description: str
    folder: str = "默认文件夹"
    owner: str | None = None
    visibility: DashboardVisibility = DashboardVisibility.PRIVATE
    audiences: list[DashboardAudience] = Field(default_factory=list)
    widgets: list[DashboardWidget]
    draft_revision: int = Field(ge=1)
    latest_published_version: int | None = Field(default=None, ge=1)
    updated_at: datetime


class DashboardVersion(BaseModel):
    dashboard_id: Identifier
    name: str
    description: str
    folder: str = "默认文件夹"
    owner: str | None = None
    visibility: DashboardVisibility = DashboardVisibility.PRIVATE
    audiences: list[DashboardAudience] = Field(default_factory=list)
    widgets: list[DashboardWidget]
    version: int = Field(ge=1)
    change_note: str = ""
    published_at: datetime
    published_by: str | None = None


class DashboardWidgetAccess(BaseModel):
    widget: DashboardWidget
    allowed: bool
    view_name: str | None = None
    query_spec: QuerySpec | None = None
    chart_spec: ChartSpec | None = None
    required_resources: list[AccessRequirement] = Field(default_factory=list)
    denied_resources: list[AccessRequirement] = Field(default_factory=list)


class CustomDashboardSummary(BaseModel):
    dashboard_id: str
    name: str
    description: str = ""
    folder: str = "默认文件夹"
    owner: str | None = None
    visibility: DashboardVisibility
    version: int
    accessible_widget_count: int = Field(ge=0)
    total_widget_count: int = Field(ge=0)
    can_edit: bool = False
    published_at: datetime


class CustomDashboardDetail(BaseModel):
    dashboard: DashboardVersion
    widgets: list[DashboardWidgetAccess] = Field(default_factory=list)
    can_edit: bool = False


class PersonalDashboardSettings(BaseModel):
    dashboard_ids: list[str] = Field(default_factory=list)
    robot_ids: list[str] = Field(default_factory=list)
    configured: bool = False
    updated_at: datetime | None = None


class PersonalDashboardSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dashboard_ids: list[str] = Field(default_factory=list, max_length=100)
    robot_ids: list[str] = Field(default_factory=list, max_length=100)


class DataProductStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    DEPRECATED = "deprecated"


class ResourceReference(BaseModel):
    resource_type: Literal[
        "semantic_model",
        "metric",
        "dashboard",
        "report",
        "robot",
    ]
    resource_id: str
    version: int | None = Field(default=None, ge=1)


class DataProductDefinition(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    domain: str = "general"
    owner: str = ""
    resources: list[ResourceReference] = Field(min_length=1)


class DataProductCreateRequest(BaseModel):
    product_id: Identifier | None = None
    definition: DataProductDefinition


class DataProductPublishRequest(BaseModel):
    published_by: str | None = None
    change_note: str = ""


class DataProductVersion(BaseModel):
    product_id: Identifier
    definition: DataProductDefinition
    version: int = Field(ge=1)
    status: DataProductStatus
    change_note: str = ""
    published_at: datetime | None = None
    published_by: str | None = None


class RobotCapability(str, Enum):
    QUERY = "query"
    ANALYSIS = "analysis"
    REPORT = "report"
    KNOWLEDGE = "knowledge"


class RobotDefinition(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    question: str = ""
    source_turn_id: str | None = None
    capability: RobotCapability
    instruction: str = ""
    query_spec: QuerySpec | None = None
    comparison_request: ComparisonRequest | None = None
    sql_snapshots: list[CompiledSqlSnapshot] = Field(default_factory=list)
    visible_on_dashboard: bool = True
    interval_minutes: int | None = Field(default=None, ge=1)
    enabled: bool = True


class RobotCreateRequest(BaseModel):
    robot_id: Identifier | None = None
    definition: RobotDefinition


class Robot(BaseModel):
    robot_id: Identifier
    definition: RobotDefinition
    owner: str | None = None
    created_at: datetime
    last_run_at: datetime | None = None


class RobotRunStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RobotRun(BaseModel):
    run_id: str
    robot_id: Identifier
    status: RobotRunStatus
    result: dict[str, object] | None = None
    error: str | None = None
    started_at: datetime
    completed_at: datetime
