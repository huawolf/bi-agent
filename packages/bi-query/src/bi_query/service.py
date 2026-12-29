"""Execute compiled semantic queries and persist complete query evidence."""

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from time import perf_counter
from typing import Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo

from bi_contracts import (
    BiAgentError,
    CompiledQuery,
    Principal,
    QueryAccessDecision,
    QueryMode,
    QueryRun,
    QueryRunStatus,
    QuerySpec,
    ResultSet,
    TimeGrain,
)
from bi_semantic import SemanticCompiler

from bi_query.executor import QueryExecutor
from bi_query.guard import SqlGuard
from bi_query.storage import QueryRunStore


class QueryPolicyController(Protocol):
    def evaluate(
        self,
        spec: QuerySpec,
        principal: Principal,
    ) -> QueryAccessDecision: ...


class QueryService:
    """Coordinate compilation, guarding, execution, and audit in one entry point."""

    def __init__(
        self,
        compiler: SemanticCompiler,
        executor: QueryExecutor,
        store: QueryRunStore,
        guard: SqlGuard | None = None,
        source_snapshot: str | None = None,
        policy_controller: QueryPolicyController | None = None,
    ) -> None:
        self._compiler = compiler
        self._executor = executor
        self._store = store
        self._guard = guard or SqlGuard()
        self._source_snapshot = source_snapshot or _source_snapshot(executor)
        self._policy_controller = policy_controller

    def close(self) -> None:
        """Release an execution adapter's pooled network resources."""

        close = getattr(self._executor, "close", None)
        if callable(close):
            close()

    def get_run(self, query_run_id: str) -> QueryRun:
        """Return the persisted audit record for one controlled query."""

        return self._store.get(query_run_id)

    def validate(
        self,
        spec: QuerySpec,
        principal: Principal,
    ) -> None:
        """Apply current access and compilation rules without executing SQL."""

        effective_spec = spec
        if self._policy_controller is not None:
            effective_spec = self._policy_controller.evaluate(
                spec, principal
            ).effective_spec
        compiled = self._compiler.compile(effective_spec)
        self._guard.validate(compiled, effective_spec.limit)

    def execute(
        self,
        spec: QuerySpec,
        requested_by: str | None = None,
        principal: Principal | None = None,
    ) -> ResultSet:
        query_run_id = str(uuid4())
        created_at = datetime.now(timezone.utc)
        total_started = perf_counter()
        compiled: CompiledQuery | None = None
        effective_spec = spec
        decision: QueryAccessDecision | None = None
        try:
            if self._policy_controller is not None and principal is not None:
                decision = self._policy_controller.evaluate(spec, principal)
                effective_spec = decision.effective_spec
            compiled = self._compiler.compile(effective_spec)
            if decision is not None:
                compiled = compiled.model_copy(
                    update={"applied_policies": decision.applied_policy_ids}
                )
            self._guard.validate(compiled, effective_spec.limit)
            execution = self._executor.execute(compiled)
        except BiAgentError as exc:
            duration_ms = max(0, int((perf_counter() - total_started) * 1000))
            self._store.save(
                QueryRun(
                    query_run_id=query_run_id,
                    status=QueryRunStatus.FAILED,
                    requested_by=requested_by,
                    spec=spec,
                    compiled_query=compiled,
                    duration_ms=duration_ms,
                    error_code=exc.code,
                    error_message=exc.message,
                    created_at=created_at,
                )
            )
            raise

        truncated = len(execution.rows) > effective_spec.limit
        rows = execution.rows[: effective_spec.limit]
        if decision is not None and decision.masked_fields:
            rows = [
                {
                    key: decision.masked_fields.get(key, value)
                    for key, value in row.items()
                }
                for row in rows
            ]
        rows, trend_warnings = _backfill_trend(
            rows,
            effective_spec,
            [column.name for column in execution.columns],
        )
        total_duration = max(0, int((perf_counter() - total_started) * 1000))
        self._store.save(
            QueryRun(
                query_run_id=query_run_id,
                status=QueryRunStatus.SUCCEEDED,
                requested_by=requested_by,
                spec=effective_spec,
                compiled_query=compiled,
                row_count=len(rows),
                truncated=truncated,
                duration_ms=total_duration,
                created_at=created_at,
            )
        )
        warnings = list(compiled.warnings)
        warnings.extend(trend_warnings)
        if truncated:
            warnings.append(
                f"Result was truncated to the requested limit of {spec.limit} rows"
            )
        if decision is not None and decision.masked_fields:
            warnings.append(
                "Masked fields: " + ", ".join(sorted(decision.masked_fields))
            )
        return ResultSet(
            query_run_id=query_run_id,
            columns=execution.columns,
            rows=rows,
            total_rows=None if truncated else len(rows),
            truncated=truncated,
            metric_versions=compiled.applied_metric_versions,
            time_range=effective_spec.time_range,
            source_snapshot=self._source_snapshot,
            execution_time_ms=execution.duration_ms,
            warnings=warnings,
        )


def _source_snapshot(executor: QueryExecutor) -> str:
    database_path = getattr(executor, "database_path", None)
    if isinstance(database_path, (str, Path)):
        return Path(database_path).name
    snapshot = getattr(executor, "source_snapshot", None)
    if isinstance(snapshot, str) and snapshot:
        return snapshot
    return executor.__class__.__name__


def _backfill_trend(
    rows: list[dict[str, object]],
    spec: QuerySpec,
    column_names: list[str],
) -> tuple[list[dict[str, object]], list[str]]:
    """Materialize absent time buckets without inventing metric values."""

    if spec.query_mode is not QueryMode.TREND or spec.time_range is None or not rows:
        return rows, []
    time_selection = next(
        (item for item in spec.dimensions if item.grain is not None),
        None,
    )
    if time_selection is None or time_selection.grain is None:
        return rows, []
    grain = time_selection.grain

    time_field = time_selection.output_name
    other_fields = [
        item.output_name for item in spec.dimensions if item.output_name != time_field
    ]
    buckets = _trend_bucket_values(
        spec,
        grain,
        rows[0].get(time_field),
    )
    if not buckets:
        return rows, []

    combinations: list[tuple[object, ...]] = []
    seen_combinations: set[tuple[object, ...]] = set()
    for row in rows:
        combination = tuple(row.get(field) for field in other_fields)
        if combination in seen_combinations:
            continue
        seen_combinations.add(combination)
        combinations.append(combination)
    if not combinations and other_fields:
        return rows, []
    if not combinations:
        combinations = [()]

    existing: dict[tuple[object, ...], dict[str, object]] = {}
    for row in rows:
        bucket_date = _row_date(row.get(time_field))
        if bucket_date is None:
            continue
        bucket_date = _bucket_start(bucket_date, grain)
        key = (*tuple(row.get(field) for field in other_fields), bucket_date)
        existing[key] = row

    value_fields = [
        name for name in column_names if name not in {time_field, *other_fields}
    ]
    filled: list[dict[str, object]] = []
    missing: list[str] = []
    for combination in combinations:
        for bucket, bucket_date in buckets:
            key = (*combination, bucket_date)
            existing_row = existing.get(key)
            if existing_row is not None:
                filled.append(existing_row)
                continue
            filled_row: dict[str, object] = {
                time_field: bucket,
                **dict(zip(other_fields, combination, strict=True)),
            }
            filled_row.update({field: None for field in value_fields})
            filled.append(filled_row)
            missing.append(bucket_date.isoformat())
    if not missing:
        return rows, []
    unique_missing = list(dict.fromkeys(missing))
    return filled, [
        "已补齐趋势中缺失的时间桶并标记为空值：" + "、".join(unique_missing) + "。"
    ]


def _trend_bucket_values(
    spec: QuerySpec,
    grain: TimeGrain,
    sample: object,
) -> list[tuple[str, date]]:
    assert spec.time_range is not None
    zone = ZoneInfo(spec.time_range.timezone)
    start = spec.time_range.start.astimezone(zone).date()
    end = spec.time_range.end.astimezone(zone).date()
    if start >= end:
        return []
    cursor = _bucket_start(start, grain)
    use_datetime = isinstance(sample, str) and "T" in sample
    result: list[tuple[str, date]] = []
    while cursor < end:
        value = (
            datetime.combine(cursor, time.min, tzinfo=zone).isoformat()
            if use_datetime
            else cursor.isoformat()
        )
        result.append((value, cursor))
        cursor = _next_bucket(cursor, grain)
    return result


def _bucket_start(day: date, grain: TimeGrain) -> date:
    if grain is TimeGrain.DAY:
        return day
    if grain is TimeGrain.WEEK:
        return day - timedelta(days=day.weekday())
    if grain is TimeGrain.MONTH:
        return day.replace(day=1)
    if grain is TimeGrain.QUARTER:
        month = ((day.month - 1) // 3) * 3 + 1
        return date(day.year, month, 1)
    return date(day.year, 1, 1)


def _next_bucket(day: date, grain: TimeGrain) -> date:
    if grain is TimeGrain.DAY:
        return day + timedelta(days=1)
    if grain is TimeGrain.WEEK:
        return day + timedelta(days=7)
    if grain is TimeGrain.MONTH:
        month_index = day.year * 12 + day.month
        year, month_zero = divmod(month_index, 12)
        return date(year, month_zero + 1, 1)
    if grain is TimeGrain.QUARTER:
        month_index = day.year * 12 + (day.month - 1) + 3
        year, month_zero = divmod(month_index, 12)
        return date(year, month_zero + 1, 1)
    return date(day.year + 1, 1, 1)


def _row_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None
