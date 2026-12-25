"""Persist declared and runtime-derived lineage edges."""

from collections import deque

from bi_contracts import (
    DashboardVersion,
    DataProductVersion,
    LineageEdge,
    LineageEvidenceType,
    LineageGraph,
    LineageNode,
    LineageNodeType,
    MetricVersion,
    ReportDocument,
    Robot,
    SavedView,
    SemanticModelVersion,
    TransformationModel,
)
from sqlalchemy import JSON, Column, MetaData, String, Table
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

lineage_nodes = Table(
    "lineage_nodes",
    metadata,
    Column("node_id", String(256), primary_key=True),
    Column("node_type", String(32), nullable=False),
    Column("name", String(256), nullable=False),
    Column("metadata", JSON, nullable=False),
)
lineage_edges = Table(
    "lineage_edges",
    metadata,
    Column("source_id", String(256), primary_key=True),
    Column("target_id", String(256), primary_key=True),
    Column("evidence_type", String(32), primary_key=True),
    Column("evidence", String(512), nullable=False),
)


class LineageService:
    """Maintain a graph that explicitly records how each edge was obtained."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def upsert_node(
        self,
        node: LineageNode,
    ) -> LineageNode:
        with Session(self.engine) as session:
            current = (
                session.execute(
                    lineage_nodes.select().where(
                        lineage_nodes.c.node_id == node.node_id
                    )
                )
                .mappings()
                .one_or_none()
            )
            if current is None:
                session.execute(
                    lineage_nodes.insert().values(
                        node_id=node.node_id,
                        node_type=node.node_type.value,
                        name=node.name,
                        metadata=node.metadata,
                    )
                )
            else:
                session.execute(
                    lineage_nodes.update()
                    .where(lineage_nodes.c.node_id == node.node_id)
                    .values(
                        node_type=node.node_type.value,
                        name=node.name,
                        metadata=node.metadata,
                    )
                )
            session.commit()
        return node

    def add_edge(self, edge: LineageEdge) -> LineageEdge:
        with Session(self.engine) as session:
            current = (
                session.execute(
                    lineage_edges.select().where(
                        (lineage_edges.c.source_id == edge.source_id)
                        & (lineage_edges.c.target_id == edge.target_id)
                        & (lineage_edges.c.evidence_type == edge.evidence_type.value)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if current is None:
                session.execute(
                    lineage_edges.insert().values(
                        source_id=edge.source_id,
                        target_id=edge.target_id,
                        evidence_type=edge.evidence_type.value,
                        evidence=edge.evidence,
                    )
                )
                session.commit()
        return edge

    def record_semantic_model(self, model: SemanticModelVersion) -> None:
        definition = model.definition
        table_id = table_node_id(definition.table_name)
        model_node_id = semantic_model_node_id(definition.model_id)
        self.upsert_node(
            LineageNode(
                node_id=table_id,
                node_type=LineageNodeType.TABLE,
                name=definition.table_name,
                metadata={"dataset": definition.dataset_name},
            )
        )
        self.upsert_node(
            LineageNode(
                node_id=model_node_id,
                node_type=LineageNodeType.SEMANTIC_MODEL,
                name=definition.name,
                metadata={"version": model.version},
            )
        )
        self.add_edge(
            LineageEdge(
                source_id=table_id,
                target_id=model_node_id,
                evidence_type=LineageEvidenceType.DECLARED,
                evidence=f"semantic_model:{definition.model_id}@{model.version}",
            )
        )

    def record_metric(self, metric: MetricVersion) -> None:
        model_node_id = semantic_model_node_id(metric.definition.model_id)
        metric_node_id = metric_node_id_for(metric.metric_id)
        self.upsert_node(
            LineageNode(
                node_id=metric_node_id,
                node_type=LineageNodeType.METRIC,
                name=metric.definition.name,
                metadata={
                    "version": metric.version,
                    "model_id": metric.definition.model_id,
                },
            )
        )
        self.add_edge(
            LineageEdge(
                source_id=model_node_id,
                target_id=metric_node_id,
                evidence_type=LineageEvidenceType.DECLARED,
                evidence=f"metric:{metric.metric_id}@{metric.version}",
            )
        )
        for base in metric.definition.base_metrics:
            self.add_edge(
                LineageEdge(
                    source_id=metric_node_id_for(base.metric_id),
                    target_id=metric_node_id,
                    evidence_type=LineageEvidenceType.DECLARED,
                    evidence=f"base_metric:{base.metric_id}@{base.version}",
                )
            )

    def record_transformation(self, model: TransformationModel) -> None:
        transformation_node_id = f"transformation:{model.transformation_id}"
        output_node_id = table_node_id(model.output_table)
        self.upsert_node(
            LineageNode(
                node_id=transformation_node_id,
                node_type=LineageNodeType.TRANSFORMATION,
                name=model.name,
                metadata={"output_table": model.output_table},
            )
        )
        self.upsert_node(
            LineageNode(
                node_id=output_node_id,
                node_type=LineageNodeType.TABLE,
                name=model.output_table,
                metadata={"materialized": True},
            )
        )
        for input_table in model.input_tables:
            self.upsert_node(
                LineageNode(
                    node_id=table_node_id(input_table),
                    node_type=LineageNodeType.TABLE,
                    name=input_table,
                )
            )
            self.add_edge(
                LineageEdge(
                    source_id=table_node_id(input_table),
                    target_id=transformation_node_id,
                    evidence_type=LineageEvidenceType.SQL_PARSED,
                    evidence=model.sql_text[:500],
                )
            )
        self.add_edge(
            LineageEdge(
                source_id=transformation_node_id,
                target_id=output_node_id,
                evidence_type=LineageEvidenceType.RUNTIME,
                evidence=f"materialization:{model.transformation_id}",
            )
        )

    def record_saved_view(self, view: SavedView) -> None:
        view_node_id = f"chart:{view.view_id}"
        self.upsert_node(
            LineageNode(
                node_id=view_node_id,
                node_type=LineageNodeType.CHART,
                name=view.name,
                metadata={"query_run_id": view.query_run_id},
            )
        )
        for metric in view.metric_versions:
            self.add_edge(
                LineageEdge(
                    source_id=metric_node_id_for(metric.metric_id),
                    target_id=view_node_id,
                    evidence_type=LineageEvidenceType.DECLARED,
                    evidence=f"saved_view:{view.view_id}",
                )
            )

    def record_dashboard(self, dashboard: DashboardVersion) -> None:
        dashboard_node_id = f"dashboard:{dashboard.dashboard_id}"
        self.upsert_node(
            LineageNode(
                node_id=dashboard_node_id,
                node_type=LineageNodeType.DASHBOARD,
                name=dashboard.name,
                metadata={"version": dashboard.version},
            )
        )
        for widget in dashboard.widgets:
            self.add_edge(
                LineageEdge(
                    source_id=f"chart:{widget.view_id}",
                    target_id=dashboard_node_id,
                    evidence_type=LineageEvidenceType.DECLARED,
                    evidence=f"dashboard:{dashboard.dashboard_id}@{dashboard.version}",
                )
            )

    def record_report(self, report: ReportDocument) -> None:
        report_node_id = f"report:{report.report_id}"
        self.upsert_node(
            LineageNode(
                node_id=report_node_id,
                node_type=LineageNodeType.REPORT,
                name=report.title,
                metadata={
                    "evidence_run_ids": [
                        ref
                        for finding in report.analysis.findings
                        for ref in finding.evidence_refs
                    ]
                },
            )
        )
        self.add_edge(
            LineageEdge(
                source_id=metric_node_id_for(report.analysis.metric_id),
                target_id=report_node_id,
                evidence_type=LineageEvidenceType.DECLARED,
                evidence=f"report:{report.report_id}",
            )
        )

    def record_data_product(self, product: DataProductVersion) -> None:
        product_node_id = f"data_product:{product.product_id}"
        self.upsert_node(
            LineageNode(
                node_id=product_node_id,
                node_type=LineageNodeType.DATA_PRODUCT,
                name=product.definition.name,
                metadata={"version": product.version},
            )
        )
        for resource in product.definition.resources:
            self.add_edge(
                LineageEdge(
                    source_id=_resource_node_id(
                        resource.resource_type,
                        resource.resource_id,
                    ),
                    target_id=product_node_id,
                    evidence_type=LineageEvidenceType.DECLARED,
                    evidence=f"product:{product.product_id}@{product.version}",
                )
            )

    def record_robot(self, robot: Robot) -> None:
        robot_node_id = f"robot:{robot.robot_id}"
        self.upsert_node(
            LineageNode(
                node_id=robot_node_id,
                node_type=LineageNodeType.ROBOT,
                name=robot.definition.name,
                metadata={"capability": robot.definition.capability.value},
            )
        )
        query_spec = robot.definition.query_spec
        if query_spec is not None:
            for metric in query_spec.metrics:
                self.add_edge(
                    LineageEdge(
                        source_id=metric_node_id_for(metric.metric_id),
                        target_id=robot_node_id,
                        evidence_type=LineageEvidenceType.DECLARED,
                        evidence=f"robot:{robot.robot_id}",
                    )
                )

    def graph(
        self,
        *,
        node_id: str | None = None,
        depth: int = 3,
    ) -> LineageGraph:
        with Session(self.engine) as session:
            node_rows = session.execute(lineage_nodes.select()).mappings().all()
            edge_rows = session.execute(lineage_edges.select()).mappings().all()
        all_nodes = [
            LineageNode(
                node_id=row["node_id"],
                node_type=row["node_type"],
                name=row["name"],
                metadata=dict(row["metadata"] or {}),
            )
            for row in node_rows
        ]
        all_edges = [
            LineageEdge(
                source_id=row["source_id"],
                target_id=row["target_id"],
                evidence_type=row["evidence_type"],
                evidence=row["evidence"],
            )
            for row in edge_rows
        ]
        if node_id is None:
            return LineageGraph(nodes=all_nodes, edges=all_edges)

        adjacency: dict[str, set[str]] = {}
        for edge in all_edges:
            adjacency.setdefault(edge.source_id, set()).add(edge.target_id)
            adjacency.setdefault(edge.target_id, set()).add(edge.source_id)
        visited: set[str] = {node_id}
        queue: deque[tuple[str, int]] = deque([(node_id, 0)])
        while queue:
            current, current_depth = queue.popleft()
            if current_depth >= depth:
                continue
            for neighbor in adjacency.get(current, set()):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append((neighbor, current_depth + 1))
        return LineageGraph(
            nodes=[node for node in all_nodes if node.node_id in visited],
            edges=[
                edge
                for edge in all_edges
                if edge.source_id in visited and edge.target_id in visited
            ],
        )


def table_node_id(table_name: str) -> str:
    return f"table:{table_name}"


def semantic_model_node_id(model_id: str) -> str:
    return f"semantic_model:{model_id}"


def metric_node_id_for(metric_id: str) -> str:
    return f"metric:{metric_id}"


def _resource_node_id(resource_type: str, resource_id: str) -> str:
    return f"{resource_type}:{resource_id}"
