"use client";

import { useEffect, useMemo, useState } from "react";

import {
  getCatalogSnapshot,
  getDataSources,
  getLineageGraph,
  getSemanticModels,
  syncCatalog,
} from "@/lib/api";
import type {
  CatalogSnapshot,
  CatalogTable,
  DataSource,
  LineageGraph,
  SemanticModelVersion,
} from "@/lib/types";

import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

type CatalogTab = "schema" | "semantic" | "lineage";

export default function CatalogPage() {
  const [sources, setSources] = useState<DataSource[]>([]);
  const [selectedSourceId, setSelectedSourceId] = useState<string>();
  const [snapshot, setSnapshot] = useState<CatalogSnapshot>();
  const [selectedTableName, setSelectedTableName] = useState<string>();
  const [models, setModels] = useState<SemanticModelVersion[]>([]);
  const [lineage, setLineage] = useState<LineageGraph>({ nodes: [], edges: [] });
  const [tab, setTab] = useState<CatalogTab>("schema");
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string>();

  useEffect(() => {
    async function load() {
      try {
        const [sourceItems, modelItems, graph] = await Promise.all([
          getDataSources(),
          getSemanticModels(),
          getLineageGraph(),
        ]);
        setSources(sourceItems);
        setModels(modelItems);
        setLineage(graph);
        if (sourceItems[0]) {
          setSelectedSourceId(sourceItems[0].data_source_id);
          const sourceSnapshot = await getCatalogSnapshot(sourceItems[0].data_source_id);
          setSnapshot(sourceSnapshot);
          setSelectedTableName(sourceSnapshot.tables[0]?.table_name);
        }
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "数据目录加载失败");
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, []);

  const selectedTable = snapshot?.tables.find(
    (table) => table.table_name === selectedTableName,
  ) ?? snapshot?.tables[0];
  const columnCount = useMemo(
    () => snapshot?.tables.reduce((sum, table) => sum + table.columns.length, 0) ?? 0,
    [snapshot],
  );

  async function selectSource(source: DataSource) {
    setSelectedSourceId(source.data_source_id);
    setError(undefined);
    try {
      const sourceSnapshot = await getCatalogSnapshot(source.data_source_id);
      setSnapshot(sourceSnapshot);
      setSelectedTableName(sourceSnapshot.tables[0]?.table_name);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "目录快照加载失败");
    }
  }

  async function refreshCatalog() {
    if (!selectedSourceId) return;
    setSyncing(true);
    setError(undefined);
    try {
      setSnapshot(await syncCatalog(selectedSourceId));
      setLineage(await getLineageGraph());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "目录同步失败");
    } finally {
      setSyncing(false);
    }
  }

  if (loading) return <PageLoading label="正在读取数据资产..." />;

  return (
    <div className="page-stack">
      <PageHeader
        actions={
          <button
            className="button button-secondary"
            disabled={syncing || !selectedSourceId}
            onClick={() => void refreshCatalog()}
            type="button"
          >
            <Icon name="refresh" size={16} />
            {syncing ? "同步中..." : "同步目录"}
          </button>
        }
        description="查看数据源、表结构、语义模型映射和端到端资产血缘。"
        eyebrow="DATA CATALOG"
        title="数据目录"
      />
      {error ? <InlineError message={error} /> : null}

      <section className="summary-row">
        <CatalogStat icon="database" label="数据源" value={sources.length} />
        <CatalogStat icon="table" label="数据表" value={snapshot?.tables.length ?? 0} />
        <CatalogStat icon="catalog" label="字段总数" value={columnCount} />
        <CatalogStat icon="lineage" label="血缘节点" value={lineage.nodes.length} />
      </section>

      <section className="source-selector">
        {sources.map((source) => (
          <button
            className={selectedSourceId === source.data_source_id ? "active" : ""}
            key={source.data_source_id}
            onClick={() => void selectSource(source)}
            type="button"
          >
            <span className="source-kind">{source.kind.toUpperCase()}</span>
            <div>
              <strong>{source.name}</strong>
              <small>{source.connection_ref}</small>
            </div>
            <span className="source-state">
              <i />
              {source.snapshot_version ? `快照 v${source.snapshot_version}` : "待同步"}
            </span>
          </button>
        ))}
      </section>

      <div className="catalog-tabs">
        <button className={tab === "schema" ? "active" : ""} onClick={() => setTab("schema")} type="button">
          <Icon name="table" size={16} />
          数据表结构
        </button>
        <button className={tab === "semantic" ? "active" : ""} onClick={() => setTab("semantic")} type="button">
          <Icon name="metrics" size={16} />
          语义模型
        </button>
        <button className={tab === "lineage" ? "active" : ""} onClick={() => setTab("lineage")} type="button">
          <Icon name="lineage" size={16} />
          数据血缘
        </button>
      </div>

      {tab === "schema" && snapshot ? (
        <section className="catalog-schema-layout">
          <div className="table-browser-card">
            <div className="compact-heading">
              <span>
                <small className="section-kicker">TABLES</small>
                <strong>{snapshot.data_source_id}</strong>
              </span>
              <em>v{snapshot.version}</em>
            </div>
            <div className="table-list">
              {snapshot.tables.map((table) => (
                <button
                  className={selectedTable?.table_name === table.table_name ? "active" : ""}
                  key={`${table.schema_name}.${table.table_name}`}
                  onClick={() => setSelectedTableName(table.table_name)}
                  type="button"
                >
                  <span>
                    <Icon name="table" size={17} />
                  </span>
                  <div>
                    <strong>{table.table_name}</strong>
                    <small>{table.schema_name}</small>
                  </div>
                  <em>{table.columns.length} 字段</em>
                </button>
              ))}
            </div>
          </div>

          <div className="schema-detail-card">
            {selectedTable ? <SchemaTable table={selectedTable} /> : null}
          </div>
        </section>
      ) : null}

      {tab === "semantic" ? (
        <section className="semantic-model-grid">
          {models.map((model) => (
            <article className="semantic-model-card" key={`${model.definition.model_id}-${model.version}`}>
              <div className="model-card-heading">
                <span className="model-icon">
                  <Icon name="product" size={21} />
                </span>
                <div>
                  <small>语义模型 · v{model.version}</small>
                  <h2>{model.definition.name}</h2>
                  <code>{model.definition.model_id}</code>
                </div>
                <span className="published-badge">已发布</span>
              </div>
              <p>{model.definition.description || "暂无模型说明。"}</p>
              <div className="model-mapping">
                <div>
                  <small>物理表</small>
                  <strong>{model.definition.table_name}</strong>
                </div>
                <div>
                  <small>数据集</small>
                  <strong>{model.definition.dataset_name}</strong>
                </div>
                <div>
                  <small>时间基准</small>
                  <strong>{model.definition.default_time_dimension}</strong>
                </div>
                <div>
                  <small>时区</small>
                  <strong>{model.definition.timezone}</strong>
                </div>
              </div>
              <div className="dimension-section">
                <div className="section-mini-heading">
                  <span>维度定义</span>
                  <small>{model.definition.dimensions.length} 个</small>
                </div>
                <div className="dimension-grid">
                  {model.definition.dimensions.map((dimension) => (
                    <div key={dimension.name}>
                      <strong>{dimension.description || dimension.name}</strong>
                      <code>{dimension.name}</code>
                      <small>{dimension.data_type}</small>
                    </div>
                  ))}
                </div>
              </div>
            </article>
          ))}
        </section>
      ) : null}

      {tab === "lineage" ? <LineageView graph={lineage} /> : null}
    </div>
  );
}

function SchemaTable({ table }: { table: CatalogTable }) {
  return (
    <>
      <div className="schema-heading">
        <div>
          <span className="section-kicker">TABLE SCHEMA</span>
          <h2>{table.schema_name}.{table.table_name}</h2>
        </div>
        <span className="count-badge">{table.columns.length} 个字段</span>
      </div>
      <div className="schema-columns">
        <div className="schema-row schema-header">
          <span>#</span>
          <span>字段名</span>
          <span>数据类型</span>
          <span>可空</span>
        </div>
        {table.columns.map((column) => (
          <div className="schema-row" key={column.name}>
            <span>{String(column.ordinal_position).padStart(2, "0")}</span>
            <strong>{column.name}</strong>
            <code>{column.data_type}</code>
            <span className={column.nullable ? "nullable" : "required"}>
              {column.nullable ? "YES" : "NO"}
            </span>
          </div>
        ))}
      </div>
    </>
  );
}

function LineageView({ graph }: { graph: LineageGraph }) {
  const groups = useMemo(() => {
    const order = ["datasource", "table", "semantic_model", "metric", "chart", "dashboard", "report", "data_product", "robot", "transformation"];
    const labels: Record<string, string> = {
      datasource: "数据源",
      table: "数据表",
      semantic_model: "语义模型",
      metric: "指标",
      chart: "图表",
      dashboard: "看板",
      report: "报告",
      data_product: "数据产品",
      robot: "数字 Agent",
      transformation: "转换模型",
    };
    return order
      .map((type) => ({ type, label: labels[type], nodes: graph.nodes.filter((node) => node.node_type === type) }))
      .filter((group) => group.nodes.length);
  }, [graph]);

  return (
    <section className="lineage-panel">
      <div className="card-heading compact-heading">
        <div>
          <span className="section-kicker">END-TO-END LINEAGE</span>
          <h2>资产加工链路</h2>
        </div>
        <span className="count-badge">{graph.edges.length} 条关系</span>
      </div>
      <div className="lineage-groups">
        {groups.map((group, index) => (
          <div className="lineage-group" key={group.type}>
            <div className="lineage-stage-heading">
              <span>{String(index + 1).padStart(2, "0")}</span>
              <strong>{group.label}</strong>
              <small>{group.nodes.length}</small>
            </div>
            <div className="lineage-node-list">
              {group.nodes.map((node) => (
                <article key={node.node_id}>
                  <span className={`lineage-node-icon ${node.node_type}`}>
                    <Icon name={lineageIcon(node.node_type)} size={16} />
                  </span>
                  <div>
                    <strong>{node.name}</strong>
                    <code>{node.node_id}</code>
                  </div>
                </article>
              ))}
            </div>
          </div>
        ))}
      </div>
      <div className="lineage-edge-summary">
        {graph.edges.slice(0, 8).map((edge, index) => (
          <div key={`${edge.source_id}-${edge.target_id}-${index}`}>
            <code>{edge.source_id}</code>
            <Icon name="arrow" size={14} />
            <code>{edge.target_id}</code>
            <span>{edge.evidence_type}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

function CatalogStat({
  icon,
  label,
  value,
}: {
  icon: "database" | "table" | "catalog" | "lineage";
  label: string;
  value: number;
}) {
  return (
    <article className="summary-card">
      <span className="summary-icon">
        <Icon name={icon} size={19} />
      </span>
      <div>
        <small>{label}</small>
        <strong>{value}</strong>
      </div>
    </article>
  );
}

function lineageIcon(type: string): "database" | "table" | "product" | "metrics" | "chart" | "dashboard" | "report" | "robot" | "refresh" {
  const icons: Record<string, "database" | "table" | "product" | "metrics" | "chart" | "dashboard" | "report" | "robot" | "refresh"> = {
    datasource: "database",
    table: "table",
    semantic_model: "product",
    metric: "metrics",
    chart: "chart",
    dashboard: "dashboard",
    report: "report",
    robot: "robot",
    transformation: "refresh",
  };
  return icons[type] ?? "product";
}
