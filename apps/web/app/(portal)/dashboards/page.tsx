"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  getDashboard,
  getDashboards,
  getProducts,
  getReport,
  getReports,
  getRobots,
  getSavedView,
  runQuery,
  runRobot,
} from "@/lib/api";
import type {
  AnalysisResult,
  DashboardVersion,
  DataProductVersion,
  ReportDocument,
  ResultSet,
  Robot,
  RobotRun,
  SavedView,
} from "@/lib/types";

import { ChartRenderer, DataTable, formatCell } from "@/components/chart-renderer";
import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

type DashboardPreview = {
  dashboard: DashboardVersion;
  view: SavedView;
  result: ResultSet;
};

export default function DashboardsPage() {
  const [dashboards, setDashboards] = useState<DashboardVersion[]>([]);
  const [products, setProducts] = useState<DataProductVersion[]>([]);
  const [robots, setRobots] = useState<Robot[]>([]);
  const [reports, setReports] = useState<ReportDocument[]>([]);
  const [preview, setPreview] = useState<DashboardPreview>();
  const [selectedReport, setSelectedReport] = useState<ReportDocument>();
  const [robotPreview, setRobotPreview] = useState<{ robot: Robot; run: RobotRun }>();
  const [runningRobot, setRunningRobot] = useState<string>();
  const [previewLoading, setPreviewLoading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();

  useEffect(() => {
    async function load() {
      try {
        const [dashboardItems, productItems, robotItems, reportItems] = await Promise.all([
          getDashboards(),
          getProducts(),
          getRobots(),
          getReports(),
        ]);
        setDashboards(dashboardItems);
        setProducts(productItems);
        setRobots(robotItems);
        setReports(reportItems);
        setSelectedReport(reportItems[0]);
        if (dashboardItems[0]) await openDashboard(dashboardItems[0].dashboard_id);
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
      const dashboard = await getDashboard(dashboardId);
      const widget = dashboard.widgets[0];
      if (!widget) return;
      const view = await getSavedView(widget.view_id);
      const result = await runQuery(view.query_spec);
      setPreview({ dashboard, view, result });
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
      if (run.status === "failed") setError(run.error ?? "机器人运行失败");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "机器人运行失败");
    } finally {
      setRunningRobot(undefined);
    }
  }

  async function openReport(report: ReportDocument) {
    try {
      setSelectedReport(await getReport(report.report_id));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "报告加载失败");
    }
  }

  if (loading) return <PageLoading label="正在生成数据大盘..." />;

  const rows = preview?.result.rows ?? [];
  const revenueField = preview?.view.chart_spec.encoding.y[0];
  const total = revenueField
    ? rows.reduce((sum, row) => sum + Number(row[revenueField] ?? 0), 0)
    : 0;
  const leader = rows[0];
  const dimensionField = preview?.view.chart_spec.encoding.x;

  return (
    <div className="page-stack">
      <PageHeader
        actions={
          <Link className="button button-primary" href="/analysis">
            <Icon name="analysis" size={16} />
            发起智能分析
          </Link>
        }
        description="汇总已发布的数据看板、业务产品和数字机器人，作为进入分析场景的统一入口。"
        eyebrow="BUSINESS OVERVIEW"
        title="数据大盘"
      />
      {error ? <InlineError message={error} /> : null}

      <section className="summary-row dashboard-summary">
        <article className="summary-card summary-card-primary">
          <span className="summary-icon">
            <Icon name="chart" size={19} />
          </span>
          <div>
            <small>{preview?.view.chart_spec.labels[revenueField ?? ""] ?? "经营指标"}</small>
            <strong>{rows.length ? formatCell(total) : "—"}</strong>
            <em>当前大盘汇总</em>
          </div>
        </article>
        <article className="summary-card">
          <span className="summary-icon">
            <Icon name="analysis" size={19} />
          </span>
          <div>
            <small>领先维度</small>
            <strong>{leader && dimensionField ? formatCell(leader[dimensionField]) : "—"}</strong>
            <em>{leader && revenueField ? formatCell(leader[revenueField]) : "等待数据"}</em>
          </div>
        </article>
        <DashboardStat icon="dashboard" label="已发布看板" value={dashboards.length} detail="稳定版本" />
        <DashboardStat icon="robot" label="数字机器人" value={robots.length} detail="可立即运行" />
      </section>

      <section className="dashboard-stage">
        <div className="dashboard-card-header">
          <div>
            <span className="section-kicker">PUBLISHED DASHBOARD</span>
            <h2>{preview?.dashboard.name ?? "暂无已发布看板"}</h2>
            <p>{preview?.dashboard.description}</p>
          </div>
          <div className="dashboard-switcher">
            {dashboards.map((dashboard) => (
              <button
                className={preview?.dashboard.dashboard_id === dashboard.dashboard_id ? "active" : ""}
                key={dashboard.dashboard_id}
                onClick={() => void openDashboard(dashboard.dashboard_id)}
                type="button"
              >
                {dashboard.name}
              </button>
            ))}
          </div>
        </div>

        {preview ? (
          <div className="dashboard-content-grid">
            <div className="dashboard-chart-area">
              <div className="visual-heading">
                <div>
                  <span>{preview.view.chart_spec.title}</span>
                  <small>{preview.view.description || "由统一语义层实时计算"}</small>
                </div>
                {previewLoading ? <span className="loading-pip" /> : <span className="live-badge"><i />实时</span>}
              </div>
              <ChartRenderer chart={preview.view.chart_spec} rows={preview.result.rows} />
            </div>
            <div className="dashboard-detail-area">
              <div className="insight-card">
                <span className="insight-icon">
                  <Icon name="analysis" size={18} />
                </span>
                <div>
                  <small>自动摘要</small>
                  <strong>{leader && dimensionField ? `${String(leader[dimensionField])}贡献最高` : "等待查询结果"}</strong>
                  <p>
                    {leader && revenueField && dimensionField
                      ? `当前分组中，${String(leader[dimensionField])}的${preview.view.chart_spec.labels[revenueField]}为 ${formatCell(leader[revenueField])}。`
                      : "运行数据后显示自动摘要。"}
                  </p>
                </div>
              </div>
              <div className="dashboard-meta-list">
                <div><span>指标版本</span><strong>{preview.result.metric_versions[0]?.citation ?? "—"}</strong></div>
                <div><span>数据快照</span><strong>{preview.result.source_snapshot ?? "—"}</strong></div>
                <div><span>执行耗时</span><strong>{preview.result.execution_time_ms} ms</strong></div>
                <div><span>看板版本</span><strong>v{preview.dashboard.version}</strong></div>
              </div>
              <Link className="text-link" href="/data">
                查看我的数据
                <Icon name="arrow" size={15} />
              </Link>
            </div>
          </div>
        ) : (
          <div className="dashboard-empty">
            <Icon name="dashboard" size={28} />
            <strong>暂无已发布看板</strong>
            <span>进入分析工作台创建查询并保存视图。</span>
          </div>
        )}
      </section>

      <section className="application-row">
        <div className="surface-card products-card">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">DATA PRODUCTS</span>
              <h2>数据产品</h2>
            </div>
            <span className="count-badge">{products.length} 个</span>
          </div>
          <div className="product-list">
            {products.map((product) => (
              <article key={product.product_id}>
                <span className="product-icon">
                  <Icon name="product" size={19} />
                </span>
                <div>
                  <strong>{product.definition.name}</strong>
                  <p>{product.definition.description}</p>
                  <small>{product.definition.domain} · {product.definition.resources.length} 项资产 · v{product.version}</small>
                </div>
                <span className="published-badge">已发布</span>
              </article>
            ))}
          </div>
        </div>

        <div className="surface-card robots-card">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">DIGITAL ROBOTS</span>
              <h2>数字机器人</h2>
            </div>
            <span className="count-badge">{robots.length} 个</span>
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
        </div>
      </section>

      <section className="report-and-robot-preview">
        <div className="surface-card report-browser">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">ANALYSIS REPORTS</span>
              <h2>分析报告</h2>
            </div>
            <span className="count-badge">{reports.length} 份</span>
          </div>
          {reports.length ? (
            <div className="report-list">
              {reports.map((report) => (
                <button
                  className={selectedReport?.report_id === report.report_id ? "active" : ""}
                  key={report.report_id}
                  onClick={() => void openReport(report)}
                  type="button"
                >
                  <span><Icon name="report" size={17} /></span>
                  <div>
                    <strong>{report.title}</strong>
                    <small>{report.sections.length} 个章节 · {formatDate(report.created_at)}</small>
                  </div>
                  <Icon name="arrow" size={15} />
                </button>
              ))}
            </div>
          ) : (
            <p className="muted-copy">在分析工作台输入“生成上周净收入简报”。</p>
          )}
        </div>

        <div className="surface-card report-detail">
          {selectedReport ? (
            <>
              <div className="report-detail-heading">
                <span className="report-symbol"><Icon name="report" size={22} /></span>
                <div>
                  <small>REPORT</small>
                  <h2>{selectedReport.title}</h2>
                  <p>{selectedReport.description}</p>
                </div>
              </div>
              <div className="report-sections">
                {selectedReport.sections.map((section) => (
                  <article key={section.heading}>
                    <strong>{section.heading}</strong>
                    <p>{section.content}</p>
                  </article>
                ))}
              </div>
            </>
          ) : (
            <div className="preview-placeholder"><Icon name="report" size={28} /><strong>暂无报告</strong></div>
          )}
        </div>
      </section>

      {robotPreview ? (
        <section className="surface-card robot-result-panel">
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">ROBOT RUN</span>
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

function DashboardStat({
  icon,
  label,
  value,
  detail,
}: {
  icon: "dashboard" | "robot";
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

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}
