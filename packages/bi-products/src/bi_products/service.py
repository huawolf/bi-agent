"""Persistent data products and digital robot execution records."""

from __future__ import annotations

import builtins
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from bi_contracts import (
    ConflictError,
    DataProductCreateRequest,
    DataProductDefinition,
    DataProductPublishRequest,
    DataProductStatus,
    DataProductVersion,
    NotFoundError,
    Principal,
    Robot,
    RobotCreateRequest,
    RobotDefinition,
    RobotRun,
    RobotRunStatus,
)
from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

data_products = Table(
    "data_products",
    metadata,
    Column("product_id", String(128), primary_key=True),
    Column("draft_revision", Integer, nullable=False),
    Column("draft_definition", JSON, nullable=False),
    Column("status", String(32), nullable=False),
    Column("latest_published_version", Integer),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
data_product_versions = Table(
    "data_product_versions",
    metadata,
    Column("product_id", String(128), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("definition", JSON, nullable=False),
    Column("change_note", Text, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("published_by", String(128)),
)
robots = Table(
    "robots",
    metadata,
    Column("robot_id", String(128), primary_key=True),
    Column("definition", JSON, nullable=False),
    Column("owner", String(128)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("last_run_at", DateTime(timezone=True)),
)
robot_runs = Table(
    "robot_runs",
    metadata,
    Column("run_id", String(36), primary_key=True),
    Column("robot_id", String(128), nullable=False),
    Column("status", String(32), nullable=False),
    Column("result", JSON),
    Column("error", Text),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("completed_at", DateTime(timezone=True), nullable=False),
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DataProductService:
    """Version bundles of governed BI resources for portal consumption."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def create(self, request: DataProductCreateRequest) -> DataProductVersion:
        product_id = request.product_id or f"product_{uuid4().hex[:10]}"
        now = utc_now()
        try:
            with Session(self.engine) as session:
                session.execute(
                    data_products.insert().values(
                        product_id=product_id,
                        draft_revision=1,
                        draft_definition=request.definition.model_dump(mode="json"),
                        status=DataProductStatus.DRAFT.value,
                        latest_published_version=None,
                        updated_at=now,
                    )
                )
                session.commit()
        except Exception as exc:
            raise ConflictError(
                "data_product_already_exists",
                f"Data product {product_id} already exists",
            ) from exc
        return DataProductVersion(
            product_id=product_id,
            definition=request.definition,
            version=1,
            status=DataProductStatus.DRAFT,
        )

    def publish(
        self,
        product_id: str,
        request: DataProductPublishRequest,
    ) -> DataProductVersion:
        now = utc_now()
        with Session(self.engine) as session:
            row = (
                session.execute(
                    data_products.select().where(
                        data_products.c.product_id == product_id
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise NotFoundError(
                    "data_product_not_found",
                    f"Data product {product_id} not found",
                )
            version = int(row["latest_published_version"] or 0) + 1
            session.execute(
                data_product_versions.insert().values(
                    product_id=product_id,
                    version=version,
                    definition=row["draft_definition"],
                    change_note=request.change_note,
                    published_at=now,
                    published_by=request.published_by,
                )
            )
            session.execute(
                data_products.update()
                .where(data_products.c.product_id == product_id)
                .values(
                    status=DataProductStatus.PUBLISHED.value,
                    latest_published_version=version,
                    updated_at=now,
                )
            )
            session.commit()
            definition = DataProductDefinition.model_validate(row["draft_definition"])
        return DataProductVersion(
            product_id=product_id,
            definition=definition,
            version=version,
            status=DataProductStatus.PUBLISHED,
            change_note=request.change_note,
            published_at=now,
            published_by=request.published_by,
        )

    def get(self, product_id: str, version: int | None = None) -> DataProductVersion:
        with Session(self.engine) as session:
            selected = version
            if selected is None:
                selected = session.execute(
                    data_products.select()
                    .with_only_columns(data_products.c.latest_published_version)
                    .where(data_products.c.product_id == product_id)
                ).scalar_one_or_none()
            if selected is None:
                raise NotFoundError(
                    "data_product_not_published",
                    f"Data product {product_id} is not published",
                )
            row = (
                session.execute(
                    data_product_versions.select().where(
                        (data_product_versions.c.product_id == product_id)
                        & (data_product_versions.c.version == selected)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "data_product_version_not_found",
                f"Data product {product_id} version {selected} not found",
            )
        return DataProductVersion.model_validate(
            {
                "product_id": row["product_id"],
                "definition": row["definition"],
                "version": row["version"],
                "status": DataProductStatus.PUBLISHED,
                "change_note": row["change_note"],
                "published_at": row["published_at"],
                "published_by": row["published_by"],
            }
        )

    def list_latest(self) -> list[DataProductVersion]:
        with Session(self.engine) as session:
            ids = [
                str(row[0])
                for row in session.execute(
                    data_products.select()
                    .with_only_columns(data_products.c.product_id)
                    .where(data_products.c.latest_published_version.is_not(None))
                ).all()
            ]
        return [self.get(product_id) for product_id in ids]


RobotExecutor = Callable[[RobotDefinition, Principal | None], dict[str, object]]


class RobotService:
    """Store robots and execute their capability through an injected runtime."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def create(
        self,
        request: RobotCreateRequest,
        *,
        owner: str | None,
    ) -> Robot:
        robot_id = request.robot_id or f"robot_{uuid4().hex[:10]}"
        now = utc_now()
        robot = Robot(
            robot_id=robot_id,
            definition=request.definition,
            owner=owner,
            created_at=now,
        )
        try:
            with Session(self.engine) as session:
                session.execute(
                    robots.insert().values(
                        robot_id=robot.robot_id,
                        definition=robot.definition.model_dump(mode="json"),
                        owner=robot.owner,
                        created_at=robot.created_at,
                        last_run_at=None,
                    )
                )
                session.commit()
        except Exception as exc:
            raise ConflictError(
                "robot_already_exists", f"Robot {robot_id} already exists"
            ) from exc
        return robot

    def get(self, robot_id: str) -> Robot:
        with Session(self.engine) as session:
            row = (
                session.execute(robots.select().where(robots.c.robot_id == robot_id))
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError("robot_not_found", f"Robot {robot_id} not found")
        return Robot.model_validate(
            {
                "robot_id": row["robot_id"],
                "definition": row["definition"],
                "owner": row["owner"],
                "created_at": row["created_at"],
                "last_run_at": row["last_run_at"],
            }
        )

    def set_dashboard_visibility(self, robot_id: str, visible: bool) -> Robot:
        robot = self.get(robot_id)
        definition = robot.definition.model_copy(
            update={"visible_on_dashboard": visible}
        )
        with Session(self.engine) as session:
            session.execute(
                robots.update()
                .where(robots.c.robot_id == robot_id)
                .values(definition=definition.model_dump(mode="json"))
            )
            session.commit()
        return self.get(robot_id)

    def list(self, *, owner: str | None = None) -> list[Robot]:
        query = robots.select().order_by(robots.c.created_at.desc())
        if owner is not None:
            query = query.where(robots.c.owner == owner)
        with Session(self.engine) as session:
            rows = session.execute(query).mappings().all()
        return [self.get(str(row["robot_id"])) for row in rows]

    def run(
        self,
        robot_id: str,
        executor: RobotExecutor,
        *,
        principal: Principal | None,
        now: datetime | None = None,
    ) -> RobotRun:
        robot = self.get(robot_id)
        started_at = now or utc_now()
        try:
            result = executor(robot.definition, principal)
            status = RobotRunStatus.SUCCEEDED
            error = None
        except Exception as exc:
            result = None
            status = RobotRunStatus.FAILED
            error = str(exc)
        completed_at = started_at if now is not None else utc_now()
        run = RobotRun(
            run_id=str(uuid4()),
            robot_id=robot_id,
            status=status,
            result=result,
            error=error,
            started_at=started_at,
            completed_at=completed_at,
        )
        with Session(self.engine) as session:
            session.execute(
                robot_runs.insert().values(
                    run_id=run.run_id,
                    robot_id=run.robot_id,
                    status=run.status.value,
                    result=run.result,
                    error=run.error,
                    started_at=run.started_at,
                    completed_at=run.completed_at,
                )
            )
            session.execute(
                robots.update()
                .where(robots.c.robot_id == robot_id)
                .values(last_run_at=completed_at)
            )
            session.commit()
        return run

    def list_runs(
        self,
        robot_id: str | None = None,
    ) -> builtins.list[RobotRun]:
        query = robot_runs.select().order_by(robot_runs.c.started_at.desc())
        if robot_id is not None:
            query = query.where(robot_runs.c.robot_id == robot_id)
        with Session(self.engine) as session:
            rows = session.execute(query).mappings().all()
        return [
            RobotRun.model_validate(
                {
                    "run_id": row["run_id"],
                    "robot_id": row["robot_id"],
                    "status": row["status"],
                    "result": row["result"],
                    "error": row["error"],
                    "started_at": row["started_at"],
                    "completed_at": row["completed_at"],
                }
            )
            for row in rows
        ]

    def run_due(
        self,
        executor: RobotExecutor,
        *,
        now: datetime | None = None,
    ) -> builtins.list[RobotRun]:
        current = now or utc_now()
        runs: list[RobotRun] = []
        for robot in self.list():
            interval = robot.definition.interval_minutes
            if not robot.definition.enabled or interval is None:
                continue
            if robot.last_run_at is not None:
                last_run = robot.last_run_at
                if last_run.tzinfo is None:
                    last_run = last_run.replace(tzinfo=timezone.utc)
                if current < last_run + timedelta(minutes=interval):
                    continue
            runs.append(
                self.run(
                    robot.robot_id,
                    executor,
                    principal=Principal(user_id=robot.owner or "robot"),
                    now=current,
                )
            )
        return runs
