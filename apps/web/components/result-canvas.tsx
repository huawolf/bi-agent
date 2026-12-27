import type {
  ActionBlock,
  AnalysisBlock,
  AnalysisEvent,
  AnalysisResult,
  ChartBlock,
  ChatTurn,
  MessageBlock,
  ReportBlock,
  SourcesBlock,
  TableBlock,
  TextBlock,
} from "@/lib/types";

import { ChartRenderer, DataTable, formatCell } from "./chart-renderer";
import { Icon } from "./icons";

export function ResultCanvas({
  blocks,
  turn,
  onSave,
}: {
  blocks: MessageBlock[];
  turn?: ChatTurn;
  onSave?: (action: ActionBlock, turn: ChatTurn) => void;
}) {
  const textBlocks = blocks.filter((item): item is TextBlock => item.block_type === "text");
  const tableBlocks = blocks.filter((item): item is TableBlock => item.block_type === "table");
  const chartBlocks = blocks.filter((item): item is ChartBlock => item.block_type === "chart");
  const sourcesBlocks = blocks.filter((item): item is SourcesBlock => item.block_type === "sources");
  const analysisBlocks = blocks.filter((item): item is AnalysisBlock => item.block_type === "analysis");
  const reportBlocks = blocks.filter((item): item is ReportBlock => item.block_type === "report");
  const actionBlocks = blocks.filter((item): item is ActionBlock => item.block_type === "action");

  return (
    <div className="result-canvas">
      {textBlocks.map((block) => (
        <p className="answer-summary" key={block.block_id}>
          <span className="answer-mark">
            <Icon name="analysis" size={15} />
          </span>
          {block.content}
        </p>
      ))}

      {chartBlocks.map((chartBlock) => {
        const table = tableBlocks.find((item) => item.query_run_id === chartBlock.query_run_id);
        return (
          <section className="result-visual" key={chartBlock.block_id}>
            <ChartRenderer chart={chartBlock.chart} rows={table?.rows ?? []} />
          </section>
        );
      })}

      {analysisBlocks.map((block) => (
        <AnalysisView
          analysis={block.analysis}
          events={turn?.analysis_events ?? []}
          key={block.block_id}
        />
      ))}

      {reportBlocks.map((block) => (
        <article className="report-preview-card" key={block.block_id}>
          <span className="report-icon">
            <Icon name="report" size={20} />
          </span>
          <div>
            <small>AI 分析报告已生成</small>
            <strong>{block.title}</strong>
            <p>{block.summary || "报告包含结论、证据与计算过程"}</p>
          </div>
          <span className="report-id">#{block.report_id.slice(0, 8)}</span>
        </article>
      ))}

      {sourcesBlocks.map((block) => (
        <section className="source-card" key={block.block_id}>
          <div className="section-mini-heading">
            <span>知识来源</span>
            <small>{block.citations.length} 条引用</small>
          </div>
          <div className="source-list">
            {block.citations.map((citation) => (
              <div key={citation.chunk_id}>
                <span>{Math.round(citation.score * 100)}%</span>
                <strong>{citation.title}</strong>
                <p>{citation.snippet}</p>
                <small>{citation.source_ref ?? citation.document_id}</small>
              </div>
            ))}
          </div>
        </section>
      ))}

      {tableBlocks.map((block) => (
        <DataTable
          columns={block.columns}
          key={block.block_id}
          rows={block.rows}
          totalRows={block.total_rows}
          truncated={block.truncated}
        />
      ))}

      {onSave && actionBlocks.length && turn ? (
        <div className="result-actions">
          {actionBlocks.map((action) => (
            <button
              className={`button ${turn.saved_view ? "button-secondary" : "button-primary"}`}
              disabled={Boolean(turn.saved_view)}
              key={action.block_id}
              onClick={() => onSave(action, turn)}
              type="button"
            >
              <Icon name={turn.saved_view ? "check" : "data"} size={15} />
              {turn.saved_view ? "已保存到工作台" : action.label}
            </button>
          ))}
          {turn.saved_view ? (
            <span className="saved-hint">视图 ID {turn.saved_view.view_id.slice(0, 8)}</span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function AnalysisView({
  analysis,
  events,
}: {
  analysis: AnalysisResult;
  events: AnalysisEvent[];
}) {
  const positive = analysis.delta >= 0;
  return (
    <section className="analysis-result-card">
      <div className="analysis-card-heading">
        <div>
          <span className="section-kicker">归因分析</span>
          <h3>{analysis.title}</h3>
        </div>
        <span className={positive ? "delta positive" : "delta negative"}>
          {positive ? "+" : ""}
          {formatCell(analysis.delta)}
        </span>
      </div>
      <div className="analysis-metric-grid">
        <div>
          <small>当前期</small>
          <strong>{formatCell(analysis.current_value)}</strong>
        </div>
        <div>
          <small>基线期</small>
          <strong>{formatCell(analysis.baseline_value)}</strong>
        </div>
        <div>
          <small>增长率</small>
          <strong>
            {analysis.growth_rate === null || analysis.growth_rate === undefined
              ? "—"
              : `${(analysis.growth_rate * 100).toFixed(1)}%`}
          </strong>
        </div>
      </div>
      <div className="contribution-table">
        {analysis.contributions.map((item) => (
          <div key={item.dimension_value}>
            <span className="dimension-name">{item.dimension_value}</span>
            <div className="contribution-track">
              <i
                style={{
                  width: `${Math.min(
                    100,
                    Math.max(8, Math.abs(item.delta) / Math.max(Math.abs(analysis.delta), 1) * 100),
                  )}%`,
                }}
              />
            </div>
            <span className="contribution-share">
              {item.contribution_share === null || item.contribution_share === undefined
                ? "非可加"
                : `${(item.contribution_share * 100).toFixed(1)}%`}
            </span>
            <strong className={item.delta >= 0 ? "positive" : "negative"}>
              {item.delta >= 0 ? "+" : ""}
              {formatCell(item.delta)}
            </strong>
          </div>
        ))}
      </div>
      <div className="finding-list">
        {analysis.findings.map((finding) => (
          <div key={`${finding.finding_type}-${finding.title}`}>
            <span className={`finding-badge ${finding.finding_type}`}>
              {findingLabel(finding.finding_type)}
            </span>
            <p>{finding.statement}</p>
          </div>
        ))}
      </div>
      {events.length ? (
        <details className="analysis-process">
          <summary>分析过程 · {events.length} 个事件</summary>
          <ol>
            {events.map((event) => (
              <li key={`${event.run_id}-${event.sequence}`}>
                <span>{event.title ?? event.message ?? event.event}</span>
                {event.evidence_ids.length ? (
                  <small>{event.evidence_ids.length} 条证据</small>
                ) : null}
              </li>
            ))}
          </ol>
        </details>
      ) : null}
      <p className="analysis-limitation">{analysis.limitations.join(" ")}</p>
    </section>
  );
}

function findingLabel(value: string): string {
  const labels: Record<string, string> = {
    observation: "观测",
    calculation: "计算",
    hypothesis: "假设",
    conclusion: "结论",
  };
  return labels[value] ?? value;
}
