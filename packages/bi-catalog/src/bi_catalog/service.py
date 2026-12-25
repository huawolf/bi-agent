"""SQLAlchemy catalog store with DuckDB metadata synchronization."""

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
from bi_contracts import (
    BiAgentError,
    CatalogColumn,
    CatalogSnapshot,
    CatalogTable,
    DataSource,
    DataSourceKind,
    NotFoundError,
)
from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

data_sources = Table(
    "data_sources",
    metadata,
    Column("data_source_id", String(128), primary_key=True),
    Column("name", String(256), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("connection_ref", Text, nullable=False),
    Column("snapshot_version", Integer),
    Column("last_sync_at", DateTime(timezone=True)),
)
catalog_snapshots = Table(
    "catalog_snapshots",
    metadata,
    Column("data_source_id", String(128), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("captured_at", DateTime(timezone=True), nullable=False),
    Column("tables", JSON, nullable=False),
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CatalogService:
    """Register local data sources and capture versioned metadata snapshots."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def register_duckdb(
        self,
        data_source_id: str,
        name: str,
        database_path: str | Path,
    ) -> DataSource:
        connection_ref = str(Path(database_path).resolve())
        with Session(self.engine) as session:
            row = (
                session.execute(
                    data_sources.select().where(
                        data_sources.c.data_source_id == data_source_id
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                session.execute(
                    data_sources.insert().values(
                        data_source_id=data_source_id,
                        name=name,
                        kind=DataSourceKind.DUCKDB.value,
                        connection_ref=connection_ref,
                    )
                )
            else:
                session.execute(
                    data_sources.update()
                    .where(data_sources.c.data_source_id == data_source_id)
                    .values(name=name, connection_ref=connection_ref)
                )
            session.commit()
        return self.get_data_source(data_source_id)

    def list_data_sources(self) -> list[DataSource]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    data_sources.select().order_by(data_sources.c.data_source_id)
                )
                .mappings()
                .all()
            )
        return [_data_source_from_row(dict(row)) for row in rows]

    def get_data_source(self, data_source_id: str) -> DataSource:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    data_sources.select().where(
                        data_sources.c.data_source_id == data_source_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "data_source_not_found",
                f"Data source {data_source_id} not found",
            )
        return _data_source_from_row(dict(row))

    def sync(self, data_source_id: str) -> CatalogSnapshot:
        source = self.get_data_source(data_source_id)
        if source.kind is not DataSourceKind.DUCKDB:
            raise BiAgentError(
                "catalog_sync_unsupported",
                f"Catalog sync is not supported for {source.kind.value}",
                status_code=422,
            )
        tables = _read_duckdb_tables(Path(source.connection_ref))
        captured_at = utc_now()
        with Session(self.engine) as session:
            current = (
                session.execute(
                    data_sources.select().where(
                        data_sources.c.data_source_id == data_source_id
                    )
                )
                .mappings()
                .one()
            )
            version = int(current["snapshot_version"] or 0) + 1
            session.execute(
                catalog_snapshots.insert().values(
                    data_source_id=data_source_id,
                    version=version,
                    captured_at=captured_at,
                    tables=[table.model_dump(mode="json") for table in tables],
                )
            )
            session.execute(
                data_sources.update()
                .where(data_sources.c.data_source_id == data_source_id)
                .values(snapshot_version=version, last_sync_at=captured_at)
            )
            session.commit()
        return CatalogSnapshot(
            data_source_id=data_source_id,
            version=version,
            captured_at=captured_at,
            tables=tables,
        )

    def get_snapshot(
        self,
        data_source_id: str,
        version: int | None = None,
    ) -> CatalogSnapshot:
        self.get_data_source(data_source_id)
        with Session(self.engine) as session:
            selected = version
            if selected is None:
                selected = session.execute(
                    data_sources.select()
                    .with_only_columns(data_sources.c.snapshot_version)
                    .where(data_sources.c.data_source_id == data_source_id)
                ).scalar_one_or_none()
            if selected is None:
                raise NotFoundError(
                    "catalog_snapshot_not_found",
                    f"Data source {data_source_id} has not been synchronized",
                )
            row = (
                session.execute(
                    catalog_snapshots.select().where(
                        (catalog_snapshots.c.data_source_id == data_source_id)
                        & (catalog_snapshots.c.version == selected)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "catalog_snapshot_not_found",
                f"Catalog snapshot {data_source_id}@{selected} not found",
            )
        return CatalogSnapshot.model_validate(
            {
                "data_source_id": row["data_source_id"],
                "version": row["version"],
                "captured_at": row["captured_at"],
                "tables": row["tables"],
            }
        )


def _data_source_from_row(row: Mapping[str, Any]) -> DataSource:
    return DataSource.model_validate(
        {
            "data_source_id": row["data_source_id"],
            "name": row["name"],
            "kind": row["kind"],
            "connection_ref": row["connection_ref"],
            "snapshot_version": row["snapshot_version"],
            "last_sync_at": row["last_sync_at"],
        }
    )


def _read_duckdb_tables(database_path: Path) -> list[CatalogTable]:
    if not database_path.exists():
        raise BiAgentError(
            "data_source_unavailable",
            f"DuckDB database does not exist: {database_path}",
            status_code=503,
        )
    query = """
        SELECT
            c.table_schema,
            c.table_name,
            c.column_name,
            c.data_type,
            c.is_nullable,
            c.ordinal_position
        FROM information_schema.columns AS c
        INNER JOIN information_schema.tables AS t
            ON c.table_schema = t.table_schema
            AND c.table_name = t.table_name
        WHERE t.table_type = 'BASE TABLE'
          AND c.table_schema NOT IN ('information_schema', 'pg_catalog')
        ORDER BY c.table_schema, c.table_name, c.ordinal_position
    """
    try:
        with duckdb.connect(str(database_path), read_only=True) as connection:
            rows = connection.execute(query).fetchall()
    except Exception as exc:
        raise BiAgentError(
            "catalog_sync_failed",
            f"Failed to read DuckDB catalog: {exc}",
            status_code=503,
        ) from exc

    grouped: dict[tuple[str, str], list[CatalogColumn]] = {}
    for row in rows:
        schema_name, table_name = str(row[0]), str(row[1])
        grouped.setdefault((schema_name, table_name), []).append(
            CatalogColumn(
                name=str(row[2]),
                data_type=str(row[3]),
                nullable=str(row[4]).upper() == "YES",
                ordinal_position=int(row[5]),
            )
        )
    return [
        CatalogTable(
            schema_name=schema_name,
            table_name=table_name,
            columns=columns,
        )
        for (schema_name, table_name), columns in grouped.items()
    ]
