"""Persistent query-run evidence."""

from collections.abc import Mapping
from typing import Any

from bi_contracts import NotFoundError, QueryRun
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    insert,
    select,
)
from sqlalchemy.engine import Engine

metadata = MetaData()

query_runs = Table(
    "query_runs",
    metadata,
    Column("query_run_id", String(36), primary_key=True),
    Column("status", String(32), nullable=False),
    Column("requested_by", String(128)),
    Column("spec", JSON, nullable=False),
    Column("compiled_query", JSON),
    Column("row_count", Integer),
    Column("truncated", Integer, nullable=False),
    Column("duration_ms", Integer, nullable=False),
    Column("error_code", String(128)),
    Column("error_message", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


class QueryRunStore:
    """Store query-run metadata and evidence separately from result payloads."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def save(self, run: QueryRun) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                insert(query_runs).values(
                    query_run_id=run.query_run_id,
                    status=run.status.value,
                    requested_by=run.requested_by,
                    spec=run.spec.model_dump(mode="json"),
                    compiled_query=(
                        run.compiled_query.model_dump(mode="json")
                        if run.compiled_query is not None
                        else None
                    ),
                    row_count=run.row_count,
                    truncated=int(run.truncated),
                    duration_ms=run.duration_ms,
                    error_code=run.error_code,
                    error_message=run.error_message,
                    created_at=run.created_at,
                )
            )

    def get(self, query_run_id: str) -> QueryRun:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(query_runs).where(query_runs.c.query_run_id == query_run_id)
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "query_run_not_found", f"Query run {query_run_id} not found"
            )
        payload: Mapping[str, Any] = {
            "query_run_id": row["query_run_id"],
            "status": row["status"],
            "requested_by": row["requested_by"],
            "spec": row["spec"],
            "compiled_query": row["compiled_query"],
            "row_count": row["row_count"],
            "truncated": bool(row["truncated"]),
            "duration_ms": row["duration_ms"],
            "error_code": row["error_code"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
        }
        return QueryRun.model_validate(payload)
