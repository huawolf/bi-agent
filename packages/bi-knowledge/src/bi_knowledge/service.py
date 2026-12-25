"""SQL-backed hybrid lexical and vector knowledge retrieval."""

import hashlib
import math
import re
from datetime import datetime, timezone
from uuid import uuid4

from bi_contracts import (
    KnowledgeAnswer,
    KnowledgeCitation,
    KnowledgeDocument,
    KnowledgeDocumentCreateRequest,
    KnowledgeQuestion,
    NotFoundError,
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


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class KnowledgeService:
    """Ingest business documents and return extractive answers with citations."""

    def __init__(self, engine: Engine, embedding_dimension: int = 64) -> None:
        self.engine = engine
        self.embedding_dimension = embedding_dimension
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
        query_tokens = set(_tokens(question.question))
        query_embedding = self._embed(question.question)
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    select(
                        knowledge_chunks.c.chunk_id,
                        knowledge_chunks.c.text,
                        knowledge_chunks.c.embedding,
                        knowledge_documents.c.document_id,
                        knowledge_documents.c.title,
                        knowledge_documents.c.domain,
                        knowledge_documents.c.source_ref,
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

        ranked: list[tuple[float, KnowledgeCitation]] = []
        for row in rows:
            if question.domain and row["domain"] != question.domain:
                continue
            chunk_tokens = set(_tokens(str(row["text"])))
            lexical = _jaccard(query_tokens, chunk_tokens)
            semantic = _cosine(query_embedding, list(row["embedding"]))
            title_bonus = (
                0.15
                if any(token in str(row["title"]).lower() for token in query_tokens)
                else 0.0
            )
            score = min(1.0, 0.65 * lexical + 0.35 * semantic + title_bonus)
            if score <= 0:
                continue
            ranked.append(
                (
                    score,
                    KnowledgeCitation(
                        document_id=str(row["document_id"]),
                        chunk_id=str(row["chunk_id"]),
                        title=str(row["title"]),
                        snippet=str(row["text"]),
                        source_ref=(
                            str(row["source_ref"])
                            if row["source_ref"] is not None
                            else None
                        ),
                        score=round(score, 4),
                    ),
                )
            )
        ranked.sort(key=lambda item: item[0], reverse=True)
        citations = [citation for _, citation in ranked[: question.top_k]]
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


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right, strict=True))))
