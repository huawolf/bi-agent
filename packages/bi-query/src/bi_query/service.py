"""Execute compiled semantic queries and persist complete query evidence."""

from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Protocol
from uuid import uuid4

from bi_contracts import (
    BiAgentError,
    CompiledQuery,
    Principal,
    QueryAccessDecision,
    QueryRun,
    QueryRunStatus,
    QuerySpec,
    ResultSet,
)
from bi_semantic import SemanticCompiler

from bi_query.executor import DuckDBExecutor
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
        executor: DuckDBExecutor,
        store: QueryRunStore,
        guard: SqlGuard | None = None,
        source_snapshot: str | None = None,
        policy_controller: QueryPolicyController | None = None,
    ) -> None:
        self._compiler = compiler
        self._executor = executor
        self._store = store
        self._guard = guard or SqlGuard()
        self._source_snapshot = source_snapshot or Path(executor.database_path).name
        self._policy_controller = policy_controller

    def get_run(self, query_run_id: str) -> QueryRun:
        """Return the persisted audit record for one controlled query."""

        return self._store.get(query_run_id)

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
