"""Deterministic contribution analysis and persisted analysis reports."""

from datetime import datetime, timezone
from uuid import uuid4

from bi_contracts import (
    AnalysisFinding,
    AnalysisResult,
    BiAgentError,
    ComparisonRequest,
    ContributionItem,
    Evidence,
    EvidenceType,
    FindingKind,
    MetricAggregation,
    MetricRef,
    MetricType,
    MetricVersion,
    ModelRef,
    NotFoundError,
    Principal,
    QuerySpec,
    ReportDocument,
    ReportGenerateRequest,
    ReportSection,
    ResultSet,
    VersionedRef,
)
from bi_query import QueryService
from bi_semantic import SemanticCatalog
from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

analysis_reports = Table(
    "analysis_reports",
    metadata,
    Column("report_id", String(36), primary_key=True),
    Column("title", String(256), nullable=False),
    Column("description", Text, nullable=False),
    Column("owner", String(128)),
    Column("analysis", JSON, nullable=False),
    Column("sections", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AnalysisService:
    """Compare two time windows and decompose additive deltas by dimension."""

    def __init__(
        self,
        query_service: QueryService,
        semantic_catalog: SemanticCatalog,
    ) -> None:
        self._query_service = query_service
        self._semantic_catalog = semantic_catalog

    def compare(
        self,
        request: ComparisonRequest,
        *,
        principal: Principal | None = None,
    ) -> AnalysisResult:
        analysis_run_id = str(uuid4())
        metric = self._semantic_catalog.get_metric(
            request.metric_id,
            request.metric_version,
        )
        current = self._run_period(request, request.current_time_range, principal)
        baseline = self._run_period(request, request.baseline_time_range, principal)
        additive = _is_additive(metric, self._semantic_catalog, seen=set())
        current_has_data = _has_metric_value(current, request.metric_id)
        baseline_has_data = _has_metric_value(baseline, request.metric_id)

        current_map = _dimension_values(
            current,
            request.dimension.output_name,
            request.metric_id,
        )
        baseline_map = _dimension_values(
            baseline,
            request.dimension.output_name,
            request.metric_id,
        )
        current_value = round(sum(current_map.values()), 10)
        baseline_value = round(sum(baseline_map.values()), 10)
        evidence = [
            _query_evidence(
                current,
                metric.metric_id,
                metric.version,
                summary=f"当前期查询证据：{current.query_run_id}",
            ),
            _query_evidence(
                baseline,
                metric.metric_id,
                metric.version,
                summary=f"基线期查询证据：{baseline.query_run_id}",
            ),
        ]
        query_evidence_refs = [item.evidence_id for item in evidence]
        if not additive:
            current_total = self._run_total(
                request, request.current_time_range, principal
            )
            baseline_total = self._run_total(
                request, request.baseline_time_range, principal
            )
            current_has_data = current_total[0] is not None
            baseline_has_data = baseline_total[0] is not None
            current_value = current_total[0] or 0.0
            baseline_value = baseline_total[0] or 0.0
            evidence.extend(
                [
                    _query_evidence(
                        current_total[1],
                        metric.metric_id,
                        metric.version,
                        summary=f"当前期整体查询证据：{current_total[1]}",
                    ),
                    _query_evidence(
                        baseline_total[1],
                        metric.metric_id,
                        metric.version,
                        summary=f"基线期整体查询证据：{baseline_total[1]}",
                    ),
                ]
            )
            query_evidence_refs = [item.evidence_id for item in evidence]

        comparable = current_has_data and baseline_has_data
        delta = round(current_value - baseline_value, 10) if comparable else 0.0
        growth_rate = _ratio(delta, baseline_value) if comparable else None
        values = (
            sorted(
                set(current_map) | set(baseline_map),
                key=lambda value: abs(
                    current_map.get(value, 0) - baseline_map.get(value, 0)
                ),
                reverse=True,
            )
            if comparable
            else []
        )
        contributions: list[ContributionItem] = []
        for value in values[: request.top_n]:
            current_value_for_value = round(current_map.get(value, 0.0), 10)
            baseline_value_for_value = round(baseline_map.get(value, 0.0), 10)
            contribution_delta = round(
                current_value_for_value - baseline_value_for_value,
                10,
            )
            contributions.append(
                ContributionItem(
                    dimension_value=value,
                    current_value=current_value_for_value,
                    baseline_value=baseline_value_for_value,
                    delta=contribution_delta,
                    growth_rate=_ratio(
                        contribution_delta,
                        baseline_value_for_value,
                    ),
                    contribution_share=(
                        _ratio(contribution_delta, delta) if additive else None
                    ),
                    current_query_run_id=current.query_run_id,
                    baseline_query_run_id=baseline.query_run_id,
                )
            )

        metric_name = metric.definition.name
        dimension_name = request.dimension.output_name
        if comparable:
            growth_text = (
                f"{growth_rate * 100:.1f}%" if growth_rate is not None else "无法计算"
            )
            observation = (
                f"{metric_name}当前值为 {current_value:.2f}，基线为 "
                f"{baseline_value:.2f}，变化 {delta:.2f}，增长率为 {growth_text}。"
            )
        elif current_has_data:
            observation = (
                f"{metric_name}当前值为 {current_value:.2f}，基线期没有可用数据，"
                "无法计算有意义的期间变化。"
            )
        elif baseline_has_data:
            observation = (
                f"{metric_name}当前期没有可用数据，基线期为 {baseline_value:.2f}，"
                "无法计算有意义的期间变化。"
            )
        else:
            observation = f"{metric_name}在当前期和基线期均没有可用数据。"
        findings = [
            AnalysisFinding(
                finding_type=FindingKind.OBSERVATION,
                title="期间变化",
                statement=observation,
                evidence_refs=query_evidence_refs,
                data={
                    "current": current_value,
                    "baseline": baseline_value,
                    "delta": delta,
                },
            )
        ]
        if contributions:
            top = contributions[0]
            share_text = (
                f"，贡献占比 {top.contribution_share * 100:.1f}%"
                if top.contribution_share is not None
                else ""
            )
            calculation_evidence = Evidence(
                evidence_id=str(uuid4()),
                evidence_type=EvidenceType.CALCULATION,
                calculation_id=f"contribution:{analysis_run_id}",
                metric_versions=[
                    VersionedRef(
                        resource_type="metric",
                        resource_id=metric.metric_id,
                        version=metric.version,
                    )
                ],
                summary=(
                    f"维度 {dimension_name} 的确定性贡献计算，主导成员为 "
                    f"{top.dimension_value}"
                ),
            )
            evidence.append(calculation_evidence)
            findings.append(
                AnalysisFinding(
                    finding_type=FindingKind.CALCULATION,
                    title="最大维度驱动",
                    statement=(
                        f"{dimension_name}={top.dimension_value} 的变化为 "
                        f"{top.delta:.2f}{share_text}。"
                    ),
                    evidence_refs=[
                        calculation_evidence.evidence_id,
                        *query_evidence_refs,
                    ],
                    data=top.model_dump(mode="json"),
                )
            )
            findings.append(
                AnalysisFinding(
                    finding_type=FindingKind.CONCLUSION,
                    title="初步结论",
                    statement=(
                        f"当前差异主要来自 {dimension_name}={top.dimension_value}。"
                        "该结论描述确定性贡献，不构成因果判断。"
                    ),
                    evidence_refs=[
                        calculation_evidence.evidence_id,
                        *query_evidence_refs,
                    ],
                )
            )
        limitations = [
            "贡献分析只描述所选维度下可验证的数值变化。",
            "原因假设需要结合业务知识和外部证据进一步验证。",
        ]
        if not current_has_data:
            limitations.append("当前期没有可用数据，未计算期间变化。")
        if not baseline_has_data:
            limitations.append("基线期没有可用数据，未计算期间变化。")
        if len(values) > request.top_n:
            limitations.append(f"结果仅展示变化最大的前 {request.top_n} 个维度成员。")
        if not additive:
            limitations.append("该指标不满足可加性，贡献占比不参与计算。")
        return AnalysisResult(
            analysis_run_id=analysis_run_id,
            title=f"{metric_name} · {dimension_name}对比分析",
            metric_id=request.metric_id,
            dimension=dimension_name,
            current_value=current_value,
            baseline_value=baseline_value,
            delta=delta,
            growth_rate=growth_rate,
            contributions=contributions,
            evidence=evidence,
            findings=findings,
            limitations=limitations,
            created_at=utc_now(),
        )

    def _run_period(
        self,
        request: ComparisonRequest,
        time_range: object,
        principal: Principal | None,
    ) -> ResultSet:
        from bi_contracts import TimeRange

        if not isinstance(time_range, TimeRange):
            raise ValueError("time_range must be a TimeRange")
        spec = QuerySpec(
            model_ids=[ModelRef(model_id=request.model_id)],
            metrics=[
                MetricRef(
                    metric_id=request.metric_id,
                    version=request.metric_version,
                )
            ],
            dimensions=[request.dimension],
            filters=request.filters,
            time_range=time_range,
            limit=1000,
        )
        return self._query_service.execute(
            spec,
            requested_by=principal.user_id if principal else None,
            principal=principal,
        )

    def _run_total(
        self,
        request: ComparisonRequest,
        time_range: object,
        principal: Principal | None,
    ) -> tuple[float | None, str]:
        from bi_contracts import TimeRange

        if not isinstance(time_range, TimeRange):
            raise ValueError("time_range must be a TimeRange")
        spec = QuerySpec(
            model_ids=[ModelRef(model_id=request.model_id)],
            metrics=[
                MetricRef(
                    metric_id=request.metric_id,
                    version=request.metric_version,
                )
            ],
            dimensions=[],
            filters=request.filters,
            time_range=time_range,
            limit=1,
        )
        result = self._query_service.execute(
            spec,
            requested_by=principal.user_id if principal else None,
            principal=principal,
        )
        value = result.rows[0].get(request.metric_id) if result.rows else None
        return (None if value is None else _as_float(value)), result.query_run_id


class ReportService:
    """Generate and persist a traceable report from deterministic analysis."""

    def __init__(self, engine: Engine, analysis_service: AnalysisService) -> None:
        self.engine = engine
        self._analysis = analysis_service
        metadata.create_all(engine)

    def generate(
        self,
        request: ReportGenerateRequest,
        *,
        owner: str | None,
        principal: Principal | None,
    ) -> ReportDocument:
        analysis = self._analysis.compare(request.analysis, principal=principal)
        contribution_lines = [
            (
                f"{item.dimension_value}：变化 {item.delta:.2f}，"
                f"当前 {item.current_value:.2f}，基线 {item.baseline_value:.2f}"
            )
            for item in analysis.contributions
        ]
        query_evidence_refs = [
            item.evidence_id
            for item in analysis.evidence
            if item.evidence_type is EvidenceType.QUERY_RESULT
        ]
        sections = [
            ReportSection(
                heading="核心结论",
                content=analysis.findings[0].statement,
                evidence_refs=analysis.findings[0].evidence_refs,
            ),
            ReportSection(
                heading="维度贡献",
                content="\n".join(contribution_lines) or "没有可展示的维度贡献。",
                evidence_refs=query_evidence_refs,
            ),
            ReportSection(
                heading="方法与局限",
                content="\n".join(analysis.limitations),
                evidence_refs=[],
            ),
        ]
        document = ReportDocument(
            report_id=str(uuid4()),
            title=request.title,
            description=request.description,
            owner=owner,
            analysis=analysis,
            sections=sections,
            created_at=utc_now(),
        )
        _validate_report_evidence(document)
        with Session(self.engine) as session:
            session.execute(
                analysis_reports.insert().values(
                    report_id=document.report_id,
                    title=document.title,
                    description=document.description,
                    owner=document.owner,
                    analysis=document.analysis.model_dump(mode="json"),
                    sections=[
                        item.model_dump(mode="json") for item in document.sections
                    ],
                    created_at=document.created_at,
                )
            )
            session.commit()
        return document

    def get(self, report_id: str) -> ReportDocument:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    analysis_reports.select().where(
                        analysis_reports.c.report_id == report_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NotFoundError(
                "report_not_found",
                f"Report {report_id} not found",
            )
        return ReportDocument.model_validate(
            {
                "report_id": row["report_id"],
                "title": row["title"],
                "description": row["description"],
                "owner": row["owner"],
                "analysis": row["analysis"],
                "sections": row["sections"],
                "created_at": row["created_at"],
            }
        )

    def list(self, *, owner: str | None = None) -> list[ReportDocument]:
        query = analysis_reports.select().order_by(analysis_reports.c.created_at.desc())
        if owner is not None:
            query = query.where(analysis_reports.c.owner == owner)
        with Session(self.engine) as session:
            rows = session.execute(query).mappings().all()
        return [self.get(str(row["report_id"])) for row in rows]


def _has_metric_value(result: ResultSet, metric_field: str) -> bool:
    return any(row.get(metric_field) is not None for row in result.rows)


def _dimension_values(
    result: ResultSet,
    dimension_field: str,
    metric_field: str,
) -> dict[str, float]:
    values: dict[str, float] = {}
    for row in result.rows:
        key = str(row.get(dimension_field, ""))
        values[key] = _as_float(row.get(metric_field, 0.0))
    return values


def _query_evidence(
    result: ResultSet | str,
    metric_id: str,
    metric_version: int,
    *,
    summary: str,
) -> Evidence:
    query_run_id = result if isinstance(result, str) else result.query_run_id
    return Evidence(
        evidence_id=str(uuid4()),
        evidence_type=EvidenceType.QUERY_RESULT,
        query_run_id=query_run_id,
        metric_versions=[
            VersionedRef(
                resource_type="metric",
                resource_id=metric_id,
                version=metric_version,
            )
        ],
        summary=summary,
    )


def _validate_report_evidence(document: ReportDocument) -> None:
    known = {item.evidence_id for item in document.analysis.evidence}
    for finding in document.analysis.findings:
        unknown = set(finding.evidence_refs) - known
        if unknown:
            raise BiAgentError(
                "unknown_evidence_reference",
                "Analysis finding references unknown evidence: "
                + ", ".join(sorted(unknown)),
                status_code=422,
            )


def _ratio(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 10)


def _as_float(value: object) -> float:
    if isinstance(value, (int, float, str)):
        return round(float(value), 10)
    return 0.0


def _is_additive(
    metric: MetricVersion,
    catalog: SemanticCatalog,
    *,
    seen: set[str],
) -> bool:
    marker = f"{metric.metric_id}@{metric.version}"
    if marker in seen:
        return False
    seen.add(marker)
    definition = metric.definition
    if definition.metric_type is MetricType.ATOMIC:
        return definition.aggregation in {
            MetricAggregation.SUM,
            MetricAggregation.COUNT,
            MetricAggregation.COUNT_DISTINCT,
        }
    if definition.metric_type is MetricType.DERIVED:
        return all(
            _is_additive(
                catalog.get_metric(base.metric_id, base.version),
                catalog,
                seen=set(seen),
            )
            for base in definition.base_metrics
        )
    return False
