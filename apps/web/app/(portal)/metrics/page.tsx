"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { getMetrics, getSemanticModels } from "@/lib/api";
import type { MetricVersion, SemanticModelVersion } from "@/lib/types";

import { Icon } from "@/components/icons";
import { MetricEditor } from "@/components/metric-editor";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

export default function MetricsPage() {
  const [metrics, setMetrics] = useState<MetricVersion[]>([]);
  const [models, setModels] = useState<SemanticModelVersion[]>([]);
  const [selectedId, setSelectedId] = useState<string>();
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<"all" | "atomic" | "derived">("all");
  const [loading, setLoading] = useState(true);
  const [editorOpen, setEditorOpen] = useState(false);
  const [error, setError] = useState<string>();

  useEffect(() => {
    Promise.all([getMetrics(), getSemanticModels()])
      .then(([items, modelItems]) => {
        setMetrics(items);
        setModels(modelItems);
        setSelectedId(items[0]?.metric_id);
      })
      .catch((cause: unknown) => {
        setError(cause instanceof Error ? cause.message : "指标中心加载失败");
      })
      .finally(() => setLoading(false));
  }, []);

  async function refreshMetrics() {
    const items = await getMetrics();
    setMetrics(items);
    setSelectedId(items[items.length - 1]?.metric_id);
  }

  const filtered = useMemo(() => {
    const keyword = search.trim().toLowerCase();
    return metrics.filter((metric) => {
      const typeMatches = typeFilter === "all" || metric.definition.metric_type === typeFilter;
      const textMatches =
        !keyword ||
        [
          metric.metric_id,
          metric.definition.name,
          metric.definition.description,
          metric.definition.domain ?? "",
          metric.definition.owner ?? "",
        ]
          .join(" ")
          .toLowerCase()
          .includes(keyword);
      return typeMatches && textMatches;
    });
  }, [metrics, search, typeFilter]);

  if (loading) return <PageLoading label="正在读取指标定义..." />;

  const selected = metrics.find((metric) => metric.metric_id === selectedId) ?? filtered[0];
  const atomicCount = metrics.filter((metric) => metric.definition.metric_type === "atomic").length;
  const derivedCount = metrics.length - atomicCount;
  const modelCount = new Set(metrics.map((metric) => metric.definition.model_id)).size;

  return (
    <div className="page-stack">
      <PageHeader
        actions={
          <>
            <button className="button button-secondary" onClick={() => setEditorOpen((value) => !value)} type="button">
              <Icon name="metrics" size={16} />
              {editorOpen ? "收起设计器" : "设计新指标"}
            </button>
            <Link className="button button-primary" href="/analysis">
              <Icon name="analysis" size={16} />
              用指标提问
            </Link>
          </>
        }
        description="统一浏览企业已发布指标、业务定义、计算表达式、依赖关系和版本信息。"
        eyebrow="METRIC GOVERNANCE"
        title="指标中心"
      />
      {error ? <InlineError message={error} /> : null}

      {editorOpen ? (
        <MetricEditor
          models={models}
          onClose={() => setEditorOpen(false)}
          onPublished={refreshMetrics}
        />
      ) : null}

      <section className="summary-row">
        <MetricStat label="已发布指标" value={metrics.length} icon="metrics" />
        <MetricStat label="原子指标" value={atomicCount} icon="database" />
        <MetricStat label="派生指标" value={derivedCount} icon="analysis" />
        <MetricStat label="所属模型" value={modelCount} icon="catalog" />
      </section>

      <section className="split-workspace metric-workspace">
        <div className="asset-browser-card">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">METRIC CATALOG</span>
              <h2>指标目录</h2>
            </div>
            <span className="count-badge">{filtered.length} 个</span>
          </div>
          <div className="search-field">
            <Icon name="search" size={17} />
            <input
              onChange={(event) => setSearch(event.target.value)}
              placeholder="搜索指标名称、业务解释或负责人"
              value={search}
            />
          </div>
          <div className="filter-tabs">
            {([
              ["all", "全部"],
              ["atomic", "原子指标"],
              ["derived", "派生指标"],
            ] as const).map(([value, label]) => (
              <button
                className={typeFilter === value ? "active" : ""}
                key={value}
                onClick={() => setTypeFilter(value)}
                type="button"
              >
                {label}
              </button>
            ))}
          </div>
          <div className="metric-list">
            {filtered.map((metric) => (
              <button
                className={`metric-list-item${selected?.metric_id === metric.metric_id ? " active" : ""}`}
                key={metric.metric_id}
                onClick={() => setSelectedId(metric.metric_id)}
                type="button"
              >
                <span className={`metric-type-icon ${metric.definition.metric_type}`}>
                  {metric.definition.metric_type === "derived" ? "D" : "A"}
                </span>
                <span className="metric-list-copy">
                  <strong>{metric.definition.name}</strong>
                  <small>{metric.metric_id}</small>
                  <span>{metric.definition.description || "暂无业务解释"}</span>
                </span>
                <em>v{metric.version}</em>
              </button>
            ))}
          </div>
        </div>

        <div className="metric-detail-card">
          {selected ? (
            <>
              <div className="metric-detail-header">
                <div>
                  <div className="tag-row">
                    <span className={`type-badge ${selected.definition.metric_type}`}>
                      {selected.definition.metric_type === "derived" ? "派生指标" : "原子指标"}
                    </span>
                    <span className="version-badge">Published · v{selected.version}</span>
                  </div>
                  <h2>{selected.definition.name}</h2>
                  <code>{selected.metric_id}</code>
                  <p>{selected.definition.description || "暂未填写业务解释。"}</p>
                </div>
                <span className="metric-detail-icon">
                  <Icon name="metrics" size={24} />
                </span>
              </div>

              <div className="definition-grid">
                <DefinitionItem label="所属语义模型" value={selected.definition.model_id} />
                <DefinitionItem label="业务域" value={selected.definition.domain ?? "未设置"} />
                <DefinitionItem label="负责人" value={selected.definition.owner ?? "未设置"} />
                <DefinitionItem label="审批人" value={selected.definition.approver ?? "未设置"} />
                <DefinitionItem label="单位" value={selected.definition.unit ?? "未设置"} />
                <DefinitionItem label="展示别名" value={selected.definition.display_name ?? selected.definition.name} />
                <DefinitionItem label="业务线" value={selected.definition.business_line ?? "未设置"} />
                <DefinitionItem label="指标等级" value={selected.definition.tier ?? "未设置"} />
                <DefinitionItem label="时间字段" value={selected.definition.time_dimension ?? "未设置"} />
                <DefinitionItem label="业务时区" value={selected.definition.timezone ?? "继承模型"} />
                <DefinitionItem label="精度" value={selected.definition.precision == null ? "未设置" : `${selected.definition.precision} 位`} />
                <DefinitionItem label="可加性" value={selected.definition.additivity} />
                <DefinitionItem label="空值规则" value={selected.definition.null_policy} />
              </div>

              <div className="formula-panel">
                <div className="section-mini-heading">
                  <span>计算定义</span>
                  <small>
                    {selected.definition.aggregation
                      ? `${selected.definition.aggregation.toUpperCase()} 聚合`
                      : "基于基础指标计算"}
                  </small>
                </div>
                <code>{selected.definition.expression}</code>
                {selected.definition.formula_description ? <p>{selected.definition.formula_description}</p> : null}
                {selected.definition.base_metrics.length ? (
                  <div className="dependency-row">
                    <span>基础指标</span>
                    {selected.definition.base_metrics.map((item) => (
                      <button
                        key={item.metric_id}
                        onClick={() => setSelectedId(item.metric_id)}
                        type="button"
                      >
                        {item.metric_id}
                        {item.version ? ` @ v${item.version}` : ""}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>

              {selected.definition.filters.length ? (
                <div className="filter-definition-panel">
                  <div className="section-mini-heading">
                    <span>内置过滤条件</span>
                    <small>{selected.definition.filters.length} 条</small>
                  </div>
                  {selected.definition.filters.map((filter, index) => (
                    <code key={`${filter.field}-${index}`}>
                      {filter.field} {filter.operator} {String(filter.value)}
                    </code>
                  ))}
                </div>
              ) : null}

              <div className="filter-definition-panel">
                <div className="section-mini-heading">
                  <span>维度兼容范围</span>
                  <small>{selected.definition.supported_dimensions.length || "模型默认"}</small>
                </div>
                <code>
                  {selected.definition.supported_dimensions.length
                    ? selected.definition.supported_dimensions.join(" · ")
                    : "允许使用语义模型中的全部合法维度"}
                </code>
              </div>

              <div className="metric-governance-note">
                <Icon name="check" size={17} />
                <div>
                  <strong>口径已固定</strong>
                  <p>所有分析、图表、报告和数字 Agent 都会引用该发布版本，历史结果可追溯。</p>
                </div>
              </div>
            </>
          ) : (
            <div className="preview-placeholder">
              <Icon name="metrics" size={28} />
              <strong>选择指标查看定义</strong>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

function MetricStat({
  icon,
  label,
  value,
}: {
  icon: "metrics" | "database" | "analysis" | "catalog";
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

function DefinitionItem({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <small>{label}</small>
      <strong>{value}</strong>
    </div>
  );
}
