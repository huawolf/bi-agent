"""Versioned warehouse transformations and materialization runs."""

from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import duckdb
from bi_contracts import (
    BiAgentError,
    MaterializationRun,
    MaterializationStatus,
    NotFoundError,
    TransformationModel,
    TransformationModelCreateRequest,
)
from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlglot import exp, parse
from sqlglot.errors import ParseError

from bi_catalog.service import CatalogService

metadata = MetaData()

transformation_models = Table(
    "transformation_models",
    metadata,
    Column("transformation_id", String(128), primary_key=True),
    Column("data_source_id", String(128), nullable=False),
    Column("name", String(256), nullable=False),
    Column("description", Text, nullable=False),
    Column("sql_text", Text, nullable=False),
    Column("input_tables", JSON, nullable=False),
    Column("output_table", String(128), nullable=False),
    Column("schedule", String(128)),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
materialization_runs = Table(
    "materialization_runs",
    metadata,
    Column("run_id", String(36), primary_key=True),
    Column("transformation_id", String(128), nullable=False),
    Column("status", String(32), nullable=False),
    Column("rows_written", Integer),
    Column("duration_ms", Integer, nullable=False),
    Column("error", Text),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("completed_at", DateTime(timezone=True), nullable=False),
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class WarehouseService:
    """Define SQL transformations and materialize them into the DuckDB dataset."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._catalog = CatalogService(engine)
        metadata.create_all(engine)

    def create_model(
        self,
        request: TransformationModelCreateRequest,
    ) -> TransformationModel:
        self._catalog.get_data_source(request.data_source_id)
        input_tables = _input_tables(request.sql_text)
        transformation_id = request.transformation_id or f"transform_{uuid4().hex[:10]}"
        created_at = utc_now()
        model = TransformationModel(
            transformation_id=transformation_id,
            data_source_id=request.data_source_id,
            name=request.name,
            description=request.description,
            sql_text=request.sql_text,
            input_tables=input_tables,
            output_table=request.output_table,
            schedule=request.schedule,
            created_at=created_at,
        )
        try:
            with Session(self.engine) as session:
                session.execute(
                    transformation_models.insert().values(
                        transformation_id=model.transformation_id,
                        data_source_id=model.data_source_id,
                        name=model.name,
                        description=model.description,
                        sql_text=model.sql_text,
                        input_tables=model.input_tables,
                        output_table=model.output_table,
                        schedule=model.schedule,
                        created_at=model.created_at,
                    )
                )
                session.commit()
        except Exception as exc:
            raise BiAgentError(
                "transformation_already_exists",
                f"Transformation {transformation_id} already exists",
                status_code=409,
            ) from exc
        return model

    def list_models(self) -> list[TransformationModel]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    transformation_models.select().order_by(
                        transformation_models.c.created_at.desc()
                    )
                )
                .mappings()
                .all()
            )
        return [
            TransformationModel.model_validate(
                {
                    "transformation_id": row["transformation_id"],
                    "data_source_id": row["data_source_id"],
                    "name": row["name"],
                    "description": row["description"],
                    "sql_text": row["sql_text"],
                    "input_tables": row["input_tables"],
                    "output_table": row["output_table"],
                    "schedule": row["schedule"],
                    "created_at": row["created_at"],
                }
            )
            for row in rows
        ]

    def get_model(self, transformation_id: str) -> TransformationModel:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    transformation_models.select().where(
                        transformation_models.c.transformation_id == transformation_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "transformation_not_found",
                f"Transformation {transformation_id} not found",
            )
        return TransformationModel.model_validate(
            {
                "transformation_id": row["transformation_id"],
                "data_source_id": row["data_source_id"],
                "name": row["name"],
                "description": row["description"],
                "sql_text": row["sql_text"],
                "input_tables": row["input_tables"],
                "output_table": row["output_table"],
                "schedule": row["schedule"],
                "created_at": row["created_at"],
            }
        )

    def run(self, transformation_id: str) -> MaterializationRun:
        model = self.get_model(transformation_id)
        _input_tables(model.sql_text)
        source = self._catalog.get_data_source(model.data_source_id)
        database_path = Path(source.connection_ref)
        started_at = utc_now()
        started = perf_counter()
        run_id = str(uuid4())
        try:
            with duckdb.connect(str(database_path)) as connection:
                connection.execute(
                    f'CREATE OR REPLACE TABLE "{model.output_table}" AS '
                    f"{model.sql_text}"
                )
                row_count = connection.execute(
                    f'SELECT COUNT(*) FROM "{model.output_table}"'
                ).fetchone()
            rows_written = int(row_count[0]) if row_count is not None else 0
            status = MaterializationStatus.SUCCEEDED
            error = None
        except Exception as exc:
            rows_written = None
            status = MaterializationStatus.FAILED
            error = str(exc)
        completed_at = utc_now()
        duration_ms = max(0, int((perf_counter() - started) * 1000))
        run = MaterializationRun(
            run_id=run_id,
            transformation_id=transformation_id,
            status=status,
            rows_written=rows_written,
            duration_ms=duration_ms,
            error=error,
            started_at=started_at,
            completed_at=completed_at,
        )
        with Session(self.engine) as session:
            session.execute(
                materialization_runs.insert().values(
                    run_id=run.run_id,
                    transformation_id=run.transformation_id,
                    status=run.status.value,
                    rows_written=run.rows_written,
                    duration_ms=run.duration_ms,
                    error=run.error,
                    started_at=run.started_at,
                    completed_at=run.completed_at,
                )
            )
            session.commit()
        if status is MaterializationStatus.FAILED:
            raise BiAgentError(
                "materialization_failed",
                error or "Materialization failed",
                status_code=500,
            )
        return run

    def list_runs(
        self, transformation_id: str | None = None
    ) -> list[MaterializationRun]:
        query = materialization_runs.select().order_by(
            materialization_runs.c.started_at.desc()
        )
        if transformation_id is not None:
            query = query.where(
                materialization_runs.c.transformation_id == transformation_id
            )
        with Session(self.engine) as session:
            rows = session.execute(query).mappings().all()
        return [
            MaterializationRun.model_validate(
                {
                    "run_id": row["run_id"],
                    "transformation_id": row["transformation_id"],
                    "status": row["status"],
                    "rows_written": row["rows_written"],
                    "duration_ms": row["duration_ms"],
                    "error": row["error"],
                    "started_at": row["started_at"],
                    "completed_at": row["completed_at"],
                }
            )
            for row in rows
        ]


def _input_tables(sql_text: str) -> list[str]:
    try:
        statements = parse(sql_text, read="duckdb")
    except ParseError as exc:
        raise BiAgentError(
            "transformation_sql_invalid",
            "Transformation SQL could not be parsed",
        ) from exc
    if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union)):
        raise BiAgentError(
            "transformation_select_required",
            "Transformation SQL must contain one SELECT statement",
        )
    return sorted(
        {table.name for table in statements[0].find_all(exp.Table) if table.name}
    )
