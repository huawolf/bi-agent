"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

import {
  createDashboard,
  getCustomDashboard,
  getCustomDashboards,
  getSavedViews,
  publishDashboard,
  runQuery,
} from "@/lib/api";
import type {
  CustomDashboardDetail,
  CustomDashboardSummary,
  ResultSet,
  SavedView,
} from "@/lib/types";

import { ChartRenderer, DataTable } from "@/components/chart-renderer";
import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

type Visibility = "private" | "restricted" | "tenant";

const VISIBILITY_LABELS: Record<Visibility, string> = {
  private: "仅自己",
  restricted: "指定用户或用户组",
  tenant: "租户内符合权限的用户",
};

export default function CustomDashboardsPage() {
  const [dashboards, setDashboards] = useState<CustomDashboardSummary[]>([]);
  const [views, setViews] = useState<SavedView[]>([]);
  const [selectedId, setSelectedId] = useState<string>();
  const [detail, setDetail] = useState<CustomDashboardDetail>();
  const [results, setResults] = useState<Record<string, ResultSet>>({});
  const [loading, setLoading] = useState(true);
  const [viewLoading, setViewLoading] = useState(false);
  const [creatorOpen, setCreatorOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string>();

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [folder, setFolder] = useState("默认文件夹");
  const [visibility, setVisibility] = useState<Visibility>("tenant");
  const [audienceType, setAudienceType] = useState<"user" | "group">("user");
  const [audienceText, setAudienceText] = useState("");
  const [selectedViewIds, setSelectedViewIds] = useState<string[]>([]);

  useEffect(() => {
    async function load() {
      try {
        const [items, savedViews] = await Promise.all([
          getCustomDashboards(),
          getSavedViews(),
        ]);
        const editableItems = items.filter((item) => item.can_edit);
        setDashboards(editableItems);
        setViews(savedViews);
        if (editableItems[0]) await openDashboard(editableItems[0].dashboard_id);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "定制看板加载失败");
      } finally {
        setLoading(false);
      }
    }
    void load();
    // The initial loader opens the first dashboard after receiving the list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectedSummary = dashboards.find(
    (item) => item.dashboard_id === selectedId,
  );
  const accessibleWidgets = detail?.widgets.filter((item) => item.allowed) ?? [];
  const lockedWidgetCount = (detail?.widgets.length ?? 0) - accessibleWidgets.length;
  const folders = useMemo(
    () => Array.from(new Set(dashboards.map((item) => item.folder))),
    [dashboards],
  );

  async function refreshList() {
    setDashboards(
      (await getCustomDashboards()).filter((item) => item.can_edit),
    );
  }

  async function openDashboard(dashboardId: string) {
    setSelectedId(dashboardId);
    setViewLoading(true);
    setError(undefined);
    try {
      const fresh = await getCustomDashboard(dashboardId);
      setDetail(fresh);
      const executed = await Promise.allSettled(
        fresh.widgets
          .filter((item) => item.allowed && item.query_spec)
          .map(async (item) => ({
            viewId: item.widget.view_id,
            result: await runQuery(item.query_spec!),
          })),
      );
      const nextResults: Record<string, ResultSet> = {};
      for (const item of executed) {
        if (item.status === "fulfilled") {
          nextResults[item.value.viewId] = item.value.result;
        }
      }
      setResults(nextResults);
    } catch (cause) {
      setDetail(undefined);
      setError(cause instanceof Error ? cause.message : "看板打开失败");
    } finally {
      setViewLoading(false);
    }
  }

  async function submitDashboard(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || !selectedViewIds.length || creating) return;
    setCreating(true);
    setError(undefined);
    try {
      const audiences =
        visibility === "restricted"
          ? audienceText
              .split(/[,\n，]/)
              .map((item) => item.trim())
              .filter(Boolean)
              .map((subjectId) => ({
                subject_type: audienceType,
                subject_id: subjectId,
              }))
          : [];
      const draft = await createDashboard({
        name: name.trim(),
        description: description.trim(),
        folder: folder.trim() || "默认文件夹",
        visibility,
        audiences,
        widgets: selectedViewIds.map((viewId, index) => ({
          view_id: viewId,
          title: views.find((view) => view.view_id === viewId)?.name,
          column: (index % 2) * 6,
          row: Math.floor(index / 2) * 5,
          width: 6,
          height: 5,
        })),
      });
      const published = await publishDashboard(draft.dashboard_id, "首次发布");
      await refreshList();
      setCreatorOpen(false);
      setName("");
      setDescription("");
      setAudienceText("");
      setSelectedViewIds([]);
      await openDashboard(published.dashboard_id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "定制看板发布失败");
    } finally {
      setCreating(false);
    }
  }

  if (loading) return <PageLoading label="正在读取可管理的已发布看板..." />;

  return (
    <div className="page-stack custom-dashboard-page">
      <PageHeader
        actions={
          <button
            className="button button-primary"
            onClick={() => setCreatorOpen((value) => !value)}
            type="button"
          >
            <Icon name="dashboard" size={16} />
            {creatorOpen ? "收起创建区" : "发布定制看板"}
          </button>
        }
        description="创建和管理当前账号有权管理的已发布看板。能否进入每个人的数据大盘，由本人通过大盘设置决定。"
        eyebrow="DASHBOARD BUILDER"
        title="定制看板"
      />
      {error ? <InlineError message={error} /> : null}

      {creatorOpen ? (
        <form className="surface-card custom-dashboard-creator" onSubmit={(event) => void submitDashboard(event)}>
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">PUBLISH YOUR OWN BOARD</span>
              <h2>创建并发布定制看板</h2>
            </div>
            <span className="count-badge">{selectedViewIds.length} 个组件</span>
          </div>
          <div className="custom-dashboard-form-grid">
            <label>
              看板名称
              <input onChange={(event) => setName(event.target.value)} placeholder="例如：华东周度经营看板" value={name} />
            </label>
            <label>
              文件夹
              <input onChange={(event) => setFolder(event.target.value)} placeholder="默认文件夹" value={folder} />
            </label>
            <label className="wide-field">
              看板说明
              <input onChange={(event) => setDescription(event.target.value)} placeholder="说明看板服务的业务场景" value={description} />
            </label>
            <label>
              可见范围
              <select onChange={(event) => setVisibility(event.target.value as Visibility)} value={visibility}>
                {Object.entries(VISIBILITY_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            {visibility === "restricted" ? (
              <label>
                指定对象
                <span className="audience-field">
                  <select onChange={(event) => setAudienceType(event.target.value as "user" | "group")} value={audienceType}>
                    <option value="user">用户</option>
                    <option value="group">用户组</option>
                  </select>
                  <input onChange={(event) => setAudienceText(event.target.value)} placeholder={audienceType === "user" ? "用户账号，逗号分隔" : "用户组 ID，逗号分隔"} value={audienceText} />
                </span>
              </label>
            ) : null}
          </div>
          <div className="view-picker">
            <div className="section-mini-heading">
              <span>选择分析组件</span>
              <small>组件执行时重新校验数据权限</small>
            </div>
            <div className="view-picker-grid">
              {views.map((view) => {
                const selected = selectedViewIds.includes(view.view_id);
                return (
                  <button
                    className={selected ? "active" : ""}
                    key={view.view_id}
                    onClick={() => setSelectedViewIds((current) => selected ? current.filter((id) => id !== view.view_id) : [...current, view.view_id])}
                    type="button"
                  >
                    <span><Icon name={view.chart_spec.chart_type === "line" ? "analysis" : "chart"} size={17} /></span>
                    <div>
                      <strong>{view.name}</strong>
                      <small>{view.metric_versions.map((item) => item.metric_id).join(" · ") || "语义查询"}</small>
                    </div>
                    <i>{selected ? "✓" : "+"}</i>
                  </button>
                );
              })}
            </div>
          </div>
          <div className="creator-footer">
            <p>发布后生成一个版本。查看者仍需拥有组件涉及的指标和维度权限。</p>
            <button className="button button-primary" disabled={creating || !name.trim() || !selectedViewIds.length} type="submit">
              {creating ? "正在发布..." : "创建并发布"}
            </button>
          </div>
        </form>
      ) : null}

      <section className="custom-dashboard-layout">
        <aside className="asset-browser-card custom-dashboard-list">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">PUBLISHED VERSIONS</span>
              <h2>已发布看板</h2>
            </div>
            <span className="count-badge">{dashboards.length} 个</span>
          </div>
          <div className="folder-strip">
            {folders.map((item) => <span key={item}>{item}</span>)}
          </div>
          <div className="custom-dashboard-items">
            {dashboards.map((dashboard) => (
              <button
                className={selectedId === dashboard.dashboard_id ? "active" : ""}
                key={dashboard.dashboard_id}
                onClick={() => void openDashboard(dashboard.dashboard_id)}
                type="button"
              >
                <span className="custom-board-icon"><Icon name="dashboard" size={18} /></span>
                <span>
                  <strong>{dashboard.name}</strong>
                  <small>{dashboard.folder} · {dashboard.owner || "未知发布人"}</small>
                  <em>V{dashboard.version} · 已发布 · {dashboard.accessible_widget_count}/{dashboard.total_widget_count} 个组件可用</em>
                </span>
                <Icon name="arrow" size={15} />
              </button>
            ))}
            {!dashboards.length ? (
              <div className="compact-empty">
                <span><Icon name="dashboard" size={22} /></span>
                <strong>还没有发布看板</strong>
                <p>在这里组合保存的分析，或在数据 Agent 中直接发布一次分析看板。</p>
              </div>
            ) : null}
          </div>
        </aside>

        <div className="custom-dashboard-stage surface-card">
          {detail ? (
            <>
              <div className="custom-board-heading">
                <div>
                  <span className="section-kicker">PUBLISHED V{detail.dashboard.version}</span>
                  <h2>{detail.dashboard.name}</h2>
                  <p>{detail.dashboard.description || "暂无说明"}</p>
                </div>
                <div className="custom-board-meta">
                  <span>{VISIBILITY_LABELS[detail.dashboard.visibility]}</span>
                  <span>{accessibleWidgets.length} 个组件可查看</span>
                  {lockedWidgetCount ? <span className="locked-meta">{lockedWidgetCount} 个组件权限不足</span> : null}
                </div>
              </div>

              {viewLoading ? <div className="custom-board-loading"><span className="loading-spinner" /><span>正在按当前权限计算组件...</span></div> : null}

              <div className="custom-board-grid">
                {detail.widgets.map((widget) => (
                  <article
                    className={`custom-widget-card${widget.allowed ? "" : " locked"}`}
                    key={`${detail.dashboard.dashboard_id}-${widget.widget.view_id}`}
                    style={{ gridColumn: `span ${Math.max(4, widget.widget.width)}` }}
                  >
                    {widget.allowed && widget.chart_spec && results[widget.widget.view_id] ? (
                      <>
                        <div className="custom-widget-heading">
                          <div>
                            <strong>{widget.view_name || widget.widget.title}</strong>
                            <small>{results[widget.widget.view_id].rows.length} 行 · {results[widget.widget.view_id].execution_time_ms} ms</small>
                          </div>
                          <span className="live-badge"><i />实时</span>
                        </div>
                        <ChartRenderer
                          chart={widget.chart_spec}
                          compact
                          rows={results[widget.widget.view_id].rows}
                        />
                        <details className="custom-widget-data">
                          <summary>
                            查看全部 {results[widget.widget.view_id].rows.length} 行数据
                          </summary>
                          <DataTable
                            columns={results[widget.widget.view_id].columns}
                            compact
                            rows={results[widget.widget.view_id].rows}
                            totalRows={results[widget.widget.view_id].total_rows}
                            truncated={results[widget.widget.view_id].truncated}
                          />
                        </details>
                      </>
                    ) : (
                      <div className="locked-widget">
                        <span><Icon name="catalog" size={22} /></span>
                        <strong>此组件包含未授权的数据资产</strong>
                        <p>需要申请 {widget.denied_resources.length || 1} 项指标或维度权限后才能查看。</p>
                      </div>
                    )}
                  </article>
                ))}
              </div>
            </>
          ) : (
            <div className="preview-placeholder">
              <Icon name="dashboard" size={30} />
              <strong>选择一个定制看板</strong>
              <span>系统会按你的实时权限展示可见组件</span>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
