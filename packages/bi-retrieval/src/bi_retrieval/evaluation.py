"""Small deterministic recall evaluator for retrieval profiles."""

from __future__ import annotations

from dataclasses import dataclass

from bi_contracts import RetrievalRequest, RetrieverEntityType

from bi_retrieval.pipeline import RetrievalPipeline


@dataclass(frozen=True)
class RetrievalEvalCase:
    case_id: str
    question: str
    entity_type: RetrieverEntityType
    expected_entity_ids: frozenset[str]


@dataclass(frozen=True)
class RetrievalEvalResult:
    case_id: str
    recall_at_k: float
    matched_entity_ids: frozenset[str]
    candidate_count: int
    degraded_channels: tuple[str, ...]


async def evaluate_retrieval(
    pipeline: RetrievalPipeline,
    cases: list[RetrievalEvalCase],
    *,
    tenant_id: str = "default",
    top_k: int = 50,
) -> list[RetrievalEvalResult]:
    results: list[RetrievalEvalResult] = []
    for case in cases:
        request = RetrievalRequest(
            tenant_id=tenant_id,
            question=case.question,
            entity_types=[case.entity_type],
            top_k_by_type={case.entity_type.value: top_k},
        )
        retrieved = await pipeline.aretrieve(request)
        candidates = [
            candidate
            for candidate in retrieved.candidates
            if candidate.entity_type is case.entity_type
        ][:top_k]
        matched = frozenset(
            candidate.entity_id
            for candidate in candidates
            if candidate.entity_id in case.expected_entity_ids
        )
        recall = (
            len(matched) / len(case.expected_entity_ids)
            if case.expected_entity_ids
            else 1.0
        )
        results.append(
            RetrievalEvalResult(
                case_id=case.case_id,
                recall_at_k=recall,
                matched_entity_ids=matched,
                candidate_count=len(candidates),
                degraded_channels=tuple(retrieved.degraded_channels),
            )
        )
    return results
