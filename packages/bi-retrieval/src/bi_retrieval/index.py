"""In-memory and SQLite FTS5 retrieval index adapters."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from bi_contracts import (
    BiAgentError,
    EmbeddingSpec,
    IndexBuildStatus,
    RetrievalDocument,
    RetrievalFilters,
    RetrievalIndexAlias,
    RetrievalIndexBuild,
    RetrieverEntityType,
)
from sqlalchemy import text
from sqlalchemy.engine import Engine

from bi_retrieval.embedding import cosine_similarity
from bi_retrieval.text import TextAnalyzer

_WEIGHTS = {
    "identity": 5.0,
    "aliases": 4.0,
    "dimension_path": 3.0,
    "description": 1.5,
    "tags": 1.0,
}


@dataclass(frozen=True)
class VectorRecord:
    document: RetrievalDocument
    vector: tuple[float, ...]


class InMemoryRetrievalIndex:
    """Small local corpus adapter with weighted BM25 over analyzed fields."""

    def __init__(self, analyzer: TextAnalyzer) -> None:
        self._analyzer = analyzer
        self._documents: list[RetrievalDocument] = []
        self._token_fields: list[dict[str, list[str]]] = []
        self._build_id = "memory:unversioned"
        self._aliases: dict[tuple[str, str], str] = {}

    @property
    def active_build_id(self) -> str:
        return self._build_id

    def replace_documents(
        self,
        documents: list[RetrievalDocument],
        *,
        build_id: str | None = None,
    ) -> RetrievalIndexBuild:
        resolved_build = build_id or f"memory:{uuid4().hex[:12]}"
        self._documents = [
            document.model_copy(update={"index_version": resolved_build})
            for document in documents
        ]
        self._token_fields = [
            {
                field: self._analyzer.analyze(value)
                for field, value in document.searchable_fields().items()
            }
            for document in self._documents
        ]
        self._build_id = resolved_build
        digest = hashlib.sha256(
            "\n".join(
                f"{doc.entity_type.value}:{doc.entity_id}:{doc.version}"
                for doc in self._documents
            ).encode("utf-8")
        ).hexdigest()
        return RetrievalIndexBuild(
            build_id=resolved_build,
            tenant_id="default",
            corpus_type="all",
            corpus_digest=digest,
            analyzer_version=self._analyzer.version,
            status=IndexBuildStatus.ACTIVE,
            document_count=len(self._documents),
        )

    def switch_alias(self, *, tenant_id: str, corpus_type: str, build_id: str) -> None:
        del tenant_id, corpus_type
        self._build_id = build_id

    def documents(
        self,
        *,
        tenant_id: str,
        entity_types: list[RetrieverEntityType],
        filters: RetrievalFilters,
    ) -> list[RetrievalDocument]:
        return [
            document
            for document in self._documents
            if document.tenant_id == tenant_id
            and _document_matches(document, entity_types, filters)
        ]

    def search_bm25(
        self,
        tokens: list[str],
        *,
        limit: int,
        tenant_id: str,
        entity_types: list[RetrieverEntityType],
        filters: RetrievalFilters,
    ) -> list[tuple[RetrievalDocument, float, list[str]]]:
        if not tokens or not self._documents:
            return []
        query_terms = Counter(tokens)
        selected = [
            index
            for index, document in enumerate(self._documents)
            if document.tenant_id == tenant_id
            and _document_matches(document, entity_types, filters)
        ]
        if not selected:
            return []
        average_length = sum(
            sum(len(values) for values in self._token_fields[index].values())
            for index in selected
        ) / max(1, len(selected))
        scored: list[tuple[RetrievalDocument, float, list[str]]] = []
        for index in selected:
            fields = self._token_fields[index]
            score = 0.0
            matched: set[str] = set()
            for term, query_frequency in query_terms.items():
                document_frequency = sum(
                    1
                    for candidate_index in selected
                    if any(
                        term in values
                        for values in self._token_fields[candidate_index].values()
                    )
                )
                if document_frequency == 0:
                    continue
                idf = math.log(
                    1
                    + (len(selected) - document_frequency + 0.5)
                    / (document_frequency + 0.5)
                )
                for field_name, values in fields.items():
                    term_frequency = values.count(term)
                    if term_frequency == 0:
                        continue
                    matched.add(term)
                    field_length = max(1, len(values))
                    denominator = term_frequency + 1.2 * (
                        1 - 0.75 + 0.75 * field_length / max(1.0, average_length)
                    )
                    score += (
                        _WEIGHTS[field_name]
                        * idf
                        * (term_frequency * 2.2 / denominator)
                        * query_frequency
                    )
            if score > 0:
                scored.append((self._documents[index], score, sorted(matched)))
        scored.sort(key=lambda item: (-item[1], item[0].entity_id))
        return scored[:limit]


class SQLiteRetrievalIndex:
    """SQLite control-plane index with atomically switched FTS5 generations."""

    def __init__(self, engine: Engine, analyzer: TextAnalyzer) -> None:
        self.engine = engine
        self._analyzer = analyzer
        self._create_schema()

    def _create_schema(self) -> None:
        statements = [
            """CREATE TABLE IF NOT EXISTS retrieval_index_builds (
                build_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                corpus_type TEXT NOT NULL,
                corpus_digest TEXT NOT NULL,
                analyzer_version TEXT NOT NULL,
                embedding_spec TEXT,
                status TEXT NOT NULL,
                document_count INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS retrieval_index_aliases (
                tenant_id TEXT NOT NULL,
                corpus_type TEXT NOT NULL,
                build_id TEXT NOT NULL,
                PRIMARY KEY (tenant_id, corpus_type)
            )""",
            """CREATE TABLE IF NOT EXISTS retrieval_documents (
                build_id TEXT NOT NULL,
                document_key TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                version INTEGER,
                display_name TEXT NOT NULL,
                metadata TEXT NOT NULL,
                document TEXT NOT NULL,
                PRIMARY KEY (build_id, document_key)
            )""",
            """CREATE VIRTUAL TABLE IF NOT EXISTS retrieval_fts USING fts5(
                build_id UNINDEXED,
                document_key UNINDEXED,
                identity,
                aliases,
                dimension_path,
                description,
                tags,
                tokenize='unicode61'
            )""",
        ]
        with self.engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

    def create_build(
        self,
        documents: list[RetrievalDocument],
        *,
        tenant_id: str,
        corpus_type: str = "semantic",
        embedding_spec: EmbeddingSpec | None = None,
        build_id: str | None = None,
        activate: bool = False,
    ) -> RetrievalIndexBuild:
        resolved_build = build_id or str(uuid4())
        digest = _corpus_digest(documents)
        build = RetrievalIndexBuild(
            build_id=resolved_build,
            tenant_id=tenant_id,
            corpus_type=corpus_type,
            corpus_digest=digest,
            analyzer_version=self._analyzer.version,
            embedding_spec=embedding_spec,
            status=IndexBuildStatus.READY,
            document_count=len(documents),
        )
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO retrieval_index_builds "
                    "(build_id, tenant_id, corpus_type, corpus_digest, "
                    "analyzer_version, embedding_spec, status, document_count, "
                    "created_at) VALUES (:build_id, :tenant_id, :corpus_type, "
                    ":corpus_digest, :analyzer_version, :embedding_spec, :status, "
                    ":document_count, :created_at)"
                ),
                {
                    "build_id": resolved_build,
                    "tenant_id": tenant_id,
                    "corpus_type": corpus_type,
                    "corpus_digest": digest,
                    "analyzer_version": self._analyzer.version,
                    "embedding_spec": (
                        embedding_spec.model_dump_json() if embedding_spec else None
                    ),
                    "status": build.status.value,
                    "document_count": len(documents),
                    "created_at": now,
                },
            )
            for document in documents:
                indexed = document.model_copy(update={"index_version": resolved_build})
                key = _document_key(indexed)
                fields = {
                    field: " ".join(self._analyzer.analyze(value))
                    for field, value in indexed.searchable_fields().items()
                }
                connection.execute(
                    text(
                        "INSERT INTO retrieval_documents "
                        "(build_id, document_key, tenant_id, entity_type, entity_id, "
                        "version, display_name, metadata, document) VALUES "
                        "(:build_id, :document_key, :tenant_id, :entity_type, "
                        ":entity_id, :version, :display_name, :metadata, :document)"
                    ),
                    {
                        "build_id": resolved_build,
                        "document_key": key,
                        "tenant_id": tenant_id,
                        "entity_type": indexed.entity_type.value,
                        "entity_id": indexed.entity_id,
                        "version": indexed.version,
                        "display_name": indexed.display_name,
                        "metadata": json.dumps(indexed.metadata, ensure_ascii=False),
                        "document": indexed.model_dump_json(),
                    },
                )
                connection.execute(
                    text(
                        "INSERT INTO retrieval_fts "
                        "(build_id, document_key, identity, aliases, dimension_path, "
                        "description, tags) VALUES (:build_id, :document_key, "
                        ":identity, :aliases, :dimension_path, :description, :tags)"
                    ),
                    {"build_id": resolved_build, "document_key": key, **fields},
                )
        if activate:
            self.activate_build(
                tenant_id=tenant_id,
                corpus_type=corpus_type,
                build_id=resolved_build,
            )
            build = build.model_copy(update={"status": IndexBuildStatus.ACTIVE})
        return build

    def activate_build(
        self, *, tenant_id: str, corpus_type: str, build_id: str
    ) -> RetrievalIndexAlias:
        with self.engine.begin() as connection:
            row = connection.execute(
                text(
                    "SELECT status FROM retrieval_index_builds "
                    "WHERE build_id = :build_id AND tenant_id = :tenant_id "
                    "AND corpus_type = :corpus_type"
                ),
                {
                    "build_id": build_id,
                    "tenant_id": tenant_id,
                    "corpus_type": corpus_type,
                },
            ).one_or_none()
            if row is None or row[0] not in {
                IndexBuildStatus.READY.value,
                IndexBuildStatus.ACTIVE.value,
            }:
                raise BiAgentError(
                    "retrieval_build_not_ready",
                    f"Retrieval build {build_id} is not ready",
                    status_code=409,
                )
            connection.execute(
                text(
                    "INSERT INTO retrieval_index_aliases "
                    "(tenant_id, corpus_type, build_id) VALUES "
                    "(:tenant_id, :corpus_type, :build_id) "
                    "ON CONFLICT(tenant_id, corpus_type) DO UPDATE SET "
                    "build_id = excluded.build_id"
                ),
                {
                    "tenant_id": tenant_id,
                    "corpus_type": corpus_type,
                    "build_id": build_id,
                },
            )
            connection.execute(
                text(
                    "UPDATE retrieval_index_builds SET status = :retired "
                    "WHERE tenant_id = :tenant_id AND corpus_type = :corpus_type "
                    "AND status = :active AND build_id <> :build_id"
                ),
                {
                    "retired": IndexBuildStatus.RETIRED.value,
                    "tenant_id": tenant_id,
                    "corpus_type": corpus_type,
                    "active": IndexBuildStatus.ACTIVE.value,
                    "build_id": build_id,
                },
            )
            connection.execute(
                text(
                    "UPDATE retrieval_index_builds SET status = :active "
                    "WHERE build_id = :build_id"
                ),
                {"active": IndexBuildStatus.ACTIVE.value, "build_id": build_id},
            )
        return RetrievalIndexAlias(
            tenant_id=tenant_id,
            corpus_type=corpus_type,
            build_id=build_id,
        )

    def active_build_id(self, *, tenant_id: str, corpus_type: str) -> str | None:
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT build_id FROM retrieval_index_aliases "
                    "WHERE tenant_id = :tenant_id AND corpus_type = :corpus_type"
                ),
                {"tenant_id": tenant_id, "corpus_type": corpus_type},
            ).one_or_none()
        return str(row[0]) if row else None

    def documents(
        self,
        *,
        tenant_id: str,
        entity_types: list[RetrieverEntityType],
        filters: RetrievalFilters,
    ) -> list[RetrievalDocument]:
        build_id = self.active_build_id(tenant_id=tenant_id, corpus_type="semantic")
        if build_id is None:
            return []
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT document FROM retrieval_documents "
                    "WHERE build_id = :build_id AND tenant_id = :tenant_id"
                ),
                {"build_id": build_id, "tenant_id": tenant_id},
            ).all()
        documents = [RetrievalDocument.model_validate_json(row[0]) for row in rows]
        return [
            document
            for document in documents
            if _document_matches(document, entity_types, filters)
        ]

    def search_bm25(
        self,
        tokens: list[str],
        *,
        limit: int,
        tenant_id: str,
        entity_types: list[RetrieverEntityType],
        filters: RetrievalFilters,
    ) -> list[tuple[RetrievalDocument, float, list[str]]]:
        build_id = self.active_build_id(tenant_id=tenant_id, corpus_type="semantic")
        if build_id is None or not tokens:
            return []
        query = " OR ".join(
            f'"{token.replace(chr(34), chr(34) * 2)}"' for token in tokens
        )
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT d.document, -bm25(retrieval_fts, 5.0, 4.0, 3.0, "
                    "1.5, 1.0) AS score FROM retrieval_fts "
                    "JOIN retrieval_documents d ON d.build_id = retrieval_fts.build_id "
                    "AND d.document_key = retrieval_fts.document_key "
                    "WHERE retrieval_fts MATCH :query "
                    "AND retrieval_fts.build_id = :build_id "
                    "ORDER BY score DESC, d.entity_id LIMIT :limit"
                ),
                {"query": query, "build_id": build_id, "limit": max(limit * 4, limit)},
            ).all()
        entity_values = {item.value for item in entity_types}
        results: list[tuple[RetrievalDocument, float, list[str]]] = []
        for document_json, score in rows:
            document = RetrievalDocument.model_validate_json(document_json)
            if document.entity_type.value in entity_values and _document_matches(
                document, entity_types, filters
            ):
                results.append((document, float(score), []))
            if len(results) >= limit:
                break
        return results


class VectorIndex(Protocol):
    """Versioned vector storage boundary independent of database vendor."""

    spec: EmbeddingSpec
    build_id: str

    def upsert(
        self,
        records: list[VectorRecord],
        *,
        build_id: str | None = None,
    ) -> None: ...

    def search(
        self,
        vector: list[float],
        *,
        spec: EmbeddingSpec,
        limit: int,
        tenant_id: str,
        entity_types: list[RetrieverEntityType],
        filters: RetrievalFilters,
    ) -> list[tuple[RetrievalDocument, float]]: ...

    def delete_generation(self, build_id: str) -> int: ...

    def stats(self) -> dict[str, int | str]: ...


class InMemoryVectorIndex:
    """Exact cosine vector index that enforces a single EmbeddingSpec."""

    def __init__(
        self, spec: EmbeddingSpec, *, build_id: str = "vectors:unversioned"
    ) -> None:
        self.spec = spec
        self.build_id = build_id
        self._records: list[VectorRecord] = []

    def upsert(
        self, records: list[VectorRecord], *, build_id: str | None = None
    ) -> None:
        if build_id is not None:
            self.build_id = build_id
        for record in records:
            if len(record.vector) != self.spec.dimension:
                raise BiAgentError(
                    "embedding_dimension_mismatch",
                    "Vector dimensions do not match the index embedding spec",
                    status_code=422,
                )
        keys = {
            (record.document.tenant_id, _document_key(record.document))
            for record in records
        }
        self._records = [
            existing
            for existing in self._records
            if (existing.document.tenant_id, _document_key(existing.document))
            not in keys
        ]
        self._records.extend(records)

    def search(
        self,
        vector: list[float],
        *,
        spec: EmbeddingSpec,
        limit: int,
        tenant_id: str,
        entity_types: list[RetrieverEntityType],
        filters: RetrievalFilters,
    ) -> list[tuple[RetrievalDocument, float]]:
        if spec.fingerprint != self.spec.fingerprint:
            raise BiAgentError(
                "embedding_spec_mismatch",
                "Query vectors must use the active index embedding specification",
                status_code=422,
            )
        results = [
            (
                record.document,
                cosine_similarity(vector, list(record.vector)),
            )
            for record in self._records
            if record.document.tenant_id == tenant_id
            and _document_matches(record.document, entity_types, filters)
        ]
        results.sort(key=lambda item: (-item[1], item[0].entity_id))
        return results[:limit]

    def delete_generation(self, build_id: str) -> int:
        before = len(self._records)
        self._records = [
            record
            for record in self._records
            if record.document.index_version != build_id
        ]
        return before - len(self._records)

    def stats(self) -> dict[str, int | str]:
        return {
            "build_id": self.build_id,
            "embedding_spec": self.spec.fingerprint,
            "records": len(self._records),
        }


def _document_key(document: RetrievalDocument) -> str:
    return f"{document.entity_type.value}:{document.entity_id}:{document.version or 0}"


def _document_matches(
    document: RetrievalDocument,
    entity_types: list[RetrieverEntityType],
    filters: RetrievalFilters,
) -> bool:
    return (
        document.entity_type in entity_types
        and (not filters.model_ids or document.semantic_model in filters.model_ids)
        and (not filters.domains or document.domain in filters.domains)
        and (
            not filters.business_lines
            or document.business_line in filters.business_lines
        )
        and (
            not filters.access_scopes or document.access_scope in filters.access_scopes
        )
    )


def _corpus_digest(documents: list[RetrievalDocument]) -> str:
    payload = "\n".join(
        json.dumps(document.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
        for document in documents
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
