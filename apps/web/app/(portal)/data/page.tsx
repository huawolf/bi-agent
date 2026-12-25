"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { getSavedView, getSavedViews, runQuery } from "@/lib/api";
import type { ResultSet, SavedView } from "@/lib/types";

import { ChartRenderer, DataTable } from "@/components/chart-renderer";
import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

export default function MyDataPage() {
  const [views, setViews] = useState<SavedView[]>([]);
  const [selected, setSelected] = useState<SavedView>();
  const [result, setResult] = useState<ResultSet>();
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [error, setError] = useState<string>();

  useEffect(() => {
    async function load() {
      try {
        const items = await getSavedViews();
        setViews(items);
        if (items[0]) await openView(items[0]);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "我的数据加载失败");
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, []);

  const filtered = useMemo(() => {
    const keyword = search.trim().toLowerCase();
    if (!keyword) return views;
    return views.filter((view) =>
      [view.name, view.description, ...view.metric_versions.map((item) => item.metric_id)]
        .join(" ")
        .toLowerCase()
        .includes(keyword),
    );
  }, [search, views]);

  async function openView(view: SavedView) {
    setPreviewLoading(true);
    setError(undefined);
    try {
      const fresh = await getSavedView(view.view_id);
      const freshResult = await runQuery(fresh.query_spec);
      setSelected(fresh);
      setResult(freshResult);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "视图执行失败");
    } finally {
      setPreviewLoading(false);
    }
  }

  if (loading) return <PageLoading label="正在加载我的数据..." />;

  const metricCount = new Set(views.flatMap((view) => view.metric_versions.map((item) => item.metric_id))).size;

  return (
    <div className="page-stack">
      <PageHeader
        actions={
          <Link className="button button-primary" href="/analysis">
            <Icon name="analysis" size={16} />
            新建分析
          </Link>
        }
        description="集中管理从分析对话中保存的图表、查询条件和指标版本，打开时重新校验权限并执行。"
        eyebrow="MY DATA"
        title="我的数据"
      />

      {error ? <InlineError message={error} /> : null}

      <section className="summary-row">
        <SummaryItem icon="data" label="已保存视图" value={views.length} />
        <SummaryItem icon="metrics" label="涉及指标" value={metricCount} />
        <SummaryItem icon="database" label="取数方式" value="语义查询" />
        <SummaryItem icon="check" label="权限状态" value="实时校验" />
      </section>

      <section className="split-workspace">
        <div className="asset-browser-card">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">SAVED VIEWS</span>
              <h2>我的分析结果</h2>
            </div>
            <span className="count-badge">{filtered.length} 项</span>
          </div>
          <div className="search-field">
            <Icon name="search" size={17} />
            <input
              onChange={(event) => setSearch(event.target.value)}
              placeholder="搜索视图名称、说明或指标"
              value={search}
            />
          </div>

          {filtered.length ? (
            <div className="my-data-list">
              {filtered.map((view) => (
                <button
                  className={`my-data-item${selected?.view_id === view.view_id ? " active" : ""}`}
                  key={view.view_id}
                  onClick={() => void openView(view)}
                  type="button"
                >
                  <span className={`view-type-icon ${view.chart_spec.chart_type}`}>
                    <Icon name={view.chart_spec.chart_type === "line" ? "analysis" : "chart"} size={18} />
                  </span>
                  <span className="my-data-copy">
                    <strong>{view.name}</strong>
                    <small>{view.description || view.chart_spec.title}</small>
                    <span>
                      {view.metric_versions.map((item) => item.citation).join(" · ") || "语义查询"}
                    </span>
                  </span>
                  <Icon name="arrow" size={16} />
                </button>
              ))}
            </div>
          ) : (
            <div className="compact-empty">
              <span>
                <Icon name="data" size={22} />
              </span>
              <strong>{search ? "没有匹配的数据" : "还没有保存任何分析"}</strong>
              <p>{search ? "调整关键词后再试。" : "在分析工作台运行问题后，将结果保存到我的数据。"}</p>
            </div>
          )}
        </div>

        <div className="preview-card">
          {selected && result ? (
            <>
              <div className="preview-heading">
                <div>
                  <span className="section-kicker">LIVE PREVIEW</span>
                  <h2>{selected.name}</h2>
                  <p>{selected.description || selected.chart_spec.title}</p>
                </div>
                {previewLoading ? <span className="loading-pip" /> : <span className="live-badge"><i />实时结果</span>}
              </div>
              <div className="preview-meta">
                <span>语义版本 {result.metric_versions[0]?.citation ?? "—"}</span>
                <span>执行耗时 {result.execution_time_ms} ms</span>
                <span>{result.rows.length} 行结果</span>
              </div>
              <ChartRenderer chart={selected.chart_spec} rows={result.rows} />
              <DataTable
                columns={result.columns}
                rows={result.rows}
                totalRows={result.total_rows}
                truncated={result.truncated}
              />
            </>
          ) : (
            <div className="preview-placeholder">
              <Icon name="chart" size={31} />
              <strong>选择一项数据查看</strong>
              <span>将重新执行语义查询并展示最新结果</span>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

function SummaryItem({
  icon,
  label,
  value,
}: {
  icon: "data" | "metrics" | "database" | "check";
  label: string;
  value: string | number;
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
