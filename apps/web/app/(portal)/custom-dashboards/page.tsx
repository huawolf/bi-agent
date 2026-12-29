"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {
  deleteCustomDashboard,
  getCustomDashboard,
  getCustomDashboards,
  getDashboardDraft,
  getMetrics,
  getSavedViews,
  getSemanticModels,
  runQuery,
} from "@/lib/api";
import type {
  CustomDashboardDetail,
  CustomDashboardSummary,
  DashboardDraft,
  MetricVersion,
  ResultSet,
  SavedView,
  SemanticModelVersion,
} from "@/lib/types";

import { ChartRenderer, DataTable } from "@/components/chart-renderer";
import { DashboardBuilder } from "@/components/dashboard-builder";
import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

type Visibility = "private" | "restricted" | "tenant";
type DashboardScope = "accessible" | "managed";

const VISIBILITY_LABELS: Record<Visibility, string> = {
  private: "仅自己",
  restricted: "指定用户或用户组",
  tenant: "租户内符合权限的用户",
};

type DashboardFolderOption = {
  count: number;
  name: string;
};

function filterDashboardList(
  dashboards: CustomDashboardSummary[],
  scope: DashboardScope,
  folder: string,
): CustomDashboardSummary[] {
  return dashboards.filter(
    (item) =>
      (scope === "accessible" || item.can_edit) &&
      (folder === "all" || item.folder === folder),
  );
}

function emptyDashboardCopy(
  accessibleCount: number,
  managedCount: number,
  scope: DashboardScope,
): { description: string; title: string } {
  if (accessibleCount === 0) {
    return {
      title: "还没有可访问的看板",
      description: "请等待管理员共享看板，也可以新建并发布自己的看板。",
    };
  }
  if (scope === "managed" && managedCount === 0) {
    return {
      title: "你还没有管理的看板",
      description: "切换到“全部可查看”浏览已授权共享的看板，或新建自己的看板。",
    };
  }
  return {
    title: "当前筛选下没有看板",
    description: "调整查看范围或文件夹后重试。",
  };
}

function DashboardCatalogControls({
  accessibleCount,
  folders,
  managedCount,
  onFolderChange,
  onScopeChange,
  scope,
  selectedFolder,
}: {
  accessibleCount: number;
  folders: DashboardFolderOption[];
  managedCount: number;
  onFolderChange: (folder: string) => void;
  onScopeChange: (scope: DashboardScope) => void;
  scope: DashboardScope;
  selectedFolder: string;
}) {
  const totalFolders = folders.reduce((sum, item) => sum + item.count, 0);

  return (
    <div className="custom-dashboard-controls">
      <div
        aria-label="看板范围"
        className="custom-dashboard-scope-switch"
        role="group"
      >
        <button
          aria-pressed={scope === "accessible"}
          onClick={() => onScopeChange("accessible")}
          type="button"
        >
          全部可查看
          <span>{accessibleCount}</span>
        </button>
        <button
          aria-pressed={scope === "managed"}
          onClick={() => onScopeChange("managed")}
          type="button"
        >
          我管理的
          <span>{managedCount}</span>
        </button>
      </div>
      <label className="custom-dashboard-folder-picker">
        <span>文件夹</span>
        <select
          aria-label="按文件夹筛选看板"
          onChange={(event) => onFolderChange(event.target.value)}
          value={selectedFolder}
        >
          <option value="all">全部文件夹（{totalFolders}）</option>
          {folders.map((folder) => (
            <option key={folder.name} value={folder.name}>
              {folder.name}（{folder.count}）
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

export default function CustomDashboardsPage() {
  const [accessibleDashboards, setAccessibleDashboards] = useState<
    CustomDashboardSummary[]
  >([]);
  const [scope, setScope] = useState<DashboardScope>("accessible");
  const [selectedFolder, setSelectedFolder] = useState("all");
  const [views, setViews] = useState<SavedView[]>([]);
  const [metrics, setMetrics] = useState<MetricVersion[]>([]);
  const [models, setModels] = useState<SemanticModelVersion[]>([]);
  const [selectedId, setSelectedId] = useState<string>();
  const [detail, setDetail] = useState<CustomDashboardDetail>();
  const [results, setResults] = useState<Record<string, ResultSet>>({});
  const [loading, setLoading] = useState(true);
  const [viewLoading, setViewLoading] = useState(false);
  const [draftLoading, setDraftLoading] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<{
    dashboardId: string;
    name: string;
    version: number;
  }>();
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string>();
  const deleteDialogRef = useRef<HTMLDialogElement>(null);
  const boardButtonRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const newBoardButtonRef = useRef<HTMLButtonElement>(null);
  const [builder, setBuilder] = useState<{
    key: number;
    draft?: DashboardDraft;
  }>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    async function load() {
      try {
        const [items, savedViews, metricItems, modelItems] = await Promise.all([
          getCustomDashboards(),
          getSavedViews(),
          getMetrics(),
          getSemanticModels(),
        ]);
        setAccessibleDashboards(items);
        setViews(savedViews);
        setMetrics(metricItems);
        setModels(modelItems);
        if (items[0]) await openDashboard(items[0].dashboard_id);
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

  useEffect(() => {
    const dialog = deleteDialogRef.current;
    if (deleteTarget && dialog && !dialog.open) dialog.showModal();
  }, [deleteTarget]);

  const accessibleWidgets = detail?.widgets.filter((item) => item.allowed) ?? [];
  const lockedWidgetCount = (detail?.widgets.length ?? 0) - accessibleWidgets.length;
  const managedDashboards = useMemo(
    () => accessibleDashboards.filter((item) => item.can_edit),
    [accessibleDashboards],
  );
  const scopedDashboards = useMemo(
    () => (scope === "managed" ? managedDashboards : accessibleDashboards),
    [accessibleDashboards, managedDashboards, scope],
  );
  const folders = useMemo<DashboardFolderOption[]>(() => {
    const counts = new Map<string, number>();
    for (const dashboard of scopedDashboards) {
      counts.set(dashboard.folder, (counts.get(dashboard.folder) ?? 0) + 1);
    }
    return Array.from(counts, ([name, count]) => ({ name, count }));
  }, [scopedDashboards]);
  const visibleDashboards = useMemo(
    () => filterDashboardList(accessibleDashboards, scope, selectedFolder),
    [accessibleDashboards, scope, selectedFolder],
  );

  async function refreshList() {
    const items = await getCustomDashboards();
    setAccessibleDashboards(items);
    return items;
  }

  function ensureVisibleSelection(
    nextScope: DashboardScope,
    nextFolder: string,
    items = accessibleDashboards,
  ) {
    const candidates = filterDashboardList(items, nextScope, nextFolder);
    if (selectedId && candidates.some((item) => item.dashboard_id === selectedId)) {
      return;
    }
    if (candidates[0]) {
      void openDashboard(candidates[0].dashboard_id);
      return;
    }
    setSelectedId(undefined);
    setDetail(undefined);
    setResults({});
  }

  function changeScope(nextScope: DashboardScope) {
    const nextScoped =
      nextScope === "managed" ? managedDashboards : accessibleDashboards;
    const validFolders = new Set(nextScoped.map((item) => item.folder));
    const nextFolder = validFolders.has(selectedFolder)
      ? selectedFolder
      : "all";
    setScope(nextScope);
    setSelectedFolder(nextFolder);
    ensureVisibleSelection(nextScope, nextFolder);
  }

  function changeFolder(nextFolder: string) {
    setSelectedFolder(nextFolder);
    ensureVisibleSelection(scope, nextFolder);
  }

  async function openDashboard(dashboardId: string) {
    setSelectedId(dashboardId);
    setViewLoading(true);
    setError(undefined);
    try {
      const fresh = await getCustomDashboard(dashboardId);
      setDetail(fresh);
      const executableWidgets = fresh.widgets
        .map((item, index) => ({
          item,
          key: widgetResultKey(item.widget, index),
        }))
        .filter(({ item }) => item.allowed && item.query_spec);
      const executed = await Promise.allSettled(
        executableWidgets.map(async ({ item, key }) => ({
          key,
          result: await runQuery(item.query_spec!),
        })),
      );
      const nextResults: Record<string, ResultSet> = {};
      for (const item of executed) {
        if (item.status === "fulfilled") {
          nextResults[item.value.key] = item.value.result;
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

  function startNewDashboard() {
    setError(undefined);
    setBuilder({ key: Date.now() });
  }

  async function editCurrentDashboard() {
    if (!selectedId || draftLoading) return;
    setDraftLoading(true);
    setError(undefined);
    try {
      const draft = await getDashboardDraft(selectedId);
      setBuilder({ key: Date.now(), draft });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "编辑草稿加载失败");
    } finally {
      setDraftLoading(false);
    }
  }

  async function finishPublishing(dashboardId: string) {
    await refreshList();
    setSelectedFolder("all");
    setBuilder(undefined);
    await openDashboard(dashboardId);
  }

  function requestDelete() {
    if (!detail?.can_edit) return;
    setDeleteError(undefined);
    setDeleteTarget({
      dashboardId: detail.dashboard.dashboard_id,
      name: detail.dashboard.name,
      version: detail.dashboard.version,
    });
  }

  function closeDeleteDialog() {
    if (deleting) return;
    if (deleteDialogRef.current?.open) deleteDialogRef.current.close();
    setDeleteError(undefined);
    setDeleteTarget(undefined);
  }

  async function confirmDelete() {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    setDeleteError(undefined);
    const deletedIndex = visibleDashboards.findIndex(
      (item) => item.dashboard_id === deleteTarget.dashboardId,
    );
    try {
      await deleteCustomDashboard(deleteTarget.dashboardId);
      const remainingAccessible = await getCustomDashboards();
      setAccessibleDashboards(remainingAccessible);
      const remainingScope =
        scope === "managed"
          ? remainingAccessible.filter((item) => item.can_edit)
          : remainingAccessible;
      const remainingFolders = new Set(
        remainingScope.map((item) => item.folder),
      );
      const nextFolder = remainingFolders.has(selectedFolder)
        ? selectedFolder
        : "all";
      setSelectedFolder(nextFolder);
      const remaining = filterDashboardList(
        remainingAccessible,
        scope,
        nextFolder,
      );
      setSelectedId(undefined);
      setDetail(undefined);
      setResults({});
      if (deleteDialogRef.current?.open) deleteDialogRef.current.close();
      setDeleteTarget(undefined);
      const nextIndex = Math.min(
        Math.max(deletedIndex, 0),
        Math.max(remaining.length - 1, 0),
      );
      const nextDashboard = remaining.length ? remaining[nextIndex] : undefined;
      if (nextDashboard) {
        await openDashboard(nextDashboard.dashboard_id);
        window.requestAnimationFrame(() => {
          boardButtonRefs.current[nextDashboard.dashboard_id]?.focus();
        });
      } else {
        window.requestAnimationFrame(() => newBoardButtonRef.current?.focus());
      }
    } catch (cause) {
      setDeleteError(cause instanceof Error ? cause.message : "看板删除失败");
    } finally {
      setDeleting(false);
    }
  }

  if (loading) return <PageLoading label="正在读取可访问的定制看板..." />;

  const emptyCopy = emptyDashboardCopy(
    accessibleDashboards.length,
    managedDashboards.length,
    scope,
  );

  return (
    <div className="page-stack custom-dashboard-page">
      <PageHeader
        actions={
          builder ? null : (
            <button
              className="button button-primary"
              onClick={startNewDashboard}
              ref={newBoardButtonRef}
              type="button"
            >
              <Icon name="dashboard" size={16} />
              新建定制看板
            </button>
          )
        }
        description="在画布中直接选择语义模型、指标、维度、图形、筛选和布局，预览后发布为可分享的看板。查看时逐组件重新校验当前账号的数据权限。"
        eyebrow="DASHBOARD BUILDER"
        title="定制看板"
      />
      {error ? <InlineError message={error} /> : null}

      {builder ? (
        <DashboardBuilder
          draft={builder.draft}
          key={builder.key}
          metrics={metrics}
          models={models}
          onCancel={() => setBuilder(undefined)}
          onPublished={finishPublishing}
          savedViews={views}
        />
      ) : (
        <section className="custom-dashboard-layout">
          <aside className="asset-browser-card custom-dashboard-list">
            <div className="card-heading compact-heading">
              <div>
                <span className="section-kicker">PUBLISHED VERSIONS</span>
                <h2>看板目录</h2>
              </div>
              <span className="count-badge">{visibleDashboards.length} 个</span>
            </div>
            <DashboardCatalogControls
              accessibleCount={accessibleDashboards.length}
              folders={folders}
              managedCount={managedDashboards.length}
              onFolderChange={changeFolder}
              onScopeChange={changeScope}
              scope={scope}
              selectedFolder={selectedFolder}
            />
            <div className="custom-dashboard-items">
              {visibleDashboards.map((dashboard) => (
                <button
                  className={selectedId === dashboard.dashboard_id ? "active" : ""}
                  key={dashboard.dashboard_id}
                  onClick={() => void openDashboard(dashboard.dashboard_id)}
                  ref={(element) => {
                    boardButtonRefs.current[dashboard.dashboard_id] = element;
                  }}
                  type="button"
                >
                  <span className="custom-board-icon">
                    <Icon name="dashboard" size={18} />
                  </span>
                  <span>
                    <span className="custom-dashboard-item-title">
                      <strong>{dashboard.name}</strong>
                      {!dashboard.can_edit ? (
                        <span className="dashboard-readonly-badge">只读</span>
                      ) : null}
                    </span>
                    <small>
                      {dashboard.folder} · {dashboard.owner || "未知发布人"}
                    </small>
                    <em>
                      V{dashboard.version} · {dashboard.accessible_widget_count}/
                      {dashboard.total_widget_count} 个组件可用
                    </em>
                  </span>
                  <Icon name="arrow" size={15} />
                </button>
              ))}
              {!visibleDashboards.length ? (
                <div className="compact-empty">
                  <span>
                    <Icon name="dashboard" size={22} />
                  </span>
                  <strong>{emptyCopy.title}</strong>
                  <p>{emptyCopy.description}</p>
                </div>
              ) : null}
            </div>
          </aside>

          <div className="custom-dashboard-stage surface-card">
            <div className="custom-dashboard-mobile-controls">
              <DashboardCatalogControls
                accessibleCount={accessibleDashboards.length}
                folders={folders}
                managedCount={managedDashboards.length}
                onFolderChange={changeFolder}
                onScopeChange={changeScope}
                scope={scope}
                selectedFolder={selectedFolder}
              />
            </div>
            <label className="custom-board-mobile-picker">
              切换看板
              <select
                disabled={!visibleDashboards.length}
                onChange={(event) =>
                  void openDashboard(event.target.value)
                }
                value={selectedId ?? ""}
              >
                {!visibleDashboards.length ? (
                  <option value="">暂无看板</option>
                ) : null}
                {visibleDashboards.map((dashboard) => (
                  <option
                    key={dashboard.dashboard_id}
                    value={dashboard.dashboard_id}
                  >
                    {dashboard.name}
                  </option>
                ))}
              </select>
            </label>
            {detail ? (
              <>
                <div className="custom-board-heading">
                  <div>
                    <span className="section-kicker">
                      PUBLISHED V{detail.dashboard.version}
                    </span>
                    <h2>{detail.dashboard.name}</h2>
                    <p>{detail.dashboard.description || "暂无说明"}</p>
                  </div>
                  <div className="custom-board-heading-actions">
                    <div className="custom-board-meta">
                      <span>{VISIBILITY_LABELS[detail.dashboard.visibility]}</span>
                      {!detail.can_edit ? (
                        <span className="readonly-meta">只读查看</span>
                      ) : null}
                      <span>{accessibleWidgets.length} 个组件可查看</span>
                      {lockedWidgetCount ? (
                        <span className="locked-meta">
                          {lockedWidgetCount} 个组件权限不足
                        </span>
                      ) : null}
                    </div>
                    {detail.can_edit ? (
                      <div className="custom-board-actions">
                        <button
                          className="button button-secondary"
                          disabled={draftLoading}
                          onClick={() => void editCurrentDashboard()}
                          type="button"
                        >
                          <Icon name="analysis" size={15} />
                          {draftLoading ? "读取草稿..." : "编辑看板"}
                        </button>
                        <button
                          className="button button-danger-quiet"
                          disabled={draftLoading}
                          onClick={requestDelete}
                          type="button"
                        >
                          删除看板
                        </button>
                      </div>
                    ) : null}
                  </div>
                </div>

                {viewLoading ? (
                  <div className="custom-board-loading">
                    <span className="loading-spinner" />
                    <span>正在按当前权限计算组件...</span>
                  </div>
                ) : null}

                <div className="custom-board-grid">
                  {detail.widgets.map((widget, index) => {
                    const resultKey = widgetResultKey(widget.widget, index);
                    const result = results[resultKey];
                    return (
                      <article
                        className={`custom-widget-card${widget.allowed ? "" : " locked"}`}
                        key={resultKey}
                        style={{
                          gridColumn: `${widget.widget.column + 1} / span ${Math.max(4, widget.widget.width)}`,
                          minHeight: `${Math.max(260, widget.widget.height * 52)}px`,
                        }}
                      >
                        {widget.allowed &&
                        widget.chart_spec &&
                        widget.query_spec &&
                        result ? (
                          <>
                            <div className="custom-widget-heading">
                              <div>
                                <strong>
                                  {widget.view_name ||
                                    widget.widget.title ||
                                    widget.chart_spec.title}
                                </strong>
                                <small>
                                  {result.rows.length} 行 · {result.execution_time_ms} ms
                                </small>
                              </div>
                              <span className="live-badge">
                                <i />实时
                              </span>
                            </div>
                            <ChartRenderer
                              chart={widget.chart_spec}
                              columns={result.columns}
                              compact
                              rows={result.rows}
                            />
                            {widget.chart_spec.chart_type !== "table" ||
                            result.rows.length > 6 ? (
                              <details className="custom-widget-data">
                                <summary>
                                  查看全部 {result.rows.length} 行数据
                                </summary>
                                <DataTable
                                  columns={result.columns}
                                  compact
                                  rows={result.rows}
                                  totalRows={result.total_rows}
                                  truncated={result.truncated}
                                />
                              </details>
                            ) : null}
                          </>
                        ) : (
                          <div className="locked-widget">
                            <span>
                              <Icon name="catalog" size={22} />
                            </span>
                            <strong>此组件包含未授权的数据资产</strong>
                            <p>
                              需要申请{" "}
                              {widget.denied_resources.length || 1}
                              {" "}
                              项指标或维度权限后才能查看。
                            </p>
                          </div>
                        )}
                      </article>
                    );
                  })}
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
      )}

      {deleteTarget ? (
        <dialog
          aria-describedby="delete-dashboard-description"
          aria-labelledby="delete-dashboard-title"
          className="dashboard-delete-dialog"
          onCancel={(event) => {
            event.preventDefault();
            closeDeleteDialog();
          }}
          onKeyDown={(event) => {
            if (event.key !== "Tab") return;
            const buttons = Array.from(
              event.currentTarget.querySelectorAll<HTMLButtonElement>(
                "button:not(:disabled)",
              ),
            );
            const first = buttons[0];
            const last = buttons[buttons.length - 1];
            if (!first || !last) return;
            if (event.shiftKey && document.activeElement === first) {
              event.preventDefault();
              last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
              event.preventDefault();
              first.focus();
            }
          }}
          onClick={(event) => {
            const bounds = event.currentTarget.getBoundingClientRect();
            const outside =
              event.clientX < bounds.left ||
              event.clientX > bounds.right ||
              event.clientY < bounds.top ||
              event.clientY > bounds.bottom;
            if (event.target === event.currentTarget && outside) {
              closeDeleteDialog();
            }
          }}
          ref={deleteDialogRef}
        >
          <div className="dashboard-delete-dialog-body">
            <span className="dashboard-delete-mark" aria-hidden="true">
              !
            </span>
            <div>
              <span className="section-kicker">IRREVERSIBLE ACTION</span>
              <h2 id="delete-dashboard-title">删除已发布看板？</h2>
              <p id="delete-dashboard-description">
                将永久删除《{deleteTarget.name}》的当前草稿和全部已发布版本，包含
                V{deleteTarget.version}。数据大盘中的展示选择与相关血缘记录也会同步移除。
              </p>
              <p className="dashboard-delete-note">
                已保存的分析不受影响，之后仍可在数据 Agent 中继续使用。
              </p>
              {deleteError ? <InlineError message={deleteError} /> : null}
            </div>
          </div>
          <div className="dashboard-delete-dialog-actions">
            <button
              autoFocus
              className="button button-secondary"
              disabled={deleting}
              onClick={closeDeleteDialog}
              type="button"
            >
              取消
            </button>
            <button
              className="button button-danger"
              disabled={deleting}
              onClick={() => void confirmDelete()}
              type="button"
            >
              {deleting ? "正在删除..." : "永久删除"}
            </button>
          </div>
        </dialog>
      ) : null}
    </div>
  );
}

function widgetResultKey(
  widget: {
    view_id?: string | null;
    chart_spec?: { title: string } | null;
    title?: string | null;
  },
  index: number,
): string {
  return widget.view_id || `${widget.title || widget.chart_spec?.title}-${index}`;
}
