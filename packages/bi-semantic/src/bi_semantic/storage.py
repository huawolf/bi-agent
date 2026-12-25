"""SQLAlchemy-backed storage for semantic models and immutable metrics."""

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from bi_contracts import (
    ConflictError,
    MetricDefinition,
    MetricDraft,
    MetricStatus,
    MetricVersion,
    NotFoundError,
    SemanticModelDefinition,
    SemanticModelVersion,
)
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

metadata = MetaData()

semantic_models = Table(
    "semantic_models",
    metadata,
    Column("model_id", String(128), primary_key=True),
    Column("latest_version", Integer, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
semantic_model_versions = Table(
    "semantic_model_versions",
    metadata,
    Column("model_id", String(128), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("definition", JSON, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("published_by", String(128)),
)
metrics = Table(
    "metrics",
    metadata,
    Column("metric_id", String(128), primary_key=True),
    Column("draft_revision", Integer, nullable=False),
    Column("draft_definition", JSON, nullable=False),
    Column("status", String(32), nullable=False),
    Column("latest_published_version", Integer),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
metric_versions = Table(
    "metric_versions",
    metadata,
    Column("metric_id", String(128), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("definition", JSON, nullable=False),
    Column("change_note", Text, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("published_by", String(128)),
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SemanticStore:
    """Persistence adapter with explicit draft and immutable-version semantics."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def publish_model(
        self,
        definition: SemanticModelDefinition,
        published_by: str | None,
    ) -> SemanticModelVersion:
        published_at = utc_now()
        payload = definition.model_dump(mode="json")
        with Session(self.engine) as session:
            latest = session.execute(
                select(semantic_models.c.latest_version).where(
                    semantic_models.c.model_id == definition.model_id
                )
            ).scalar_one_or_none()
            version = (latest or 0) + 1
            session.execute(
                insert(semantic_model_versions).values(
                    model_id=definition.model_id,
                    version=version,
                    definition=payload,
                    published_at=published_at,
                    published_by=published_by,
                )
            )
            if latest is None:
                session.execute(
                    insert(semantic_models).values(
                        model_id=definition.model_id,
                        latest_version=version,
                        updated_at=published_at,
                    )
                )
            else:
                session.execute(
                    update(semantic_models)
                    .where(semantic_models.c.model_id == definition.model_id)
                    .values(latest_version=version, updated_at=published_at)
                )
            session.commit()
        return SemanticModelVersion(
            definition=definition,
            version=version,
            published_at=published_at,
            published_by=published_by,
        )

    def get_model(
        self,
        model_id: str,
        version: int | None = None,
    ) -> SemanticModelVersion:
        with Session(self.engine) as session:
            selected = version
            if selected is None:
                selected = session.execute(
                    select(semantic_models.c.latest_version).where(
                        semantic_models.c.model_id == model_id
                    )
                ).scalar_one_or_none()
            if selected is None:
                raise NotFoundError(
                    "semantic_model_not_found", f"Semantic model {model_id} not found"
                )
            row = (
                session.execute(
                    select(semantic_model_versions).where(
                        and_(
                            semantic_model_versions.c.model_id == model_id,
                            semantic_model_versions.c.version == selected,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "semantic_model_version_not_found",
                f"Semantic model {model_id} version {selected} not found",
            )
        return _model_version_from_row(dict(row))

    def list_models(self) -> list[SemanticModelVersion]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    select(semantic_model_versions).order_by(
                        semantic_model_versions.c.model_id,
                        semantic_model_versions.c.version.desc(),
                    )
                )
                .mappings()
                .all()
            )
        seen: set[str] = set()
        result: list[SemanticModelVersion] = []
        for row in rows:
            model_id = str(row["model_id"])
            if model_id not in seen:
                seen.add(model_id)
                result.append(_model_version_from_row(dict(row)))
        return result

    def create_metric(
        self, metric_id: str, definition: MetricDefinition
    ) -> MetricDraft:
        now = utc_now()
        try:
            with Session(self.engine) as session:
                session.execute(
                    insert(metrics).values(
                        metric_id=metric_id,
                        draft_revision=1,
                        draft_definition=definition.model_dump(mode="json"),
                        status=MetricStatus.DRAFT.value,
                        latest_published_version=None,
                        updated_at=now,
                    )
                )
                session.commit()
        except IntegrityError as exc:
            raise ConflictError(
                "metric_already_exists", f"Metric {metric_id} already exists"
            ) from exc
        return MetricDraft(
            metric_id=metric_id,
            draft_revision=1,
            definition=definition,
            status=MetricStatus.DRAFT,
            latest_published_version=None,
            updated_at=now,
        )

    def update_metric_draft(
        self,
        metric_id: str,
        definition: MetricDefinition,
        expected_revision: int | None,
    ) -> MetricDraft:
        now = utc_now()
        with Session(self.engine) as session:
            row = (
                session.execute(select(metrics).where(metrics.c.metric_id == metric_id))
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise NotFoundError("metric_not_found", f"Metric {metric_id} not found")
            current_revision = int(row["draft_revision"])
            if expected_revision is not None and expected_revision != current_revision:
                raise ConflictError(
                    "metric_draft_revision_conflict",
                    f"Expected revision {expected_revision}, current revision is "
                    f"{current_revision}",
                )
            new_revision = current_revision + 1
            session.execute(
                update(metrics)
                .where(metrics.c.metric_id == metric_id)
                .values(
                    draft_revision=new_revision,
                    draft_definition=definition.model_dump(mode="json"),
                    status=MetricStatus.DRAFT.value,
                    updated_at=now,
                )
            )
            session.commit()
            latest_published = row["latest_published_version"]
        return MetricDraft(
            metric_id=metric_id,
            draft_revision=new_revision,
            definition=definition,
            status=MetricStatus.DRAFT,
            latest_published_version=latest_published,
            updated_at=now,
        )

    def get_metric_draft(self, metric_id: str) -> MetricDraft:
        with Session(self.engine) as session:
            row = (
                session.execute(select(metrics).where(metrics.c.metric_id == metric_id))
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError("metric_not_found", f"Metric {metric_id} not found")
        return _metric_draft_from_row(dict(row))

    def publish_metric(
        self,
        metric_id: str,
        definition: MetricDefinition,
        expected_revision: int | None,
        change_note: str,
        published_by: str | None,
    ) -> MetricVersion:
        published_at = utc_now()
        with Session(self.engine) as session:
            row = (
                session.execute(select(metrics).where(metrics.c.metric_id == metric_id))
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise NotFoundError("metric_not_found", f"Metric {metric_id} not found")
            current_revision = int(row["draft_revision"])
            if expected_revision is not None and expected_revision != current_revision:
                raise ConflictError(
                    "metric_draft_revision_conflict",
                    f"Expected revision {expected_revision}, current revision is "
                    f"{current_revision}",
                )
            latest = row["latest_published_version"]
            version = int(latest or 0) + 1
            session.execute(
                insert(metric_versions).values(
                    metric_id=metric_id,
                    version=version,
                    definition=definition.model_dump(mode="json"),
                    change_note=change_note,
                    published_at=published_at,
                    published_by=published_by,
                )
            )
            session.execute(
                update(metrics)
                .where(metrics.c.metric_id == metric_id)
                .values(
                    status=MetricStatus.PUBLISHED.value,
                    latest_published_version=version,
                    updated_at=published_at,
                )
            )
            session.commit()
        return MetricVersion(
            metric_id=metric_id,
            version=version,
            definition=definition,
            change_note=change_note,
            published_at=published_at,
            published_by=published_by,
        )

    def get_metric_version(
        self,
        metric_id: str,
        version: int | None,
    ) -> MetricVersion:
        with Session(self.engine) as session:
            selected = version
            if selected is None:
                selected = session.execute(
                    select(metrics.c.latest_published_version).where(
                        metrics.c.metric_id == metric_id
                    )
                ).scalar_one_or_none()
            if selected is None:
                latest = session.execute(
                    select(metrics.c.latest_published_version).where(
                        metrics.c.metric_id == metric_id
                    )
                ).scalar_one_or_none()
                if latest is None:
                    raise NotFoundError(
                        "metric_not_found", f"Metric {metric_id} not found"
                    )
                raise NotFoundError(
                    "metric_not_published", f"Metric {metric_id} is not published"
                )
            row = (
                session.execute(
                    select(metric_versions).where(
                        and_(
                            metric_versions.c.metric_id == metric_id,
                            metric_versions.c.version == selected,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "metric_version_not_found",
                f"Metric {metric_id} version {selected} not found",
            )
        return _metric_version_from_row(dict(row))

    def list_latest_metrics(self, model_id: str | None = None) -> list[MetricVersion]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    select(metric_versions)
                    .join(
                        metrics,
                        and_(
                            metric_versions.c.metric_id == metrics.c.metric_id,
                            metric_versions.c.version
                            == metrics.c.latest_published_version,
                        ),
                    )
                    .order_by(metric_versions.c.metric_id)
                )
                .mappings()
                .all()
            )
        versions = [_metric_version_from_row(dict(row)) for row in rows]
        if model_id is not None:
            versions = [
                item for item in versions if item.definition.model_id == model_id
            ]
        return versions


def _model_version_from_row(row: Mapping[str, Any]) -> SemanticModelVersion:
    return SemanticModelVersion.model_validate(
        {
            "definition": row["definition"],
            "version": row["version"],
            "published_at": row["published_at"],
            "published_by": row["published_by"],
        }
    )


def _metric_draft_from_row(row: Mapping[str, Any]) -> MetricDraft:
    return MetricDraft.model_validate(
        {
            "metric_id": row["metric_id"],
            "draft_revision": row["draft_revision"],
            "definition": row["draft_definition"],
            "status": row["status"],
            "latest_published_version": row["latest_published_version"],
            "updated_at": row["updated_at"],
        }
    )


def _metric_version_from_row(row: Mapping[str, Any]) -> MetricVersion:
    return MetricVersion.model_validate(
        {
            "metric_id": row["metric_id"],
            "version": row["version"],
            "definition": row["definition"],
            "change_note": row["change_note"],
            "published_at": row["published_at"],
            "published_by": row["published_by"],
        }
    )
