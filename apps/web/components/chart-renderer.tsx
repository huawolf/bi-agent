import type { ChartSpec, ResultColumn } from "@/lib/types";

import { Icon } from "./icons";

type Row = Record<string, unknown>;

export function ChartRenderer({
  chart,
  rows,
  compact = false,
}: {
  chart: ChartSpec;
  rows: Row[];
  compact?: boolean;
}) {
  const yField = chart.encoding.y[0];
  const xField = chart.encoding.x;
  const yLabel = chart.labels[yField] ?? yField;
  const values = rows.map((row) => Number(row[yField] ?? 0));

  if (!rows.length) {
    return <ChartEmpty />;
  }
  if (chart.chart_type === "metric_card") {
    return (
      <div className={`metric-card-result${compact ? " compact" : ""}`}>
        <span>{yLabel}</span>
        <strong>{formatCell(values[0])}</strong>
        <small>已发布指标 · 实时计算</small>
      </div>
    );
  }
  if (chart.chart_type === "pie") {
    return (
      <PieChart
        chart={chart}
        rows={rows}
        values={values}
        xField={xField}
      />
    );
  }
  if (chart.chart_type === "line") {
    return (
      <LineChart
        chart={chart}
        rows={rows}
        values={values}
        xField={xField}
        yLabel={yLabel}
        compact={compact}
      />
    );
  }
  const visibleRows = rows.slice(0, compact ? 6 : 12);
  const visibleValues = values.slice(0, visibleRows.length);
  return (
    <BarChart
      chart={chart}
      rows={visibleRows}
      values={visibleValues}
      xField={xField}
      yLabel={yLabel}
      compact={compact}
      totalRows={rows.length}
    />
  );
}

export function DataTable({
  columns,
  rows,
  totalRows,
  truncated,
  compact = false,
}: {
  columns: ResultColumn[];
  rows: Row[];
  totalRows?: number | null;
  truncated?: boolean;
  compact?: boolean;
}) {
  return (
    <div className={`data-table-card${compact ? " compact" : ""}`}>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column.name}>
                  <span>{column.name}</span>
                  <small>{column.data_type}</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {columns.map((column) => (
                  <td key={column.name}>{formatCell(row[column.name])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-footer">
        <span>展示 {rows.length} 行</span>
        <span>
          {truncated
            ? "结果已截断"
            : totalRows !== null && totalRows !== undefined
              ? `共 ${totalRows} 行`
              : "完整结果"}
        </span>
      </div>
    </div>
  );
}

function BarChart({
  chart,
  rows,
  values,
  xField,
  yLabel,
  compact,
  totalRows,
}: {
  chart: ChartSpec;
  rows: Row[];
  values: number[];
  xField?: string | null;
  yLabel: string;
  compact: boolean;
  totalRows: number;
}) {
  const maximum = Math.max(...values.map((value) => Math.abs(value)), 1);
  return (
    <div className={`chart-shell${compact ? " compact" : ""}`}>
      <div className="chart-caption">
        <span>{yLabel}</span>
        <small>
          {totalRows > rows.length
            ? `单位自动换算 · 前 ${rows.length}/${totalRows} 项`
            : "单位自动换算"}
        </small>
      </div>
      <div className="bar-chart" role="img" aria-label={chart.title}>
        {rows.map((row, index) => {
          const valueLabel = formatCell(values[index]);
          const categoryLabel = formatCell(xField ? row[xField] : index + 1);
          return (
            <div
              className="bar-column"
              key={`${String(row[xField ?? ""] ?? index)}`}
              title={`${categoryLabel}: ${valueLabel}`}
            >
              <span className="bar-value" title={valueLabel}>
                {valueLabel}
              </span>
              <div className="bar-plot">
                <div
                  className="bar-fill"
                  style={{
                    height: `${Math.max(4, (Math.abs(values[index]) / maximum) * 100)}%`,
                  }}
                />
              </div>
              <span className="bar-label" title={categoryLabel}>
                {categoryLabel}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function LineChart({
  chart,
  rows,
  values,
  xField,
  yLabel,
  compact,
}: {
  chart: ChartSpec;
  rows: Row[];
  values: number[];
  xField?: string | null;
  yLabel: string;
  compact: boolean;
}) {
  const width = 720;
  const height = compact ? 220 : 280;
  const paddingX = 44;
  const paddingY = 34;
  const minimum = Math.min(...values, 0);
  const maximum = Math.max(...values, 1);
  const range = maximum - minimum || 1;
  const innerWidth = width - paddingX * 2;
  const innerHeight = height - paddingY * 2;
  const points = values.map((value, index) => ({
    x: paddingX + (values.length === 1 ? innerWidth / 2 : (index / (values.length - 1)) * innerWidth),
    y: paddingY + ((maximum - value) / range) * innerHeight,
  }));
  const linePoints = points.map((point) => `${point.x},${point.y}`).join(" ");
  return (
    <div className={`chart-shell${compact ? " compact" : ""}`}>
      <div className="chart-caption">
        <span>{yLabel}</span>
        <small>趋势视图</small>
      </div>
      <div className="line-chart" role="img" aria-label={chart.title}>
        <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
          {[0, 0.5, 1].map((ratio) => (
            <line
              key={ratio}
              x1={paddingX}
              x2={width - paddingX}
              y1={paddingY + innerHeight * ratio}
              y2={paddingY + innerHeight * ratio}
              className="chart-grid-line"
            />
          ))}
          <polyline points={linePoints} className="chart-line" />
          {points.map((point, index) => (
            <g key={index}>
              <circle cx={point.x} cy={point.y} r="5" className="chart-point" />
              <text x={point.x} y={height - 10} textAnchor="middle" className="chart-axis-text">
                {shortDate(xField ? rows[index][xField] : index + 1)}
              </text>
            </g>
          ))}
        </svg>
      </div>
    </div>
  );
}

function PieChart({
  chart,
  rows,
  values,
  xField,
}: {
  chart: ChartSpec;
  rows: Row[];
  values: number[];
  xField?: string | null;
}) {
  const total = values.reduce((sum, value) => sum + Math.max(value, 0), 0) || 1;
  const palette = ["#246bfd", "#35b6a5", "#f5a623", "#8b74e8", "#ef5b7a", "#58a6ff"];
  let cursor = 0;
  const segments = values.map((value, index) => {
    const start = cursor;
    cursor += (Math.max(value, 0) / total) * 100;
    return `${palette[index % palette.length]} ${start}% ${cursor}%`;
  });
  return (
    <div className="pie-layout" role="img" aria-label={chart.title}>
      <div className="pie-chart" style={{ background: `conic-gradient(${segments.join(", ")})` }}>
        <span>
          <small>总计</small>
          <strong>{formatCell(total)}</strong>
        </span>
      </div>
      <div className="pie-legend">
        {rows.map((row, index) => (
          <div key={`${String(row[xField ?? ""] ?? index)}`}>
            <i style={{ background: palette[index % palette.length] }} />
            <span>{formatCell(xField ? row[xField] : index + 1)}</span>
            <strong>{((values[index] / total) * 100).toFixed(1)}%</strong>
          </div>
        ))}
      </div>
    </div>
  );
}

function ChartEmpty() {
  return (
    <div className="chart-empty">
      <Icon name="chart" size={26} />
      <strong>暂无可视化结果</strong>
      <span>运行查询后将在这里展示图表</span>
    </div>
  );
}

function shortDate(value: unknown): string {
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}/.test(value)) {
    return value.slice(5, 10);
  }
  return formatCell(value);
}

export function formatCell(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(value);
  }
  return String(value);
}
