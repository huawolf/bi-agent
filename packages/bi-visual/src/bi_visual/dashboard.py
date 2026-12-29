"""Versioned custom dashboards with ownership and audience metadata."""

from collections.abc import Sequence
from datetime import datetime, timezone
from uuid import uuid4

from bi_contracts import (
    BiAgentError,
    ConflictError,
    DashboardCreateRequest,
    DashboardDraft,
    DashboardDraftUpdate,
    DashboardPublishRequest,
    DashboardVersion,
    DashboardVisibility,
    NotFoundError,
)
from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

dashboards = Table(
    "dashboards",
    metadata,
    Column("dashboard_id", String(128), primary_key=True),
    Column("draft_revision", Integer, nullable=False),
    Column("name", String(256), nullable=False),
    Column("description", Text, nullable=False),
    Column("widgets", JSON, nullable=False),
    Column("latest_published_version", Integer),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
dashboard_versions = Table(
    "dashboard_versions",
    metadata,
    Column("dashboard_id", String(128), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("name", String(256), nullable=False),
    Column("description", Text, nullable=False),
    Column("widgets", JSON, nullable=False),
    Column("change_note", Text, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("published_by", String(128)),
)
dashboard_metadata = Table(
    "dashboard_metadata",
    metadata,
    Column("dashboard_id", String(128), primary_key=True),
    Column("tenant_id", String(128), nullable=False),
    Column("owner", String(320)),
    Column("folder", String(128), nullable=False),
    Column("visibility", String(16), nullable=False),
    Column("audiences", JSON, nullable=False),
)
dashboard_version_metadata = Table(
    "dashboard_version_metadata",
    metadata,
    Column("dashboard_id", String(128), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("tenant_id", String(128), nullable=False),
    Column("owner", String(320)),
    Column("folder", String(128), nullable=False),
    Column("visibility", String(16), nullable=False),
    Column("audiences", JSON, nullable=False),
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DashboardService:
    """Maintain editable blueprints and immutable published versions."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)
        self._backfill_metadata()

    def create(
        self,
        request: DashboardCreateRequest,
        *,
        owner: str | None = None,
        tenant_id: str = "default",
    ) -> DashboardDraft:
        self._validate_audiences(request.visibility, request.audiences)
        dashboard_id = request.dashboard_id or f"dashboard_{uuid4().hex[:10]}"
        now = utc_now()
        try:
            with Session(self.engine) as session:
                session.execute(
                    dashboards.insert().values(
                        dashboard_id=dashboard_id,
                        draft_revision=1,
                        name=request.name,
                        description=request.description,
                        widgets=[
                            item.model_dump(mode="json") for item in request.widgets
                        ],
                        latest_published_version=None,
                        updated_at=now,
                    )
                )
                session.execute(
                    dashboard_metadata.insert().values(
                        dashboard_id=dashboard_id,
                        tenant_id=tenant_id,
                        owner=owner,
                        folder=request.folder,
                        visibility=request.visibility.value,
                        audiences=[
                            item.model_dump(mode="json") for item in request.audiences
                        ],
                    )
                )
                session.commit()
        except Exception as exc:
            raise ConflictError(
                "dashboard_already_exists",
                f"Dashboard {dashboard_id} already exists",
            ) from exc
        return DashboardDraft(
            dashboard_id=dashboard_id,
            name=request.name,
            description=request.description,
            folder=request.folder,
            owner=owner,
            visibility=request.visibility,
            audiences=request.audiences,
            widgets=request.widgets,
            draft_revision=1,
            latest_published_version=None,
            updated_at=now,
        )

    def get_draft(
        self,
        dashboard_id: str,
        *,
        tenant_id: str | None = None,
    ) -> DashboardDraft:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    dashboards.select().where(dashboards.c.dashboard_id == dashboard_id)
                )
                .mappings()
                .one_or_none()
            )
            meta = (
                session.execute(
                    dashboard_metadata.select().where(
                        dashboard_metadata.c.dashboard_id == dashboard_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "dashboard_not_found", f"Dashboard {dashboard_id} not found"
            )
        if (
            tenant_id is not None
            and meta is not None
            and str(meta["tenant_id"]) != tenant_id
        ):
            raise NotFoundError(
                "dashboard_not_found", f"Dashboard {dashboard_id} not found"
            )
        return DashboardDraft.model_validate(
            {
                "dashboard_id": row["dashboard_id"],
                "name": row["name"],
                "description": row["description"],
                "folder": meta["folder"] if meta is not None else "默认文件夹",
                "owner": meta["owner"] if meta is not None else None,
                "visibility": (
                    meta["visibility"]
                    if meta is not None
                    else DashboardVisibility.PRIVATE.value
                ),
                "audiences": meta["audiences"] if meta is not None else [],
                "widgets": row["widgets"],
                "draft_revision": row["draft_revision"],
                "latest_published_version": row["latest_published_version"],
                "updated_at": row["updated_at"],
            }
        )

    def update_draft(
        self,
        dashboard_id: str,
        request: DashboardDraftUpdate,
    ) -> DashboardDraft:
        current = self.get_draft(dashboard_id)
        if (
            request.expected_revision is not None
            and request.expected_revision != current.draft_revision
        ):
            raise ConflictError(
                "dashboard_draft_revision_conflict",
                "Dashboard draft has changed since it was loaded",
            )
        visibility = request.visibility or current.visibility
        audiences = (
            request.audiences if request.audiences is not None else current.audiences
        )
        self._validate_audiences(visibility, audiences)
        widgets = request.widgets if request.widgets is not None else current.widgets
        name = request.name if request.name is not None else current.name
        description = (
            request.description
            if request.description is not None
            else current.description
        )
        folder = request.folder if request.folder is not None else current.folder
        now = utc_now()
        with Session(self.engine) as session:
            session.execute(
                dashboards.update()
                .where(dashboards.c.dashboard_id == dashboard_id)
                .values(
                    draft_revision=current.draft_revision + 1,
                    name=name,
                    description=description,
                    widgets=[item.model_dump(mode="json") for item in widgets],
                    updated_at=now,
                )
            )
            if self._has_metadata(dashboard_id):
                session.execute(
                    dashboard_metadata.update()
                    .where(dashboard_metadata.c.dashboard_id == dashboard_id)
                    .values(
                        folder=folder,
                        visibility=visibility.value,
                        audiences=[item.model_dump(mode="json") for item in audiences],
                    )
                )
            else:
                session.execute(
                    dashboard_metadata.insert().values(
                        dashboard_id=dashboard_id,
                        tenant_id="default",
                        owner=current.owner,
                        folder=folder,
                        visibility=visibility.value,
                        audiences=[item.model_dump(mode="json") for item in audiences],
                    )
                )
            session.commit()
        return self.get_draft(dashboard_id)

    def publish(
        self,
        dashboard_id: str,
        request: DashboardPublishRequest,
    ) -> DashboardVersion:
        now = utc_now()
        draft = self.get_draft(dashboard_id)
        with Session(self.engine) as session:
            row = (
                session.execute(
                    dashboards.select().where(dashboards.c.dashboard_id == dashboard_id)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise NotFoundError(
                    "dashboard_not_found", f"Dashboard {dashboard_id} not found"
                )
            meta = (
                session.execute(
                    dashboard_metadata.select().where(
                        dashboard_metadata.c.dashboard_id == dashboard_id
                    )
                )
                .mappings()
                .one_or_none()
            )
            version = int(row["latest_published_version"] or 0) + 1
            session.execute(
                dashboard_versions.insert().values(
                    dashboard_id=dashboard_id,
                    version=version,
                    name=row["name"],
                    description=row["description"],
                    widgets=row["widgets"],
                    change_note=request.change_note,
                    published_at=now,
                    published_by=request.published_by,
                )
            )
            session.execute(
                dashboard_version_metadata.insert().values(
                    dashboard_id=dashboard_id,
                    version=version,
                    tenant_id=str(meta["tenant_id"]) if meta is not None else "default",
                    owner=str(meta["owner"])
                    if meta is not None and meta["owner"] is not None
                    else request.published_by,
                    folder=str(meta["folder"]) if meta is not None else draft.folder,
                    visibility=str(meta["visibility"])
                    if meta is not None
                    else draft.visibility.value,
                    audiences=meta["audiences"] if meta is not None else [],
                )
            )
            session.execute(
                dashboards.update()
                .where(dashboards.c.dashboard_id == dashboard_id)
                .values(latest_published_version=version, updated_at=now)
            )
            session.commit()
        return self.get(dashboard_id, version)

    def get(
        self,
        dashboard_id: str,
        version: int | None = None,
    ) -> DashboardVersion:
        draft = self.get_draft(dashboard_id)
        selected = version or draft.latest_published_version
        if selected is None:
            raise NotFoundError(
                "dashboard_not_published",
                f"Dashboard {dashboard_id} is not published",
            )
        with Session(self.engine) as session:
            row = (
                session.execute(
                    dashboard_versions.select().where(
                        (dashboard_versions.c.dashboard_id == dashboard_id)
                        & (dashboard_versions.c.version == selected)
                    )
                )
                .mappings()
                .one_or_none()
            )
            meta = (
                session.execute(
                    dashboard_version_metadata.select().where(
                        (dashboard_version_metadata.c.dashboard_id == dashboard_id)
                        & (dashboard_version_metadata.c.version == selected)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "dashboard_version_not_found",
                f"Dashboard {dashboard_id} version {selected} not found",
            )
        return DashboardVersion.model_validate(
            {
                "dashboard_id": row["dashboard_id"],
                "version": row["version"],
                "name": row["name"],
                "description": row["description"],
                "folder": meta["folder"] if meta is not None else draft.folder,
                "owner": (meta["owner"] if meta is not None else row["published_by"]),
                "visibility": (
                    meta["visibility"] if meta is not None else draft.visibility.value
                ),
                "audiences": meta["audiences"] if meta is not None else [],
                "widgets": row["widgets"],
                "change_note": row["change_note"],
                "published_at": row["published_at"],
                "published_by": row["published_by"],
            }
        )

    def list_latest(self, *, tenant_id: str | None = None) -> list[DashboardVersion]:
        with Session(self.engine) as session:
            statement = (
                dashboards.select()
                .with_only_columns(dashboards.c.dashboard_id)
                .where(dashboards.c.latest_published_version.is_not(None))
            )
            if tenant_id is not None:
                statement = statement.join(
                    dashboard_metadata,
                    dashboard_metadata.c.dashboard_id == dashboards.c.dashboard_id,
                ).where(dashboard_metadata.c.tenant_id == tenant_id)
            ids = [str(row[0]) for row in session.execute(statement).all()]
        return [self.get(dashboard_id) for dashboard_id in ids]

    def delete(
        self,
        dashboard_id: str,
        *,
        tenant_id: str | None = None,
    ) -> None:
        """Permanently remove a published dashboard and every stored version."""
        with Session(self.engine) as session:
            row = (
                session.execute(
                    dashboards.select().where(dashboards.c.dashboard_id == dashboard_id)
                )
                .mappings()
                .one_or_none()
            )
            meta = (
                session.execute(
                    dashboard_metadata.select().where(
                        dashboard_metadata.c.dashboard_id == dashboard_id
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None or (
                tenant_id is not None
                and meta is not None
                and str(meta["tenant_id"]) != tenant_id
            ):
                raise NotFoundError(
                    "dashboard_not_found", f"Dashboard {dashboard_id} not found"
                )
            if row["latest_published_version"] is None:
                raise ConflictError(
                    "dashboard_not_published",
                    "Only published dashboards can be deleted",
                )

            session.execute(
                dashboard_versions.delete().where(
                    dashboard_versions.c.dashboard_id == dashboard_id
                )
            )
            session.execute(
                dashboard_version_metadata.delete().where(
                    dashboard_version_metadata.c.dashboard_id == dashboard_id
                )
            )
            session.execute(
                dashboard_metadata.delete().where(
                    dashboard_metadata.c.dashboard_id == dashboard_id
                )
            )
            session.execute(
                dashboards.delete().where(dashboards.c.dashboard_id == dashboard_id)
            )
            session.commit()

    def tenant_for(self, dashboard_id: str) -> str:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    dashboard_metadata.select().where(
                        dashboard_metadata.c.dashboard_id == dashboard_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        return "default" if row is None else str(row["tenant_id"])

    def _has_metadata(self, dashboard_id: str) -> bool:
        with Session(self.engine) as session:
            row = session.execute(
                dashboard_metadata.select()
                .with_only_columns(dashboard_metadata.c.dashboard_id)
                .where(dashboard_metadata.c.dashboard_id == dashboard_id)
            ).one_or_none()
        return row is not None

    def _backfill_metadata(self) -> None:
        with Session(self.engine) as session:
            dashboard_rows = session.execute(
                dashboards.select().with_only_columns(dashboards.c.dashboard_id)
            ).all()
            existing_dashboards = {
                str(row[0])
                for row in session.execute(
                    dashboard_metadata.select().with_only_columns(
                        dashboard_metadata.c.dashboard_id
                    )
                ).all()
            }
            for row in dashboard_rows:
                dashboard_id = str(row[0])
                if dashboard_id in existing_dashboards:
                    continue
                session.execute(
                    dashboard_metadata.insert().values(
                        dashboard_id=dashboard_id,
                        tenant_id="default",
                        owner=None,
                        folder="默认文件夹",
                        visibility=DashboardVisibility.TENANT.value,
                        audiences=[],
                    )
                )

            version_rows = session.execute(
                dashboard_versions.select().with_only_columns(
                    dashboard_versions.c.dashboard_id,
                    dashboard_versions.c.version,
                    dashboard_versions.c.published_by,
                )
            ).all()
            existing_versions = {
                (str(row[0]), int(row[1]))
                for row in session.execute(
                    dashboard_version_metadata.select().with_only_columns(
                        dashboard_version_metadata.c.dashboard_id,
                        dashboard_version_metadata.c.version,
                    )
                ).all()
            }
            for version_row in version_rows:
                version_dashboard_id, version_number, published_by = version_row
                key = (str(version_dashboard_id), int(version_number))
                if key in existing_versions:
                    continue
                session.execute(
                    dashboard_version_metadata.insert().values(
                        dashboard_id=key[0],
                        version=key[1],
                        tenant_id="default",
                        owner=published_by,
                        folder="默认文件夹",
                        visibility=DashboardVisibility.TENANT.value,
                        audiences=[],
                    )
                )
            session.commit()

    @staticmethod
    def _validate_audiences(
        visibility: DashboardVisibility, audiences: Sequence[object]
    ) -> None:
        if visibility is DashboardVisibility.RESTRICTED and not audiences:
            raise BiAgentError(
                "dashboard_audience_required",
                "Restricted dashboards require at least one user or group",
                status_code=422,
            )
