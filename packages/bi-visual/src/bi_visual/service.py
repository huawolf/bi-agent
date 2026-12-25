"""Persistent workspace views bound to semantic queries and chart specs."""

from datetime import datetime, timezone
from uuid import uuid4

from bi_contracts import (
    MetricVersionCitation,
    NotFoundError,
    SavedView,
    SaveViewRequest,
)
from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

workspace_views = Table(
    "workspace_views",
    metadata,
    Column("view_id", String(36), primary_key=True),
    Column("name", String(256), nullable=False),
    Column("description", Text, nullable=False),
    Column("owner", String(128)),
    Column("query_spec", JSON, nullable=False),
    Column("chart_spec", JSON, nullable=False),
    Column("query_run_id", String(36)),
    Column("metric_versions", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SavedViewService:
    """Save reusable views without freezing query results or security state."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def save(
        self,
        request: SaveViewRequest,
        *,
        owner: str | None,
        metric_versions: list[MetricVersionCitation] | None = None,
    ) -> SavedView:
        now = utc_now()
        view = SavedView(
            view_id=str(uuid4()),
            name=request.name,
            description=request.description,
            owner=owner,
            query_spec=request.query_spec,
            chart_spec=request.chart_spec,
            query_run_id=request.query_run_id,
            metric_versions=metric_versions or [],
            created_at=now,
            updated_at=now,
        )
        with Session(self.engine) as session:
            session.execute(
                workspace_views.insert().values(
                    view_id=view.view_id,
                    name=view.name,
                    description=view.description,
                    owner=view.owner,
                    query_spec=view.query_spec.model_dump(mode="json"),
                    chart_spec=view.chart_spec.model_dump(mode="json"),
                    query_run_id=view.query_run_id,
                    metric_versions=[
                        item.model_dump(mode="json") for item in view.metric_versions
                    ],
                    created_at=view.created_at,
                    updated_at=view.updated_at,
                )
            )
            session.commit()
        return view

    def get(self, view_id: str) -> SavedView:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    workspace_views.select().where(workspace_views.c.view_id == view_id)
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "workspace_view_not_found",
                f"Workspace view {view_id} not found",
            )
        return SavedView.model_validate(
            {
                "view_id": row["view_id"],
                "name": row["name"],
                "description": row["description"],
                "owner": row["owner"],
                "query_spec": row["query_spec"],
                "chart_spec": row["chart_spec"],
                "query_run_id": row["query_run_id"],
                "metric_versions": row["metric_versions"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )

    def list(self, *, owner: str | None = None) -> list[SavedView]:
        query = workspace_views.select().order_by(workspace_views.c.updated_at.desc())
        if owner is not None:
            query = query.where(workspace_views.c.owner == owner)
        with Session(self.engine) as session:
            rows = session.execute(query).mappings().all()
        return [self.get(str(row["view_id"])) for row in rows]
