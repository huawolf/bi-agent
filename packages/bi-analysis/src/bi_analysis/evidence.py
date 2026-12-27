"""Persistent evidence ledger used to validate analysis findings."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from bi_contracts import (
    BiAgentError,
    Evidence,
    EvidenceType,
    FindingType,
    KnowledgeRef,
    NotFoundError,
    VersionedRef,
)
from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

evidence_items = Table(
    "evidence_items",
    metadata,
    Column("evidence_id", String(36), primary_key=True),
    Column("analysis_run_id", String(36), nullable=False, index=True),
    Column("evidence_type", String(32), nullable=False),
    Column("query_run_id", String(128)),
    Column("calculation_id", String(128)),
    Column("summary", String(1024), nullable=False),
    Column("payload", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


class EvidenceLedger:
    """Store evidence separately from free-form model text and validate references."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def add(self, analysis_run_id: str, evidence: Evidence) -> Evidence:
        now = evidence.created_at or datetime.now(timezone.utc)
        persisted = evidence.model_copy(
            update={
                "evidence_id": evidence.evidence_id or str(uuid4()),
                "created_at": now,
            }
        )
        with Session(self.engine) as session:
            session.execute(
                evidence_items.insert().values(
                    evidence_id=persisted.evidence_id,
                    analysis_run_id=analysis_run_id,
                    evidence_type=persisted.evidence_type.value,
                    query_run_id=persisted.query_run_id,
                    calculation_id=persisted.calculation_id,
                    summary=persisted.summary[:1024],
                    payload=persisted.model_dump(mode="json"),
                    created_at=now,
                )
            )
            session.commit()
        return persisted

    def query_evidence(
        self,
        analysis_run_id: str,
        *,
        query_run_id: str,
        summary: str,
        metric_versions: list[VersionedRef] | None = None,
        limitations: list[str] | None = None,
        task_id: str | None = None,
    ) -> Evidence:
        return self.add(
            analysis_run_id,
            Evidence(
                evidence_id=str(uuid4()),
                evidence_type=EvidenceType.QUERY_RESULT,
                query_run_id=query_run_id,
                metric_versions=metric_versions or [],
                summary=summary,
                limitations=limitations or [],
                created_by_task_id=task_id,
            ),
        )

    def calculation_evidence(
        self,
        analysis_run_id: str,
        *,
        calculation_id: str,
        summary: str,
        metric_versions: list[VersionedRef] | None = None,
        limitations: list[str] | None = None,
        task_id: str | None = None,
    ) -> Evidence:
        return self.add(
            analysis_run_id,
            Evidence(
                evidence_id=str(uuid4()),
                evidence_type=EvidenceType.CALCULATION,
                calculation_id=calculation_id,
                metric_versions=metric_versions or [],
                summary=summary,
                limitations=limitations or [],
                created_by_task_id=task_id,
            ),
        )

    def knowledge_evidence(
        self,
        analysis_run_id: str,
        *,
        knowledge_ref: KnowledgeRef,
        summary: str,
        task_id: str | None = None,
    ) -> Evidence:
        return self.add(
            analysis_run_id,
            Evidence(
                evidence_id=str(uuid4()),
                evidence_type=EvidenceType.KNOWLEDGE_CITATION,
                knowledge_ref=knowledge_ref,
                summary=summary,
                created_by_task_id=task_id,
            ),
        )

    def get(self, evidence_id: str) -> Evidence:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    select(evidence_items).where(
                        evidence_items.c.evidence_id == evidence_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "evidence_not_found", f"Evidence {evidence_id} not found"
            )
        return Evidence.model_validate(row["payload"])

    def list_for_run(self, analysis_run_id: str) -> list[Evidence]:
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    select(evidence_items)
                    .where(evidence_items.c.analysis_run_id == analysis_run_id)
                    .order_by(evidence_items.c.created_at)
                )
                .mappings()
                .all()
            )
        return [Evidence.model_validate(row["payload"]) for row in rows]

    def validate_references(
        self,
        analysis_run_id: str,
        evidence_refs: list[str],
        *,
        finding_type: FindingType,
        causal_claim: bool = False,
    ) -> None:
        known = {
            evidence.evidence_id for evidence in self.list_for_run(analysis_run_id)
        }
        unknown = set(evidence_refs) - known
        if unknown:
            raise BiAgentError(
                "unknown_evidence_reference",
                "Finding references evidence outside this analysis run: "
                + ", ".join(sorted(unknown)),
                status_code=422,
            )
        if not evidence_refs:
            raise BiAgentError(
                "evidence_required",
                "Each analytical finding must reference at least one evidence item",
                status_code=422,
            )
        if causal_claim and finding_type is not FindingType.VERIFIED_CAUSE:
            raise BiAgentError(
                "causal_conclusion_unverified",
                "Causal conclusions require verified-cause evidence",
                status_code=422,
            )
