"""DuckDB execution adapter used by the first vertical slice."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import UUID

import duckdb
from bi_contracts import CompiledQuery, QueryExecutionError, ResultColumn


@dataclass(frozen=True)
class ExecutionResult:
    columns: list[ResultColumn]
    rows: list[dict[str, object]]
    duration_ms: int


class DuckDBExecutor:
    """Execute guarded SQL through a read-only DuckDB connection."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)

    def execute(self, compiled: CompiledQuery) -> ExecutionResult:
        if not self.database_path.exists():
            raise QueryExecutionError(
                f"DuckDB database does not exist: {self.database_path}"
            )
        started = perf_counter()
        try:
            with duckdb.connect(str(self.database_path), read_only=True) as connection:
                cursor = connection.execute(compiled.sql)
                description = cursor.description or []
                raw_rows = cursor.fetchall()
        except Exception as exc:  # DuckDB exposes backend-specific exception types.
            raise QueryExecutionError(f"DuckDB query failed: {exc}") from exc
        columns = [
            ResultColumn(name=str(item[0]), data_type=str(item[1]))
            for item in description
        ]
        names = [column.name for column in columns]
        rows = [
            {
                name: _json_safe(value)
                for name, value in zip(names, raw_row, strict=True)
            }
            for raw_row in raw_rows
        ]
        return ExecutionResult(
            columns=columns,
            rows=rows,
            duration_ms=max(0, int((perf_counter() - started) * 1000)),
        )


def _json_safe(value: Any) -> object:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return round(value, 10)
    if isinstance(value, Decimal):
        return round(float(value), 10)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return str(value)
