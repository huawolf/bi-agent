"""Read-only analytical database execution adapters."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Any, Protocol
from urllib.parse import parse_qs, quote, quote_plus, unquote, urlsplit
from uuid import UUID

import duckdb
from bi_contracts import CompiledQuery, QueryExecutionError, ResultColumn
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


@dataclass(frozen=True)
class ExecutionResult:
    columns: list[ResultColumn]
    rows: list[dict[str, object]]
    duration_ms: int


class QueryExecutor(Protocol):
    """Execute one controlled read-only query."""

    def execute(self, compiled: CompiledQuery) -> ExecutionResult: ...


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


class PostgresExecutor:
    """Execute queries in a read-only PostgreSQL transaction."""

    def __init__(
        self,
        database_url: str,
        *,
        query_timeout_seconds: float = 30.0,
        connect_timeout_seconds: float = 10.0,
    ) -> None:
        if not database_url.strip():
            raise ValueError("PostgreSQL database URL must not be empty")
        self.database_url = database_url
        self.query_timeout_seconds = _positive_timeout(query_timeout_seconds)
        self.connect_timeout_seconds = _positive_timeout(connect_timeout_seconds)
        self.source_snapshot = f"postgres:{_postgres_database_name(database_url)}"

    def execute(self, compiled: CompiledQuery) -> ExecutionResult:
        started = perf_counter()
        try:
            psycopg = import_module("psycopg")
            with psycopg.connect(
                self.database_url,
                connect_timeout=max(1, int(self.connect_timeout_seconds)),
            ) as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION READ ONLY")
                    timeout_ms = max(1, int(self.query_timeout_seconds * 1000))
                    cursor.execute(f"SET LOCAL statement_timeout = {timeout_ms}")
                    if compiled.parameters:
                        cursor.execute(compiled.sql, compiled.parameters)
                    else:
                        cursor.execute(compiled.sql)
                    description = cursor.description or []
                    raw_rows = cursor.fetchall()
        except Exception as exc:
            message = _redact_database_error(str(exc), self.database_url)
            raise QueryExecutionError(f"PostgreSQL query failed: {message}") from exc
        columns = [
            ResultColumn(
                name=str(item[0]),
                data_type=_postgres_type_name(int(item[1])),
            )
            for item in description
        ]
        return _build_execution_result(columns, raw_rows, started)


class ClickHouseExecutor:
    """Execute queries through clickhouse-connect with read-only settings."""

    def __init__(
        self,
        dsn: str,
        *,
        query_timeout_seconds: float = 30.0,
        connect_timeout_seconds: float = 10.0,
    ) -> None:
        connection = _parse_clickhouse_dsn(dsn)
        self._host = connection.host
        self._port = connection.port
        self._username = connection.username
        self._password = connection.password
        self._database = connection.database
        self._secure = connection.secure
        self._verify = connection.verify
        self.query_timeout_seconds = _positive_timeout(query_timeout_seconds)
        self.connect_timeout_seconds = _positive_timeout(connect_timeout_seconds)
        self.source_snapshot = f"clickhouse:{connection.database}"
        self._client: Any | None = None
        self._client_lock = Lock()

    def execute(self, compiled: CompiledQuery) -> ExecutionResult:
        started = perf_counter()
        try:
            client = self._get_client()
            parameters = compiled.parameters or None
            result = client.query(
                compiled.sql,
                parameters=parameters,
                settings={
                    "readonly": 1,
                    "max_execution_time": max(
                        1,
                        int(self.query_timeout_seconds),
                    ),
                },
            )
            raw_rows = result.result_rows
            columns = [
                ResultColumn(name=str(name), data_type=str(data_type))
                for name, data_type in zip(
                    result.column_names,
                    result.column_types,
                    strict=True,
                )
            ]
        except Exception as exc:
            message = str(exc)
            if self._password:
                message = message.replace(self._password, "***")
            raise QueryExecutionError(f"ClickHouse query failed: {message}") from exc
        return _build_execution_result(columns, raw_rows, started)

    def close(self) -> None:
        with self._client_lock:
            client = self._client
            self._client = None
        if client is not None:
            client.close()

    def _get_client(self) -> Any:
        with self._client_lock:
            if self._client is None:
                clickhouse_connect = import_module("clickhouse_connect")
                self._client = clickhouse_connect.get_client(
                    host=self._host,
                    port=self._port,
                    username=self._username,
                    password=self._password,
                    database=self._database,
                    secure=self._secure,
                    verify=self._verify,
                    connect_timeout=max(1, int(self.connect_timeout_seconds)),
                )
            return self._client


@dataclass(frozen=True)
class _ClickHouseConnection:
    host: str
    port: int
    username: str
    password: str
    database: str
    secure: bool
    verify: bool


def _parse_clickhouse_dsn(dsn: str) -> _ClickHouseConnection:
    parsed = urlsplit(dsn)
    if parsed.scheme not in {"clickhouse", "http", "https"}:
        raise ValueError(
            "ClickHouse DSN must use the clickhouse, http, or https scheme"
        )
    if parsed.hostname is None:
        raise ValueError("ClickHouse DSN must include a host")
    query = parse_qs(parsed.query)
    secure = parsed.scheme == "https" or _query_bool(query, "secure", False)
    verify = _query_bool(query, "verify", True)
    port = parsed.port if parsed.port is not None else (8443 if secure else 8123)
    database = unquote(parsed.path.lstrip("/")) or "default"
    return _ClickHouseConnection(
        host=parsed.hostname,
        port=port,
        username=unquote(parsed.username or "default"),
        password=unquote(parsed.password or ""),
        database=database,
        secure=secure,
        verify=verify,
    )


def _query_bool(
    query: Mapping[str, list[str]],
    key: str,
    default: bool,
) -> bool:
    values = query.get(key)
    if not values:
        return default
    return values[-1].strip().lower() in {"1", "true", "yes", "on"}


def _postgres_database_name(database_url: str) -> str:
    try:
        database = make_url(database_url).database
    except ArgumentError:
        return "database"
    return database or "database"


def _redact_database_error(message: str, database_url: str) -> str:
    try:
        parsed = make_url(database_url)
    except ArgumentError:
        return message.replace(database_url, "postgres:<configured>")
    redacted = message.replace(
        database_url,
        parsed.render_as_string(hide_password=True),
    )
    if parsed.password:
        for secret in {
            parsed.password,
            quote(parsed.password, safe=""),
            quote_plus(parsed.password),
        }:
            redacted = redacted.replace(secret, "***")
    return redacted


def _postgres_type_name(type_code: int) -> str:
    known_types = {
        16: "boolean",
        18: "char",
        19: "name",
        20: "bigint",
        21: "smallint",
        23: "integer",
        25: "text",
        700: "real",
        701: "double precision",
        1043: "character varying",
        1082: "date",
        1083: "time without time zone",
        1114: "timestamp without time zone",
        1184: "timestamp with time zone",
        1700: "numeric",
        2950: "uuid",
        3802: "jsonb",
    }
    return known_types.get(type_code, f"postgresql_type_{type_code}")


def _positive_timeout(value: float) -> float:
    timeout = float(value)
    if timeout <= 0:
        raise ValueError("Database timeout must be greater than zero")
    return timeout


def _build_execution_result(
    columns: Sequence[ResultColumn],
    raw_rows: Sequence[Sequence[object]],
    started: float,
) -> ExecutionResult:
    names = [column.name for column in columns]
    rows = [
        {name: _json_safe(value) for name, value in zip(names, raw_row, strict=True)}
        for raw_row in raw_rows
    ]
    return ExecutionResult(
        columns=list(columns),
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
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return str(value)
