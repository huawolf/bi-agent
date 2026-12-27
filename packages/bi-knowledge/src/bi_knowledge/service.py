"""SQL-backed knowledge storage using the shared retrieval pipeline."""

import asyncio
import hashlib
import logging
import math
import re
from collections.abc import Awaitable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import TypeVar
from uuid import uuid4

from bi_contracts import (
    BiAgentError,
    KnowledgeAnswer,
    KnowledgeCitation,
    KnowledgeDocument,
    KnowledgeDocumentCreateRequest,
    KnowledgeQuestion,
    NotFoundError,
    RetrievalDocument,
    RetrievalFilters,
    RetrievalRequest,
    RetrieverEntityType,
)
from bi_retrieval import (
    AliasExactRetriever,
    BM25Retriever,
    EmbeddingProvider,
    HashingEmbeddingProvider,
    InMemoryRetrievalIndex,
    InMemoryVectorIndex,
    JiebaTextAnalyzer,
    RetrievalPipeline,
    RetrievalRuntime,
    Retriever,
    VectorRecord,
    VectorRetriever,
)
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

knowledge_documents = Table(
    "knowledge_documents",
    metadata,
    Column("document_id", String(36), primary_key=True),
    Column("title", String(256), nullable=False),
    Column("content", Text, nullable=False),
    Column("domain", String(128), nullable=False),
    Column("tags", JSON, nullable=False),
    Column("source_ref", String(512)),
    Column("version", String(64), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
knowledge_chunks = Table(
    "knowledge_chunks",
    metadata,
    Column("chunk_id", String(36), primary_key=True),
    Column("document_id", String(36), nullable=False),
    Column("position", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("embedding", JSON, nullable=False),
)

_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")
_T = TypeVar("_T")
logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class KnowledgeService:
    """Ingest business documents and return extractive answers with citations."""

    def __init__(
        self,
        engine: Engine,
        embedding_dimension: int = 64,
        *,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.engine = engine
        self.embedding_dimension = embedding_dimension
        self._embedding_provider = embedding_provider
        metadata.create_all(engine)

    def create_document(
        self,
        request: KnowledgeDocumentCreateRequest,
    ) -> KnowledgeDocument:
        now = utc_now()
        document = KnowledgeDocument(
            **request.model_dump(),
            document_id=str(uuid4()),
            created_at=now,
            updated_at=now,
        )
        with Session(self.engine) as session:
            session.execute(
                knowledge_documents.insert().values(
                    document_id=document.document_id,
                    title=document.title,
                    content=document.content,
                    domain=document.domain,
                    tags=document.tags,
                    source_ref=document.source_ref,
                    version=document.version,
                    created_at=document.created_at,
                    updated_at=document.updated_at,
                )
            )
            for position, text in enumerate(_chunk_text(document.content)):
                session.execute(
                    knowledge_chunks.insert().values(
                        chunk_id=str(uuid4()),
                        document_id=document.document_id,
                        position=position,
                        text=text,
                        embedding=self._embed(text),
                    )
                )
            session.commit()
        return document

    def list_documents(self) -> list[KnowledgeDocument]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    knowledge_documents.select().order_by(
                        knowledge_documents.c.updated_at.desc()
                    )
                )
                .mappings()
                .all()
            )
        return [
            KnowledgeDocument.model_validate(
                {
                    "document_id": row["document_id"],
                    "title": row["title"],
                    "content": row["content"],
                    "domain": row["domain"],
                    "tags": row["tags"],
                    "source_ref": row["source_ref"],
                    "version": row["version"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            )
            for row in rows
        ]

    def get_document(self, document_id: str) -> KnowledgeDocument:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    knowledge_documents.select().where(
                        knowledge_documents.c.document_id == document_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "knowledge_document_not_found",
                f"Knowledge document {document_id} not found",
            )
        return KnowledgeDocument.model_validate(
            {
                "document_id": row["document_id"],
                "title": row["title"],
                "content": row["content"],
                "domain": row["domain"],
                "tags": row["tags"],
                "source_ref": row["source_ref"],
                "version": row["version"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )

    def replace_document(
        self,
        document_id: str,
        request: KnowledgeDocumentCreateRequest,
    ) -> KnowledgeDocument:
        now = utc_now()
        with Session(self.engine) as session:
            existing = (
                session.execute(
                    knowledge_documents.select().where(
                        knowledge_documents.c.document_id == document_id
                    )
                )
                .mappings()
                .one_or_none()
            )
            if existing is None:
                raise NotFoundError(
                    "knowledge_document_not_found",
                    f"Knowledge document {document_id} not found",
                )
            session.execute(
                knowledge_documents.update()
                .where(knowledge_documents.c.document_id == document_id)
                .values(**request.model_dump(), updated_at=now)
            )
            session.execute(
                knowledge_chunks.delete().where(
                    knowledge_chunks.c.document_id == document_id
                )
            )
            for position, text in enumerate(_chunk_text(request.content)):
                session.execute(
                    knowledge_chunks.insert().values(
                        chunk_id=str(uuid4()),
                        document_id=document_id,
                        position=position,
                        text=text,
                        embedding=self._embed(text),
                    )
                )
            session.commit()
        return KnowledgeDocument(
            **request.model_dump(),
            document_id=document_id,
            created_at=existing["created_at"],
            updated_at=now,
        )

    def ask(self, question: KnowledgeQuestion) -> KnowledgeAnswer:
        citations = self._retrieve_citations(question)
        analyzer = JiebaTextAnalyzer(user_dict=self._business_words())
        query_tokens = set(analyzer.analyze(question.question))
        if citations:
            answer = citations[0].snippet
            if len(citations) > 1:
                answer += f"\n\n补充：{citations[1].snippet}"
        else:
            answer = "知识库中没有找到足够相关的已发布资料。"
        matched = sorted(
            {
                token
                for citation in citations
                for token in query_tokens
                if token in citation.snippet.lower()
            }
        )
        return KnowledgeAnswer(
            question=question.question,
            answer=answer,
            citations=citations,
            matched_terms=matched,
        )

    def _retrieve_citations(
        self, question: KnowledgeQuestion
    ) -> list[KnowledgeCitation]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    select(
                        knowledge_chunks.c.chunk_id,
                        knowledge_chunks.c.text,
                        knowledge_documents.c.document_id,
                        knowledge_documents.c.title,
                        knowledge_documents.c.domain,
                        knowledge_documents.c.source_ref,
                        knowledge_documents.c.version,
                        knowledge_documents.c.tags,
                    ).select_from(
                        knowledge_chunks.join(
                            knowledge_documents,
                            knowledge_chunks.c.document_id
                            == knowledge_documents.c.document_id,
                        )
                    )
                )
                .mappings()
                .all()
            )
        if not rows:
            return []
        analyzer = JiebaTextAnalyzer(user_dict=self._business_words(rows))
        documents = [
            RetrievalDocument(
                entity_type=RetrieverEntityType.KNOWLEDGE_CHUNK,
                entity_id=str(row["chunk_id"]),
                display_name=str(row["title"]),
                canonical_name=str(row["title"]),
                description=str(row["text"]),
                domain=str(row["domain"]),
                tags=[str(item) for item in (row["tags"] or [])],
                metadata={
                    "document_id": str(row["document_id"]),
                    "chunk_id": str(row["chunk_id"]),
                    "source_ref": row["source_ref"],
                    "version": str(row["version"]),
                    "snippet": str(row["text"]),
                },
                index_version="knowledge:versioned",
            )
            for row in rows
        ]
        retrieval_index = InMemoryRetrievalIndex(analyzer)
        retrieval_index.replace_documents(
            documents,
            build_id="knowledge:versioned",
        )
        provider: EmbeddingProvider = self._embedding_provider or (
            HashingEmbeddingProvider(
                analyzer,
                dimension=self.embedding_dimension,
            )
        )
        retrievers: list[Retriever] = [
            AliasExactRetriever(retrieval_index, analyzer),
            BM25Retriever(retrieval_index, analyzer),
        ]
        try:
            vectors = _run_async(
                provider.embed_documents(
                    [
                        f"{document.display_name} {document.description}"
                        for document in documents
                    ],
                    timeout_seconds=2.0,
                )
            )
        except (BiAgentError, ValueError, KeyError, TypeError):
            logger.warning(
                "Knowledge vector retrieval degraded to lexical channels",
                exc_info=True,
            )
            vectors = None
        if vectors is not None:
            vector_index = InMemoryVectorIndex(
                provider.spec,
                build_id="knowledge:versioned",
            )
            vector_index.upsert(
                [
                    VectorRecord(document=document, vector=tuple(vector))
                    for document, vector in zip(documents, vectors, strict=True)
                ]
            )
            retrievers.append(VectorRetriever(vector_index, provider))
        pipeline = RetrievalPipeline(
            retrievers,
            runtime=RetrievalRuntime(timeout_seconds=2.0),
        )
        request = RetrievalRequest(
            question=question.question,
            entity_types=[RetrieverEntityType.KNOWLEDGE_CHUNK],
            filters=RetrievalFilters(
                domains=[question.domain] if question.domain else []
            ),
            top_k_by_type={RetrieverEntityType.KNOWLEDGE_CHUNK.value: question.top_k},
            profile="knowledge",
        )
        result = pipeline.retrieve(request)
        citations: list[KnowledgeCitation] = []
        for candidate in result.candidates[: question.top_k]:
            metadata = candidate.metadata
            fusion_score = float(metadata.get("fusion_score", candidate.raw_score))
            # Keep the public score bounded while retaining deterministic rank order.
            score = max(0.0, min(1.0, fusion_score * 10))
            citations.append(
                KnowledgeCitation(
                    document_id=str(metadata["document_id"]),
                    chunk_id=str(metadata["chunk_id"]),
                    title=candidate.display_name,
                    snippet=str(metadata["snippet"]),
                    source_ref=(
                        str(metadata["source_ref"])
                        if metadata.get("source_ref") is not None
                        else None
                    ),
                    score=round(score, 4),
                )
            )
        return citations

    def _business_words(
        self,
        rows: Sequence[object] | None = None,
    ) -> list[str]:
        source_rows: Sequence[object] = (
            rows if rows is not None else self.list_documents()
        )
        words: list[str] = []
        for row in source_rows:
            if isinstance(row, Mapping):
                values = (row.get("title"), *(row.get("tags") or []))
            else:
                values = (getattr(row, "title", None), *getattr(row, "tags", []))
            words.extend(value for value in values if isinstance(value, str))
        return list(dict.fromkeys(words))

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.embedding_dimension
        for token in _tokens(text):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.embedding_dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [value / norm for value in vector]


def _tokens(text: str) -> list[str]:
    raw = [token.lower() for token in _TOKEN_PATTERN.findall(text)]
    chinese = [
        token for token in raw if len(token) == 1 and "\u4e00" <= token <= "\u9fff"
    ]
    bigrams = [chinese[index] + chinese[index + 1] for index in range(len(chinese) - 1)]
    return [*raw, *bigrams]


def _chunk_text(text: str, size: int = 320, overlap: int = 60) -> list[str]:
    normalized = " ".join(text.split())
    if len(normalized) <= size:
        return [normalized]
    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(len(normalized), start + size)
        chunks.append(normalized[start:end])
        if end == len(normalized):
            break
        start = max(start + 1, end - overlap)
    return chunks


def _run_async(awaitable: Awaitable[_T]) -> _T:
    async def run() -> _T:
        return await awaitable

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(run())
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, run()).result()


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right, strict=True))))
