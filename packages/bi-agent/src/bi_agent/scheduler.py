"""Deterministic scheduler for bounded, read-only analysis sub-Agent tasks."""

from __future__ import annotations

import asyncio
import inspect
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from bi_contracts import (
    AnalysisEvent,
    AnalysisEventType,
    AnalysisPlan,
    AnalysisRun,
    AnalysisRunStatus,
    BiAgentError,
    Principal,
    SubAgentContext,
    SubAgentResult,
    TaskNode,
    TaskStatus,
)

TaskExecution = Callable[
    [SubAgentContext, TaskNode],
    SubAgentResult | Awaitable[SubAgentResult],
]
EventHandler = Callable[[AnalysisEvent], None]

_MUTATING_TOOLS = {
    "write",
    "delete",
    "execute_sql",
    "approve",
    "send_message",
    "dispatch_subagent",
}


@dataclass(frozen=True)
class SchedulerResult:
    """Completed run state and structured outcomes for every task node."""

    run: AnalysisRun
    events: tuple[AnalysisEvent, ...]


class AnalysisScheduler:
    """Execute an AnalysisPlan within deterministic concurrency and budget limits."""

    def __init__(self, *, max_parallel: int = 3) -> None:
        if not 1 <= max_parallel <= 3:
            raise ValueError("max_parallel must be between 1 and 3")
        self._max_parallel = max_parallel

    async def aexecute(
        self,
        plan: AnalysisPlan,
        handlers: dict[str, TaskExecution],
        *,
        principal: Principal,
        parent_run_id: str | None = None,
        trace_id: str | None = None,
        cancel_event: asyncio.Event | threading.Event | None = None,
        on_event: EventHandler | None = None,
    ) -> SchedulerResult:
        self._validate_plan(plan)
        run_id = parent_run_id or str(uuid4())
        resolved_trace_id = trace_id or run_id
        now = datetime.now(timezone.utc)
        events: list[AnalysisEvent] = []
        sequence = 0

        def emit(
            event_type: AnalysisEventType,
            *,
            task_id: str | None = None,
            title: str | None = None,
            status: TaskStatus | None = None,
            evidence_ids: list[str] | None = None,
            message: str | None = None,
            error_code: str | None = None,
        ) -> None:
            nonlocal sequence
            sequence += 1
            event = AnalysisEvent(
                event=event_type,
                run_id=run_id,
                sequence=sequence,
                task_id=task_id,
                title=title,
                status=status,
                evidence_ids=evidence_ids or [],
                message=message,
                error_code=error_code,
            )
            events.append(event)
            if on_event is not None:
                on_event(event)

        emit(AnalysisEventType.ANALYSIS_STARTED, message=plan.intent)
        emit(AnalysisEventType.PLAN_CREATED, message=plan.plan_id)

        nodes = {
            node.task_id: node.model_copy(
                update={
                    "status": TaskStatus.PENDING,
                    "attempt": 0,
                }
            )
            for node in plan.nodes
        }
        results: dict[str, SubAgentResult] = {}
        in_flight: dict[str, asyncio.Task[SubAgentResult]] = {}
        dispatched = 0
        global_budget = plan.budget

        while any(not _is_terminal(node.status) for node in nodes.values()):
            if _is_cancelled(cancel_event):
                for task in in_flight.values():
                    task.cancel()
                if in_flight:
                    await asyncio.gather(*in_flight.values(), return_exceptions=True)
                for task_id in list(nodes):
                    node = nodes[task_id]
                    if task_id in results:
                        continue
                    results[task_id] = SubAgentResult(
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        error_code="analysis_cancelled",
                    )
                    nodes[task_id] = node.model_copy(
                        update={"status": TaskStatus.CANCELLED}
                    )
                    emit(
                        AnalysisEventType.TASK_FAILED,
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        error_code="analysis_cancelled",
                    )
                in_flight.clear()
                nodes.clear()
                break

            # Resolve pending nodes whose dependencies are all terminal.
            for task_id, node in list(nodes.items()):
                if node.status is not TaskStatus.PENDING:
                    continue
                dependencies = [nodes[item] for item in node.depends_on]
                if any(
                    item.status
                    in {
                        TaskStatus.FAILED,
                        TaskStatus.CANCELLED,
                        TaskStatus.TIMED_OUT,
                    }
                    for item in dependencies
                ):
                    result = SubAgentResult(
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        error_code="dependency_failed",
                    )
                    results[task_id] = result
                    nodes[task_id] = node.model_copy(
                        update={"status": TaskStatus.CANCELLED}
                    )
                    emit(
                        AnalysisEventType.TASK_FAILED,
                        task_id=task_id,
                        title=node.title,
                        status=TaskStatus.CANCELLED,
                        error_code="dependency_failed",
                    )
                elif all(item.status is TaskStatus.SUCCEEDED for item in dependencies):
                    nodes[task_id] = node.model_copy(
                        update={"status": TaskStatus.READY}
                    )

            available = [
                node for node in nodes.values() if node.status is TaskStatus.READY
            ]
            slots = self._max_parallel - len(in_flight)
            for node in available[: max(0, slots)]:
                if dispatched >= global_budget.max_subtasks:
                    results[node.task_id] = SubAgentResult(
                        task_id=node.task_id,
                        status=TaskStatus.FAILED,
                        error_code="analysis_budget_exceeded",
                    )
                    nodes[node.task_id] = node.model_copy(
                        update={"status": TaskStatus.FAILED}
                    )
                    emit(
                        AnalysisEventType.TASK_FAILED,
                        task_id=node.task_id,
                        title=node.title,
                        status=TaskStatus.FAILED,
                        error_code="analysis_budget_exceeded",
                    )
                    continue
                handler = handlers.get(node.task_id)
                if handler is None:
                    results[node.task_id] = SubAgentResult(
                        task_id=node.task_id,
                        status=TaskStatus.FAILED,
                        error_code="task_handler_missing",
                    )
                    nodes[node.task_id] = node.model_copy(
                        update={"status": TaskStatus.FAILED}
                    )
                    emit(
                        AnalysisEventType.TASK_FAILED,
                        task_id=node.task_id,
                        title=node.title,
                        status=TaskStatus.FAILED,
                        error_code="task_handler_missing",
                    )
                    continue
                dispatched += 1
                running_node = node.model_copy(
                    update={
                        "status": TaskStatus.RUNNING,
                        "attempt": node.attempt + 1,
                    }
                )
                nodes[node.task_id] = running_node
                context = SubAgentContext(
                    parent_run_id=run_id,
                    task_id=node.task_id,
                    principal=principal,
                    task_brief=node.title or node.kind,
                    input_evidence_refs=list(node.input_refs),
                    allowed_tools=list(node.allowed_tools),
                    budget=node.budget or global_budget,
                    trace_id=resolved_trace_id,
                )
                emit(
                    AnalysisEventType.TASK_STARTED,
                    task_id=node.task_id,
                    title=node.title,
                    status=TaskStatus.RUNNING,
                )
                in_flight[node.task_id] = asyncio.create_task(
                    self._run_task(
                        handler,
                        context,
                        running_node,
                        timeout_seconds=(
                            node.budget.timeout_seconds
                            if node.budget is not None
                            else global_budget.timeout_seconds
                        ),
                    )
                )

            if not in_flight:
                # If no new work can be scheduled, remaining ready nodes hit budget
                # or dependency failures and were already resolved above.
                if any(node.status is TaskStatus.READY for node in nodes.values()):
                    raise BiAgentError(
                        "analysis_scheduler_stalled",
                        "Analysis scheduler could not make progress",
                        status_code=500,
                    )
                if any(node.status is TaskStatus.PENDING for node in nodes.values()):
                    # A plan with unresolved pending dependencies cannot progress.
                    for task_id, node in list(nodes.items()):
                        if node.status is TaskStatus.PENDING:
                            results[task_id] = SubAgentResult(
                                task_id=task_id,
                                status=TaskStatus.CANCELLED,
                                error_code="dependency_failed",
                            )
                            nodes[task_id] = node.model_copy(
                                update={"status": TaskStatus.CANCELLED}
                            )
                continue

            done, _ = await asyncio.wait(
                in_flight.values(),
                timeout=0.05,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for completed in done:
                task_id = next(
                    key for key, value in in_flight.items() if value is completed
                )
                del in_flight[task_id]
                node = nodes[task_id]
                try:
                    result = completed.result()
                except asyncio.CancelledError:
                    result = SubAgentResult(
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        error_code="analysis_cancelled",
                    )
                except TimeoutError:
                    result = SubAgentResult(
                        task_id=task_id,
                        status=TaskStatus.TIMED_OUT,
                        error_code="task_timeout",
                    )
                except BiAgentError as exc:
                    result = SubAgentResult(
                        task_id=task_id,
                        status=TaskStatus.FAILED,
                        error_code=exc.code,
                    )
                except Exception:
                    result = SubAgentResult(
                        task_id=task_id,
                        status=TaskStatus.FAILED,
                        error_code="task_failed",
                    )
                if result.task_id != task_id or not _is_terminal(result.status):
                    result = SubAgentResult(
                        task_id=task_id,
                        status=TaskStatus.FAILED,
                        error_code="invalid_subagent_result",
                    )
                results[task_id] = result
                nodes[task_id] = node.model_copy(update={"status": result.status})
                if result.status is TaskStatus.SUCCEEDED:
                    emit(
                        AnalysisEventType.TASK_COMPLETED,
                        task_id=task_id,
                        title=node.title,
                        status=result.status,
                        evidence_ids=result.evidence_ids,
                    )
                    for evidence_id in result.evidence_ids:
                        emit(
                            AnalysisEventType.EVIDENCE_CREATED,
                            task_id=task_id,
                            evidence_ids=[evidence_id],
                        )
                else:
                    emit(
                        AnalysisEventType.TASK_FAILED,
                        task_id=task_id,
                        title=node.title,
                        status=result.status,
                        error_code=result.error_code,
                    )

        succeeded = bool(results) and all(
            result.status is TaskStatus.SUCCEEDED for result in results.values()
        )
        final_status = (
            AnalysisRunStatus.CANCELLED
            if _is_cancelled(cancel_event)
            else AnalysisRunStatus.SUCCEEDED
            if succeeded or not plan.nodes
            else AnalysisRunStatus.FAILED
        )
        evidence_ids = [
            evidence_id
            for result in results.values()
            for evidence_id in result.evidence_ids
        ]
        emit(
            AnalysisEventType.ANALYSIS_COMPLETED
            if final_status is AnalysisRunStatus.SUCCEEDED
            else AnalysisEventType.ANALYSIS_FAILED,
            status=(
                TaskStatus.SUCCEEDED
                if final_status is AnalysisRunStatus.SUCCEEDED
                else TaskStatus.CANCELLED
                if final_status is AnalysisRunStatus.CANCELLED
                else TaskStatus.FAILED
            ),
            evidence_ids=evidence_ids,
        )
        run = AnalysisRun(
            analysis_run_id=run_id,
            question=plan.question,
            intent=plan.intent,
            status=final_status,
            plan=plan,
            evidence_ids=evidence_ids,
            task_results=results,
            created_at=now,
            completed_at=datetime.now(timezone.utc),
        )
        return SchedulerResult(run=run, events=tuple(events))

    def execute(
        self,
        plan: AnalysisPlan,
        handlers: dict[str, TaskExecution],
        *,
        principal: Principal,
        parent_run_id: str | None = None,
        trace_id: str | None = None,
        cancel_event: asyncio.Event | threading.Event | None = None,
        on_event: EventHandler | None = None,
    ) -> SchedulerResult:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(
                self.aexecute(
                    plan,
                    handlers,
                    principal=principal,
                    parent_run_id=parent_run_id,
                    trace_id=trace_id,
                    cancel_event=cancel_event,
                    on_event=on_event,
                )
            )
        raise BiAgentError(
            "scheduler_event_loop_active",
            "AnalysisScheduler.execute cannot run in an active event loop; "
            "await aexecute instead",
            status_code=500,
        )

    @staticmethod
    async def _run_task(
        handler: TaskExecution,
        context: SubAgentContext,
        node: TaskNode,
        *,
        timeout_seconds: float,
    ) -> SubAgentResult:
        async def invoke() -> SubAgentResult:
            outcome = handler(context, node)
            if inspect.isawaitable(outcome):
                outcome = await outcome
            return outcome

        return await asyncio.wait_for(invoke(), timeout=timeout_seconds)

    @staticmethod
    def _validate_plan(plan: AnalysisPlan) -> None:
        if len(plan.nodes) > plan.budget.max_subtasks:
            raise BiAgentError(
                "analysis_budget_exceeded",
                f"Plan has {len(plan.nodes)} tasks; budget allows "
                f"{plan.budget.max_subtasks}",
                status_code=422,
            )
        if plan.budget.max_depth < 1 and plan.nodes:
            raise BiAgentError(
                "analysis_depth_exceeded",
                "Child tasks require a plan depth of at least one",
                status_code=422,
            )
        for node in plan.nodes:
            forbidden = _MUTATING_TOOLS & set(node.allowed_tools)
            if forbidden:
                raise BiAgentError(
                    "subagent_tool_not_allowed",
                    "Child tasks are read-only and cannot use: "
                    + ", ".join(sorted(forbidden)),
                    status_code=422,
                )


def _is_cancelled(
    event: asyncio.Event | threading.Event | None,
) -> bool:
    if event is None:
        return False
    if isinstance(event, asyncio.Event):
        return event.is_set()
    return event.is_set()


def _is_terminal(status: TaskStatus) -> bool:
    return status in {
        TaskStatus.SUCCEEDED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
        TaskStatus.TIMED_OUT,
    }
