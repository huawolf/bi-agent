"""Concurrent multi-channel retrieval, timeout isolation, and fusion."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from bi_contracts import (
    BiAgentError,
    ChannelResult,
    RetrievalCandidate,
    RetrievalRequest,
    RetrievalResult,
)

from bi_retrieval.fusion import CandidateFuser
from bi_retrieval.retrievers import Retriever

VisibilityFilter = Callable[[RetrievalCandidate, RetrievalRequest], bool]
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievalRuntime:
    """Request-local limits and trace context passed to retrievers."""

    timeout_seconds: float = 5.0
    embedding_timeout_seconds: float = 8.0
    retriever_timeouts: dict[str, float] | None = None
    trace_id: str | None = None

    def timeout_for(self, retriever: str) -> float:
        if self.retriever_timeouts and retriever in self.retriever_timeouts:
            return self.retriever_timeouts[retriever]
        return self.timeout_seconds


class RetrievalPipeline:
    """Run retrievers concurrently and return fused, permission-filtered candidates."""

    def __init__(
        self,
        retrievers: list[Retriever],
        *,
        fuser: CandidateFuser | None = None,
        runtime: RetrievalRuntime | None = None,
        visibility_filter: VisibilityFilter | None = None,
    ) -> None:
        self._retrievers = retrievers
        self._fuser = fuser or CandidateFuser()
        self._runtime = runtime or RetrievalRuntime()
        self._visibility_filter = visibility_filter

    async def aretrieve(
        self,
        request: RetrievalRequest,
        *,
        visibility_filter: VisibilityFilter | None = None,
    ) -> RetrievalResult:
        started = time.perf_counter()
        if not self._retrievers:
            raise BiAgentError(
                "retrieval_unavailable",
                "未配置可用的检索通道",
                status_code=503,
            )

        async def run_one(retriever: Retriever) -> ChannelResult:
            channel_started = time.perf_counter()
            try:
                result = await asyncio.wait_for(
                    retriever.retrieve(request, runtime=self._runtime),
                    timeout=self._runtime.timeout_for(retriever.name),
                )
            except TimeoutError:
                return ChannelResult(
                    retriever=retriever.name,
                    retriever_version=retriever.version,
                    elapsed_ms=max(
                        0, int((time.perf_counter() - channel_started) * 1000)
                    ),
                    error_code="retrieval_timeout",
                )
            except BiAgentError as exc:
                return ChannelResult(
                    retriever=retriever.name,
                    retriever_version=retriever.version,
                    elapsed_ms=max(
                        0, int((time.perf_counter() - channel_started) * 1000)
                    ),
                    error_code=exc.code,
                )
            except Exception:  # One channel must not take down independent channels.
                logger.exception("Retrieval channel %s failed", retriever.name)
                return ChannelResult(
                    retriever=retriever.name,
                    retriever_version=retriever.version,
                    elapsed_ms=max(
                        0, int((time.perf_counter() - channel_started) * 1000)
                    ),
                    error_code="retrieval_channel_failed",
                )
            return result

        results = list(
            await asyncio.gather(
                *(run_one(retriever) for retriever in self._retrievers)
            )
        )
        successful = [result for result in results if result.error_code is None]
        if not successful:
            raise BiAgentError(
                "retrieval_unavailable",
                "所有检索通道均不可用，请稍后重试",
                status_code=503,
            )
        has_exact_hit = any(
            result.candidates
            for result in successful
            if result.retriever == "alias_exact"
        )
        has_non_exact_success = any(
            result.retriever != "alias_exact" for result in successful
        )
        has_non_exact_channel = any(
            result.retriever != "alias_exact" for result in results
        )
        if has_non_exact_channel and not has_non_exact_success and not has_exact_hit:
            raise BiAgentError(
                "retrieval_unavailable",
                "非精确检索通道均不可用，无法判断候选是否存在",
                status_code=503,
            )

        active_visibility_filter = visibility_filter or self._visibility_filter
        if active_visibility_filter is not None:
            results = [
                result.model_copy(
                    update={
                        "candidates": [
                            candidate
                            for candidate in result.candidates
                            if active_visibility_filter(candidate, request)
                        ]
                    }
                )
                for result in results
            ]

        candidates = self._fuser.fuse(request, results)
        used_versions = sorted(
            {
                candidate.index_version
                for candidate in candidates
                if candidate.index_version
            }
        )
        return RetrievalResult(
            candidates=candidates,
            channel_results=results,
            degraded_channels=[
                result.retriever for result in results if result.error_code is not None
            ],
            used_index_versions=used_versions,
            duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
            trace_id=request.trace_id or self._runtime.trace_id,
            config_revision=(f"{request.profile}:{self._fuser.config.revision}"),
        )

    def retrieve(
        self,
        request: RetrievalRequest,
        *,
        visibility_filter: VisibilityFilter | None = None,
    ) -> RetrievalResult:
        """Synchronous adapter for request handlers that do not own an event loop."""

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(
                self.aretrieve(request, visibility_filter=visibility_filter)
            )
        raise BiAgentError(
            "retrieval_event_loop_active",
            "RetrievalPipeline.retrieve cannot run inside an active event loop; "
            "await aretrieve instead",
            status_code=500,
        )
