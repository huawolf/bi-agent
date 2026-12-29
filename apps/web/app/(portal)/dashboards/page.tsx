"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  getCustomDashboard,
  getCustomDashboards,
  getPersonalDashboardSettings,
  getRobots,
  runQuery,
  runRobot,
  updatePersonalDashboardSettings,
} from "@/lib/api";
import type {
  AnalysisResult,
  CustomDashboardDetail,
  CustomDashboardSummary,
  PersonalDashboardSettings,
  ReportDocument,
  ResultSet,
  Robot,
  RobotRun,
} from "@/lib/types";

import { ChartRenderer, DataTable, formatCell } from "@/components/chart-renderer";
import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

export default function DashboardsPage() {
  const [availableDashboards, setAvailableDashboards] = useState<
    CustomDashboardSummary[]
  >([]);
  const [dashboards, setDashboards] = useState<CustomDashboardSummary[]>([]);
  const [availableRobots, setAvailableRobots] = useState<Robot[]>([]);
  const [detail, setDetail] = useState<CustomDashboardDetail>();
  const [results, setResults] = useState<Record<string, ResultSet>>({});
  const [robots, setRobots] = useState<Robot[]>([]);
  const [robotPreview, setRobotPreview] = useState<{ robot: Robot; run: RobotRun }>();
  const [runningRobot, setRunningRobot] = useState<string>();
  const [previewLoading, setPreviewLoading] = useState(false);
  const [settings, setSettings] = useState<PersonalDashboardSettings>({
    dashboard_ids: [],
    robot_ids: [],
    configured: false,
  });
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [draftDashboardIds, setDraftDashboardIds] = useState<string[]>([]);
  const [draftRobotIds, setDraftRobotIds] = useState<string[]>([]);
  const [savingSettings, setSavingSettings] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();

  useEffect(() => {
    async function load() {
      try {
        const [dashboardItems, robotItems, savedSettings] = await Promise.all([
          getCustomDashboards(),
          getRobots(true),
          getPersonalDashboardSettings(),
        ]);
        const orderedDashboards = [...dashboardItems].sort((left, right) => {
          const leftOfficial = left.owner === "portal@bi-agent.local" ? 0 : 1;
          const rightOfficial = right.owner === "portal@bi-agent.local" ? 0 : 1;
          return leftOfficial - rightOfficial;
        });
        const displayed = selectDisplayedItems(
          orderedDashboards,
          robotItems,
          savedSettings,
        );
        setAvailableDashboards(orderedDashboards);
        setAvailableRobots(robotItems);
        setSettings(savedSettings);
        setDashboards(displayed.dashboards);
        setRobots(displayed.robots);
        if (displayed.dashboards[0]) {
          await openDashboard(displayed.dashboards[0].dashboard_id);
        }
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "数据大盘加载失败");
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, []);

  async function openDashboard(dashboardId: string) {
    setPreviewLoading(true);
    setError(undefined);
    try {
      const dashboard = await getCustomDashboard(dashboardId);
      const allowedWidgets = dashboard.widgets
        .map((item, index) => ({
          item,
          key: widgetResultKey(item.widget, index),
        }))
        .filter(({ item }) => item.allowed && item.query_spec);
      const entries = await Promise.all(
        allowedWidgets.map(async ({ item, key }) => [
          key,
          await runQuery(item.query_spec!),
        ] as const),
      );
      setDetail(dashboard);
      setResults(Object.fromEntries(entries));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "大盘加载失败");
    } finally {
      setPreviewLoading(false);
    }
  }

  async function executeRobot(robot: Robot) {
    setRunningRobot(robot.robot_id);
    setError(undefined);
    try {
      const run = await runRobot(robot.robot_id);
      setRobotPreview({ robot, run });
      if (run.status === "failed") setError(run.error ?? "数字 Agent 运行失败");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "数字 Agent 运行失败");
    } finally {
      setRunningRobot(undefined);
    }
  }

  function toggleSettings() {
    if (!settingsOpen) {
      setDraftDashboardIds(
        settings.configured
          ? availableDashboards
              .filter((item) => settings.dashboard_ids.includes(item.dashboard_id))
              .map((item) => item.dashboard_id)
          : availableDashboards.map((item) => item.dashboard_id),
      );
      setDraftRobotIds(
        settings.configured
          ? availableRobots
              .filter((item) => settings.robot_ids.includes(item.robot_id))
              .map((item) => item.robot_id)
          : availableRobots.map((item) => item.robot_id),
      );
    }
    setSettingsOpen((value) => !value);
  }

  async function saveDashboardSettings() {
    setSavingSettings(true);
    setError(undefined);
    try {
      const saved = await updatePersonalDashboardSettings({
        dashboard_ids: draftDashboardIds,
        robot_ids: draftRobotIds,
      });
      const displayed = selectDisplayedItems(
        availableDashboards,
        availableRobots,
        saved,
      );
      setSettings(saved);
      setDashboards(displayed.dashboards);
      setRobots(displayed.robots);
      setSettingsOpen(false);

      const selectedDashboardId = displayed.dashboards.find(
        (item) => item.dashboard_id === detail?.dashboard.dashboard_id,
      )?.dashboard_id;
      if (selectedDashboardId) {
        await openDashboard(selectedDashboardId);
      } else {
        setDetail(undefined);
        setResults({});
        if (displayed.dashboards[0]) {
          await openDashboard(displayed.dashboards[0].dashboard_id);
        }
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "数据大盘设置保存失败");
    } finally {
      setSavingSettings(false);
    }
  }

  if (loading) return <PageLoading label="正在生成数据大盘..." />;
  const accessibleWidgetCount = dashboards.reduce(
    (total, item) => total + item.accessible_widget_count,
    0,
  );

  return (
    <div className="page-stack">
      <PageHeader
        actions={
          <button
            className="button button-secondary"
            onClick={toggleSettings}
            type="button"
          >
            <Icon name="dashboard" size={16} />
            {settingsOpen ? "收起设置" : "数据大盘设置"}
          </button>
        }
        description="汇总当前用户可见的官方看板、团队定制看板和个人发布的分析看板，组件始终按实时权限执行。"
        eyebrow="BUSINESS OVERVIEW"
        title="数据大盘"
      />
      {error ? <InlineError message={error} /> : null}

      {settingsOpen ? (
        <section className="surface-card personal-dashboard-settings">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">PERSONAL DASHBOARD</span>
              <h2>选择数据大盘展示内容</h2>
              <p>设置只影响当前账号。看板和 Agent 可用权限变化后，数据大盘会立即隐藏无权访问的项目。</p>
            </div>
            <span className="count-badge">
              {draftDashboardIds.length + draftRobotIds.length} 项已选择
            </span>
          </div>
          <div className="personal-dashboard-selection-grid">
            <SelectionGroup
              emptyText="当前没有可见的看板"
              items={availableDashboards.map((item) => ({
                id: item.dashboard_id,
                label: item.name,
                meta: `${item.owner === "portal@bi-agent.local" ? "官方" : "定制"} · V${item.version}`,
              }))}
              onToggle={(id) => setDraftDashboardIds((current) => toggleId(current, id))}
              selectedIds={draftDashboardIds}
              title="展示哪些看板"
            />
            <SelectionGroup
              emptyText="当前没有可用的 Agent"
              items={availableRobots.map((item) => ({
                id: item.robot_id,
                label: item.definition.name,
                meta: capabilityLabel(item.definition.capability),
              }))}
              onToggle={(id) => setDraftRobotIds((current) => toggleId(current, id))}
              selectedIds={draftRobotIds}
              title="展示哪些数字 Agent"
            />
          </div>
          <div className="creator-footer">
            <button
              className="text-button"
              onClick={() => {
                setDraftDashboardIds(availableDashboards.map((item) => item.dashboard_id));
                setDraftRobotIds(availableRobots.map((item) => item.robot_id));
              }}
              type="button"
            >
              展示全部可用项目
            </button>
            <div className="personal-dashboard-settings-actions">
              <button
                className="button button-secondary"
                onClick={() => setSettingsOpen(false)}
                type="button"
              >
                取消
              </button>
              <button
                className="button button-primary"
                disabled={savingSettings}
                onClick={() => void saveDashboardSettings()}
                type="button"
              >
                {savingSettings ? "正在保存..." : "保存设置"}
              </button>
            </div>
          </div>
        </section>
      ) : null}

      <section className="summary-row dashboard-summary">
        <DashboardStat icon="dashboard" label="展示看板" value={dashboards.length} detail={`共 ${availableDashboards.length} 个可用`} />
        <DashboardStat icon="chart" label="可用组件" value={accessibleWidgetCount} detail="按当前权限统计" />
        <DashboardStat icon="robot" label="数字 Agent" value={robots.length} detail={`共 ${availableRobots.length} 个可用`} />
        <DashboardStat icon="analysis" label="当前版本" value={detail?.dashboard.version ?? 0} detail={detail?.dashboard.name ?? "暂无看板"} />
      </section>

      <section className="dashboard-stage">
        <div className="dashboard-card-header">
          <div>
            <span className="section-kicker">VISIBLE DASHBOARD</span>
            <h2>{detail?.dashboard.name ?? "暂无可见看板"}</h2>
            <p>{detail?.dashboard.description}</p>
          </div>
          <div className="dashboard-switcher">
            {dashboards.map((dashboard) => (
              <button
                className={detail?.dashboard.dashboard_id === dashboard.dashboard_id ? "active" : ""}
                key={dashboard.dashboard_id}
                onClick={() => void openDashboard(dashboard.dashboard_id)}
                type="button"
              >
                {dashboard.name}
              </button>
            ))}
          </div>
        </div>

        {detail ? (
          <>
            <div className="dashboard-discovery-meta">
              <span className="source-badge">
                {detail.dashboard.owner === "portal@bi-agent.local"
                  ? "官方看板"
                  : "用户看板"}
              </span>
              <span>{detail.dashboard.folder}</span>
              <span>{detail.dashboard.owner || "系统"}</span>
              <span>{detail.widgets.filter((item) => item.allowed).length} 个组件可查看</span>
              {previewLoading ? (
                <span className="loading-pip" />
              ) : (
                <span className="live-badge"><i />固定查询执行</span>
              )}
            </div>
            <div className="custom-board-grid dashboard-board-grid">
              {detail.widgets.map((item, index) => {
                const resultKey = widgetResultKey(item.widget, index);
                const result = results[resultKey];
                return (
                  <article
                    className={`custom-widget-card${item.allowed ? "" : " locked"}`}
                    key={`${detail.dashboard.dashboard_id}-${resultKey}`}
                    style={{
                      gridColumn: `${item.widget.column + 1} / span ${Math.max(4, item.widget.width)}`,
                      minHeight: `${Math.max(260, item.widget.height * 52)}px`,
                    }}
                  >
                    {item.allowed && item.chart_spec && result ? (
                      <>
                        <div className="custom-widget-heading">
                          <div>
                            <strong>{item.view_name || item.widget.title}</strong>
                            <small>
                              {result.rows.length} 行 · {result.execution_time_ms} ms
                            </small>
                          </div>
                          <span className="live-badge"><i />已锁定查询</span>
                        </div>
                        <ChartRenderer
                          chart={item.chart_spec}
                          columns={result.columns}
                          compact
                          rows={result.rows}
                        />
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
                      </>
                    ) : (
                      <div className="locked-widget">
                        <span><Icon name="catalog" size={22} /></span>
                        <strong>此组件包含未授权的数据资产</strong>
                        <p>
                          需要申请 {item.denied_resources.length || 1} 项指标或维度权限后才能查看。
                        </p>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
            <div className="settings-form-footer">
              <span>打开看板不会重新调用 LLM。组件使用保存的查询定义和图表配置直接执行。</span>
            </div>
          </>
        ) : (
          <div className="dashboard-empty">
            <Icon name="dashboard" size={28} />
            <strong>
              {availableDashboards.length ? "当前未选择看板" : "暂无可见看板"}
            </strong>
            <span>
              {availableDashboards.length
                ? "打开数据大盘设置，选择需要在这里展示的看板。"
                : "进入定制看板创建并发布一个看板。"}
            </span>
          </div>
        )}
      </section>

      <section className="surface-card robots-card">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">DIGITAL AGENTS</span>
              <h2>数字 Agent</h2>
            </div>
            <div className="agent-heading-actions">
              <span className="count-badge">{robots.length} 个</span>
              <Link className="button button-primary" href="/analysis">
                <Icon name="analysis" size={16} />
                打开数据 Agent
              </Link>
            </div>
          </div>
          <div className="robot-grid">
            {robots.map((robot) => (
              <article key={robot.robot_id}>
                <div className="robot-heading">
                  <span className={`robot-capability ${robot.definition.capability}`}>
                    <Icon name={robotIcon(robot.definition.capability)} size={17} />
                  </span>
                  <div>
                    <strong>{robot.definition.name}</strong>
                    <small>{robot.definition.description}</small>
                  </div>
                </div>
                <div className="robot-card-footer">
                  <span>{capabilityLabel(robot.definition.capability)}</span>
                  <button
                    disabled={runningRobot === robot.robot_id}
                    onClick={() => void executeRobot(robot)}
                    type="button"
                  >
                    <Icon name="play" size={13} />
                    {runningRobot === robot.robot_id ? "运行中" : "立即运行"}
                  </button>
                </div>
              </article>
            ))}
          </div>
          {!robots.length ? (
            <div className="dashboard-empty compact-dashboard-empty">
              <Icon name="robot" size={24} />
              <strong>当前未展示数字 Agent</strong>
              <span>可在数据大盘设置中选择需要展示的 Agent。</span>
            </div>
          ) : null}
      </section>

      {robotPreview ? (
        <section className="surface-card robot-result-panel">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">AGENT RUN</span>
              <h2>{robotPreview.robot.definition.name}</h2>
            </div>
            <span className={`run-status ${robotPreview.run.status}`}>
              <i />
              {robotPreview.run.status === "succeeded" ? "运行成功" : "运行失败"}
            </span>
          </div>
          <RobotResult robot={robotPreview.robot} run={robotPreview.run} />
        </section>
      ) : null}
    </div>
  );
}

function selectDisplayedItems(
  dashboards: CustomDashboardSummary[],
  robots: Robot[],
  settings: PersonalDashboardSettings,
) {
  if (!settings.configured) return { dashboards, robots };
  return {
    dashboards: dashboards.filter((item) =>
      settings.dashboard_ids.includes(item.dashboard_id),
    ),
    robots: robots.filter((item) => settings.robot_ids.includes(item.robot_id)),
  };
}

function toggleId(ids: string[], id: string) {
  return ids.includes(id) ? ids.filter((item) => item !== id) : [...ids, id];
}

function SelectionGroup({
  emptyText,
  items,
  onToggle,
  selectedIds,
  title,
}: {
  emptyText: string;
  items: Array<{ id: string; label: string; meta: string }>;
  onToggle: (id: string) => void;
  selectedIds: string[];
  title: string;
}) {
  return (
    <div className="personal-dashboard-selection-group">
      <div className="section-mini-heading">
        <span>{title}</span>
        <small>{selectedIds.length} 项</small>
      </div>
      <div className="personal-dashboard-option-list">
        {items.map((item) => {
          const selected = selectedIds.includes(item.id);
          return (
            <button
              aria-pressed={selected}
              className={selected ? "selected" : ""}
              key={item.id}
              onClick={() => onToggle(item.id)}
              type="button"
            >
              <span className="personal-dashboard-checkbox">
                {selected ? <Icon name="check" size={13} /> : null}
              </span>
              <span>
                <strong>{item.label}</strong>
                <small>{item.meta}</small>
              </span>
            </button>
          );
        })}
        {!items.length ? <p>{emptyText}</p> : null}
      </div>
    </div>
  );
}

function DashboardStat({
  icon,
  label,
  value,
  detail,
}: {
  icon: "dashboard" | "robot" | "chart" | "analysis";
  label: string;
  value: number;
  detail: string;
}) {
  return (
    <article className="summary-card">
      <span className="summary-icon"><Icon name={icon} size={19} /></span>
      <div>
        <small>{label}</small>
        <strong>{value}</strong>
        <em>{detail}</em>
      </div>
    </article>
  );
}

function RobotResult({ robot, run }: { robot: Robot; run: RobotRun }) {
  const result = run.result;
  if (!result) return <p className="muted-copy">没有返回结果。</p>;
  if (robot.definition.capability === "analysis") {
    const analysis = result as unknown as AnalysisResult;
    return (
      <div className="robot-analysis-result">
        <div>
          <small>当前值</small><strong>{formatCell(analysis.current_value)}</strong>
        </div>
        <div>
          <small>基线值</small><strong>{formatCell(analysis.baseline_value)}</strong>
        </div>
        <div>
          <small>变化</small><strong>{formatCell(analysis.delta)}</strong>
        </div>
        <p>{analysis.findings[0]?.statement}</p>
      </div>
    );
  }
  if (robot.definition.capability === "report") {
    const report = result as unknown as ReportDocument;
    return (
      <div className="robot-report-result">
        {report.sections.map((section) => (
          <article key={section.heading}><strong>{section.heading}</strong><p>{section.content}</p></article>
        ))}
      </div>
    );
  }
  if (robot.definition.capability === "knowledge") {
    const answer = result as unknown as { answer?: string };
    return <p className="robot-answer">{answer.answer ?? "知识问答已完成"}</p>;
  }
  const turn = result as unknown as {
    result?: ResultSet | null;
    blocks?: Array<{ block_type: string; rows?: Array<Record<string, unknown>>; content?: string }>;
  };
  const table = turn.result;
  return (
    <div>
      <p className="robot-answer">{turn.blocks?.find((item) => item.block_type === "text")?.content}</p>
      {table ? (
        <DataTable compact columns={table.columns} rows={table.rows} totalRows={table.total_rows} truncated={table.truncated} />
      ) : null}
    </div>
  );
}

function robotIcon(capability: Robot["definition"]["capability"]) {
  const icons = {
    query: "data",
    analysis: "analysis",
    report: "report",
    knowledge: "catalog",
  } as const;
  return icons[capability];
}

function capabilityLabel(capability: Robot["definition"]["capability"]) {
  const labels = { query: "数据查询", analysis: "归因分析", report: "报告生成", knowledge: "知识问答" };
  return labels[capability];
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

