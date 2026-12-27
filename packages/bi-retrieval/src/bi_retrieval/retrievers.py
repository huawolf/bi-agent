"""Independent retrieval strategies that share the same channel contract."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Protocol

from bi_contracts import (
    ChannelResult,
    RetrievalCandidate,
    RetrievalDocument,
    RetrievalRequest,
    RetrieverEntityType,
)

from bi_retrieval.embedding import EmbeddingProvider
from bi_retrieval.index import InMemoryVectorIndex
from bi_retrieval.text import TextAnalyzer, normalize_text

_INTENT_PHRASES = (
    "为什么",
    "原因",
    "归因",
    "同比",
    "环比",
    "暴涨",
    "暴跌",
    "增长",
    "下降",
    "变化",
    "分析",
    "看一下",
    "情况",
    "表现",
)


class Retriever(Protocol):
    """One independently versioned retrieval channel."""

    name: str
    version: str

    async def retrieve(
        self,
        request: RetrievalRequest,
        *,
        runtime: object,
    ) -> ChannelResult: ...


class BaseRetriever:
    name = "base"
    version = "1"

    def __init__(self, index: object) -> None:
        self._index = index

    def _documents(self, request: RetrievalRequest) -> list[RetrievalDocument]:
        return list(
            self._index.documents(  # type: ignore[attr-defined]
                tenant_id=request.tenant_id,
                entity_types=request.entity_types,
                filters=request.filters,
            )
        )


class AliasExactRetriever(BaseRetriever):
    """Protect exact canonical names, reviewed aliases, and explicit codes."""

    name = "alias_exact"
    version = "alias-exact-v1"

    def __init__(self, index: object, analyzer: TextAnalyzer) -> None:
        super().__init__(index)
        self._analyzer = analyzer
        self.version = f"alias-exact-v1:{analyzer.version}"

    async def retrieve(
        self,
        request: RetrievalRequest,
        *,
        runtime: object,
    ) -> ChannelResult:
        del runtime
        started = time.perf_counter()
        query = normalize_text(request.question)
        matches: list[tuple[float, int, RetrievalDocument, str]] = []
        for document in self._documents(request):
            best = _alias_match_score(query, document)
            if best is not None:
                score, matched_text = best
                matches.append((score, len(matched_text), document, matched_text))
        matches.sort(
            key=lambda item: (
                -item[0],
                -item[1],
                item[2].display_name,
                item[2].entity_id,
            )
        )
        candidates: list[RetrievalCandidate] = []
        ranks: dict[str, int] = {}
        truncated = False
        for score, _, document, matched_text in matches:
            type_value = document.entity_type.value
            rank = ranks.get(type_value, 0) + 1
            if rank > request.limit_for(document.entity_type):
                truncated = True
                continue
            ranks[type_value] = rank
            candidates.append(
                RetrievalCandidate(
                    entity_type=document.entity_type,
                    entity_id=document.entity_id,
                    version=document.version,
                    display_name=document.display_name,
                    matched_text=matched_text,
                    channel=self.name,
                    channel_rank=rank,
                    raw_score=score,
                    index_version=document.index_version,
                    metadata=_candidate_metadata(document),
                    diagnostics={
                        "analyzer_version": self._analyzer.version,
                        "query_view": request.question,
                    },
                )
            )
        return ChannelResult(
            retriever=self.name,
            retriever_version=self.version,
            candidates=candidates,
            elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
            truncated=truncated,
        )


class BM25Retriever(BaseRetriever):
    """Use one analyzer for indexed fields and query terms."""

    name = "bm25"
    version = "bm25-v1"

    def __init__(self, index: object, analyzer: TextAnalyzer) -> None:
        super().__init__(index)
        self._analyzer = analyzer
        self.version = f"bm25-v1:{analyzer.version}"

    async def retrieve(
        self,
        request: RetrievalRequest,
        *,
        runtime: object,
    ) -> ChannelResult:
        del runtime
        started = time.perf_counter()
        tokens = self._analyzer.analyze(request.question)
        limit = sum(request.limit_for(item) for item in request.entity_types)
        rows = self._index.search_bm25(  # type: ignore[attr-defined]
            tokens,
            limit=limit,
            tenant_id=request.tenant_id,
            entity_types=request.entity_types,
            filters=request.filters,
        )
        candidates: list[RetrievalCandidate] = []
        ranks: dict[str, int] = {}
        truncated = False
        for document, score, matched_terms in rows:
            type_value = document.entity_type.value
            rank = ranks.get(type_value, 0) + 1
            if rank > request.limit_for(document.entity_type):
                truncated = True
                continue
            ranks[type_value] = rank
            candidates.append(
                RetrievalCandidate(
                    entity_type=document.entity_type,
                    entity_id=document.entity_id,
                    version=document.version,
                    display_name=document.display_name,
                    matched_text=document.display_name,
                    channel=self.name,
                    channel_rank=rank,
                    raw_score=score,
                    index_version=document.index_version,
                    metadata=_candidate_metadata(document),
                    diagnostics={
                        "analyzer_version": self._analyzer.version,
                        "query_tokens": tokens,
                        "matched_terms": matched_terms,
                    },
                )
            )
        return ChannelResult(
            retriever=self.name,
            retriever_version=self.version,
            candidates=candidates,
            elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
            truncated=truncated,
        )


class DimensionValueRetriever(BaseRetriever):
    """Recall controlled dimension members and hierarchy aliases."""

    name = "dimension_value"
    version = "dimension-value-v1"

    def __init__(self, index: object, analyzer: TextAnalyzer) -> None:
        super().__init__(index)
        self._analyzer = analyzer
        self.version = f"dimension-value-v1:{analyzer.version}"

    async def retrieve(
        self,
        request: RetrievalRequest,
        *,
        runtime: object,
    ) -> ChannelResult:
        del runtime
        if RetrieverEntityType.DIMENSION_VALUE not in request.entity_types:
            return ChannelResult(
                retriever=self.name,
                retriever_version=self.version,
                candidates=[],
                truncated=False,
            )
        started = time.perf_counter()
        filtered_request = request.model_copy(
            update={"entity_types": [RetrieverEntityType.DIMENSION_VALUE]}
        )
        query_tokens = set(self._analyzer.analyze(request.question))
        candidates: list[RetrievalCandidate] = []
        scored: list[tuple[float, RetrievalDocument, str, list[str]]] = []
        for document in self._documents(filtered_request):
            names = [
                document.display_name,
                document.canonical_name,
                *document.aliases,
                *document.dimension_path,
            ]
            normalized_query = normalize_text(request.question)
            matched = next(
                (
                    name
                    for name in names
                    if name and normalize_text(name) in normalized_query
                ),
                None,
            )
            document_tokens = set(
                self._analyzer.analyze(" ".join([*names, *document.tags]))
            )
            overlap = query_tokens & document_tokens
            if matched is None and not overlap:
                continue
            score = (
                2.0 if matched is not None else len(overlap) / max(1, len(query_tokens))
            )
            scored.append(
                (score, document, matched or document.display_name, sorted(overlap))
            )
        scored.sort(key=lambda item: (-item[0], item[1].entity_id))
        for rank, (score, document, matched_text, matched_terms) in enumerate(
            scored[: request.limit_for(RetrieverEntityType.DIMENSION_VALUE)],
            start=1,
        ):
            candidates.append(
                RetrievalCandidate(
                    entity_type=document.entity_type,
                    entity_id=document.entity_id,
                    version=document.version,
                    display_name=document.display_name,
                    matched_text=matched_text,
                    channel=self.name,
                    channel_rank=rank,
                    raw_score=score,
                    index_version=document.index_version,
                    metadata=_candidate_metadata(document),
                    diagnostics={
                        "matched_terms": matched_terms,
                        "dimension_path": document.dimension_path,
                    },
                )
            )
        return ChannelResult(
            retriever=self.name,
            retriever_version=self.version,
            candidates=candidates,
            elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
            truncated=len(scored) > len(candidates),
        )


class VectorRetriever:
    """Recall candidates with external embeddings and a versioned vector index."""

    name = "vector"
    version = "vector-v1"

    def __init__(
        self,
        vector_index: InMemoryVectorIndex,
        provider: EmbeddingProvider,
        *,
        query_views: int = 2,
    ) -> None:
        self._vector_index = vector_index
        self._provider = provider
        self._query_views = max(1, min(query_views, 2))
        self.version = (
            f"vector-v1:{provider.spec.fingerprint}:views:{self._query_views}"
        )

    async def retrieve(
        self,
        request: RetrievalRequest,
        *,
        runtime: object,
    ) -> ChannelResult:
        started = time.perf_counter()
        timeout_seconds = float(getattr(runtime, "embedding_timeout_seconds", 8.0))
        views = [request.question]
        if self._query_views > 1:
            entity_view = strip_analysis_intent(request.question)
            if entity_view and entity_view != request.question:
                views.append(entity_view)
        aggregated: dict[
            tuple[str, str, int | None], tuple[RetrievalDocument, float, int]
        ] = {}
        limit = sum(request.limit_for(item) for item in request.entity_types)
        query_vectors = await asyncio.gather(
            *(
                self._provider.embed_query(
                    view,
                    timeout_seconds=timeout_seconds,
                )
                for view in views
            )
        )
        for view_index, (_view, vector) in enumerate(
            zip(views, query_vectors, strict=True)
        ):
            rows = self._vector_index.search(
                vector,
                spec=self._provider.spec,
                limit=limit,
                tenant_id=request.tenant_id,
                entity_types=request.entity_types,
                filters=request.filters,
            )
            for document, score in rows:
                key = (
                    document.entity_type.value,
                    document.entity_id,
                    document.version,
                )
                previous = aggregated.get(key)
                if previous is None or score > previous[1]:
                    aggregated[key] = (document, score, view_index)
        ranked = sorted(
            aggregated.values(),
            key=lambda item: (-item[1], item[0].entity_id),
        )
        candidates: list[RetrievalCandidate] = []
        ranks: dict[str, int] = {}
        truncated = False
        for document, score, view_index in ranked:
            type_value = document.entity_type.value
            rank = ranks.get(type_value, 0) + 1
            if rank > request.limit_for(document.entity_type):
                truncated = True
                continue
            ranks[type_value] = rank
            candidates.append(
                RetrievalCandidate(
                    entity_type=document.entity_type,
                    entity_id=document.entity_id,
                    version=document.version,
                    display_name=document.display_name,
                    matched_text=views[view_index],
                    channel=self.name,
                    channel_rank=rank,
                    raw_score=score,
                    index_version=document.index_version,
                    metadata=_candidate_metadata(document),
                    diagnostics={
                        "embedding_spec": self._provider.spec.fingerprint,
                        "query_view": views[view_index],
                        "vector_index_version": self._vector_index.build_id,
                    },
                )
            )
        return ChannelResult(
            retriever=self.name,
            retriever_version=self.version,
            candidates=candidates,
            elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
            truncated=truncated,
            diagnostics={"query_views": views},
        )


def strip_analysis_intent(question: str) -> str:
    """Create the entity-focused view without changing the original question."""

    result = question
    for phrase in _INTENT_PHRASES:
        result = result.replace(phrase, " ")
    result = re.sub(r"\s+", " ", result).strip(" ，。？！?!")
    return result


def _alias_match_score(
    normalized_query: str,
    document: RetrievalDocument,
) -> tuple[float, str] | None:
    names = [
        document.display_name,
        document.canonical_name,
        document.english_name or "",
        *document.aliases,
    ]
    raw_codes = document.metadata.get("codes", [])
    if isinstance(raw_codes, list):
        names.extend(str(code) for code in raw_codes)
    candidates = sorted(
        {
            normalize_text(name).strip()
            for name in names
            if normalize_text(name).strip()
        },
        key=len,
        reverse=True,
    )
    for candidate in candidates:
        if len(candidate) == 1:
            continue
        if _contains_term(normalized_query, candidate):
            score = 2.0 if normalized_query == candidate else 1.5
            return score, candidate
    return None


def _contains_term(query: str, term: str) -> bool:
    if re.fullmatch(r"[a-z0-9_]+", term):
        return bool(re.search(rf"(?<![a-z0-9_]){re.escape(term)}(?![a-z0-9_])", query))
    return term in query


def _candidate_metadata(document: RetrievalDocument) -> dict[str, object]:
    return {
        "canonical_name": document.canonical_name,
        "english_name": document.english_name,
        "aliases": document.aliases,
        "description": document.description,
        "domain": document.domain,
        "business_line": document.business_line,
        "semantic_model": document.semantic_model,
        "dimension_path": document.dimension_path,
        "tags": document.tags,
        **document.metadata,
    }
