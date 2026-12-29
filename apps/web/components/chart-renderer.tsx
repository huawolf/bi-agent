import type { ChartSpec, ResultColumn } from "@/lib/types";

import { Icon } from "./icons";

type Row = Record<string, unknown>;

const SERIES_COLORS = [
  "#246bfd",
  "#35b6a5",
  "#f5a623",
  "#8b74e8",
  "#ef5b7a",
  "#58a6ff",
];

export function ChartRenderer({
  chart,
  rows,
  columns,
  compact = false,
}: {
  chart: ChartSpec;
  rows: Row[];
  columns?: ResultColumn[];
  compact?: boolean;
}) {
  if (!rows.length && !(chart.chart_type === "table" && columns)) {
    return <ChartEmpty />;
  }

  const yFields = chart.encoding.y;
  const xField = chart.encoding.x;
  const firstField = yFields[0];
  const firstLabel = chart.labels[firstField] ?? firstField;

  if (chart.chart_type === "table") {
    const tableColumns =
      columns ??
      Object.keys(rows[0]).map((name) => ({
        name,
        data_type: inferDataType(rows[0][name]),
      }));
    return (
      <DataTable
        columns={tableColumns}
        compact
        rows={compact ? rows.slice(0, 6) : rows}
        totalRows={rows.length}
      />
    );
  }
  if (chart.chart_type === "metric_card") {
    return (
      <div className={`metric-card-result${compact ? " compact" : ""}`}>
        <span>{firstLabel}</span>
        <strong>{formatCell(rows[0][firstField])}</strong>
        <small>已发布查询 · 实时计算</small>
      </div>
    );
  }
  if (chart.chart_type === "pie") {
    return (
      <PieChart
        chart={chart}
        rows={rows}
        xField={xField}
        yField={firstField}
      />
    );
  }
  if (chart.chart_type === "line") {
    return (
      <LineChart
        chart={chart}
        compact={compact}
        rows={rows}
        xField={xField}
        yFields={yFields}
      />
    );
  }
  if (chart.chart_type === "scatter") {
    return (
      <ScatterChart
        chart={chart}
        compact={compact}
        rows={rows}
        xField={xField}
        yField={firstField}
      />
    );
  }
  if (chart.chart_type === "funnel") {
    return (
      <FunnelChart
        chart={chart}
        rows={rows}
        xField={xField}
        yField={firstField}
      />
    );
  }
  return (
    <BarChart
      chart={chart}
      compact={compact}
      rows={rows}
      xField={xField}
      yFields={yFields}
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
  xField,
  yFields,
  compact,
}: {
  chart: ChartSpec;
  rows: Row[];
  xField?: string | null;
  yFields: string[];
  compact: boolean;
}) {
  const colorField = chart.encoding.color;
  const limit = compact ? 8 : 16;
  const xValues = uniqueValues(rows, xField, limit);
  const colorValues = colorField ? uniqueValues(rows, colorField) : [];
  const groupedRows = colorField
    ? xValues.map((xValue) =>
        rows.filter((row) => rowLabel(row, xField) === xValue),
      )
    : xValues.map((xValue) =>
        rows.filter((row) => rowLabel(row, xField) === xValue).slice(0, 1),
      );
  const visibleRows = groupedRows.flat();
  const maximum = Math.max(
    ...visibleRows.flatMap((row) =>
      yFields.map((field) => Math.abs(Number(row[field] ?? 0))),
    ),
    1,
  );
  return (
    <div className={`chart-shell${compact ? " compact" : ""}`}>
      <ChartCaption chart={chart} detail="单位自动换算" />
      {colorField ? (
        <SeriesLegend
          items={colorValues.map((value, index) => ({
            label: value,
            color: SERIES_COLORS[index % SERIES_COLORS.length],
          }))}
        />
      ) : null}
      {yFields.length > 1 ? (
        <ChartLegend chart={chart} fields={yFields} />
      ) : null}
      <div className="bar-chart" role="img" aria-label={chart.title}>
        {xValues.map((categoryLabel, index) => {
          const group = groupedRows[index] ?? [];
          if (colorField) {
            return (
              <div
                className="bar-column grouped"
                key={`${categoryLabel}-${index}`}
              >
                <span className="bar-value" />
                <div className="bar-plot multi">
                  {colorValues.map((seriesLabel, seriesIndex) => {
                    const row = group.find(
                      (item) => rowLabel(item, colorField) === seriesLabel,
                    );
                    const field = yFields[0];
                    const value = row ? Number(row[field] ?? 0) : null;
                    return (
                      <div
                        className={`bar-series${value === null ? " missing" : ""}`}
                        key={`${seriesLabel}-${seriesIndex}`}
                        title={
                          value === null
                            ? `${categoryLabel} · ${seriesLabel}: 无数据`
                            : `${categoryLabel} · ${seriesLabel} · ${chart.labels[field] ?? field}: ${formatCell(value)}`
                        }
                        aria-label={
                          value === null
                            ? `${categoryLabel} ${seriesLabel} 无数据`
                            : `${categoryLabel} ${seriesLabel} ${formatCell(value)}`
                        }
                      >
                        {value === null ? null : (
                          <div
                            className="bar-fill"
                            style={{
                              height: `${Math.max(4, (Math.abs(value) / maximum) * 100)}%`,
                              background:
                                SERIES_COLORS[
                                  seriesIndex % SERIES_COLORS.length
                                ],
                            }}
                          />
                        )}
                      </div>
                    );
                  })}
                </div>
                <span className="bar-label" title={categoryLabel}>
                  {categoryLabel}
                </span>
              </div>
            );
          }
          const row = group[0];
          return (
            <div className="bar-column" key={`${categoryLabel}-${index}`}>
              <span className="bar-value" title={seriesSummary(row, yFields, chart)}>
                {formatCell(row?.[yFields[0]])}
              </span>
              <div className={`bar-plot${yFields.length > 1 ? " multi" : ""}`}>
                {yFields.map((field, seriesIndex) => {
                  const value = Number(row?.[field] ?? 0);
                  return (
                    <div
                      className="bar-series"
                      key={field}
                      title={`${chart.labels[field] ?? field}: ${formatCell(value)}`}
                    >
                      <div
                        className="bar-fill"
                        style={{
                          height: `${Math.max(4, (Math.abs(value) / maximum) * 100)}%`,
                          background:
                            SERIES_COLORS[seriesIndex % SERIES_COLORS.length],
                        }}
                      />
                    </div>
                  );
                })}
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
  xField,
  yFields,
  compact,
}: {
  chart: ChartSpec;
  rows: Row[];
  xField?: string | null;
  yFields: string[];
  compact: boolean;
}) {
  const width = 720;
  const height = compact ? 220 : 280;
  const paddingX = 44;
  const paddingY = 34;
  const colorField = chart.encoding.color;
  const xValues = uniqueValues(rows, xField, compact ? 10 : 18);
  const colorValues = colorField ? uniqueValues(rows, colorField) : [];
  const series = colorField
    ? yFields.flatMap((field) =>
        colorValues.map((group) => ({
          key: `${field}:${group}`,
          field,
          group,
          label:
            yFields.length === 1
              ? group
              : `${chart.labels[field] ?? field} · ${group}`,
          points: xValues.flatMap((xValue, index) => {
            const row = rows.find(
              (item) =>
                rowLabel(item, xField) === xValue &&
                rowLabel(item, colorField) === group,
            );
            if (!row) return [];
            const value = Number(row[field]);
            return Number.isFinite(value)
              ? [{ x: index, value, xLabel: xValue }]
              : [];
          }),
        })),
      )
    : yFields.map((field) => ({
        key: field,
        field,
        group: null,
        label: chart.labels[field] ?? field,
        points: xValues.flatMap((xValue, index) => {
          const row = rows.find(
            (item) => rowLabel(item, xField) === xValue,
          );
          if (!row) return [];
          const value = Number(row[field]);
          return Number.isFinite(value)
            ? [{ x: index, value, xLabel: xValue }]
            : [];
        }),
      }));
  const values = series.flatMap((item) =>
    item.points.map((point) => point.value),
  );
  const minimum = Math.min(...values, 0);
  const maximum = Math.max(...values, 1);
  const range = maximum - minimum || 1;
  const innerWidth = width - paddingX * 2;
  const innerHeight = height - paddingY * 2;
  const xPosition = (index: number) =>
    paddingX +
    (xValues.length === 1
      ? innerWidth / 2
      : (index / (xValues.length - 1)) * innerWidth);
  const yPosition = (value: number) =>
    paddingY + ((maximum - value) / range) * innerHeight;
  const labelStep = Math.max(1, Math.ceil(xValues.length / 5));
  const axisRows = xValues.filter(
    (_, index) =>
      index === 0 ||
      index === xValues.length - 1 ||
      index % labelStep === 0,
  );

  return (
    <div className={`chart-shell${compact ? " compact" : ""}`}>
      <ChartCaption chart={chart} detail="趋势视图" />
      {colorField ? (
        <SeriesLegend
          items={series.map((item, index) => ({
            label: item.label,
            color: SERIES_COLORS[index % SERIES_COLORS.length],
          }))}
        />
      ) : yFields.length > 1 ? (
        <ChartLegend chart={chart} fields={yFields} />
      ) : null}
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
          {series.map((item, seriesIndex) => {
            const color = SERIES_COLORS[seriesIndex % SERIES_COLORS.length];
            const points = item.points.map((point) => ({
              x: xPosition(point.x),
              y: yPosition(point.value),
            }));
            return (
              <g key={item.key}>
                <polyline
                  className="chart-line"
                  points={points.map((point) => `${point.x},${point.y}`).join(" ")}
                  style={{ stroke: color }}
                />
                {points.map((point, index) => (
                  <circle
                    className="chart-point"
                    cx={point.x}
                    cy={point.y}
                    key={index}
                    r="4.5"
                    style={{ stroke: color }}
                  />
                ))}
              </g>
            );
          })}
        </svg>
        <div className="line-axis" style={{ gridTemplateColumns: `repeat(${axisRows.length}, minmax(0, 1fr))` }}>
          {axisRows.map((row, index) => (
            <span key={index}>
              {shortDate(xField ? row : index + 1)}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

function PieChart({
  chart,
  rows,
  xField,
  yField,
}: {
  chart: ChartSpec;
  rows: Row[];
  xField?: string | null;
  yField: string;
}) {
  const visibleRows = rows.slice(0, 18);
  const values = visibleRows.map((row) => Number(row[yField] ?? 0));
  const total = values.reduce((sum, value) => sum + Math.max(value, 0), 0) || 1;
  let cursor = 0;
  const segments = values.map((value, index) => {
    const start = cursor;
    cursor += (Math.max(value, 0) / total) * 100;
    return `${SERIES_COLORS[index % SERIES_COLORS.length]} ${start}% ${cursor}%`;
  });
  return (
    <div className="pie-layout" role="img" aria-label={chart.title}>
      <div
        className="pie-chart"
        style={{ background: `conic-gradient(${segments.join(", ")})` }}
      >
        <span>
          <small>总计</small>
          <strong>{formatCell(total)}</strong>
        </span>
      </div>
      <div className="pie-legend">
        {visibleRows.map((row, index) => (
          <div key={`${String(row[xField ?? ""] ?? index)}`}>
            <i
              style={{
                background: SERIES_COLORS[index % SERIES_COLORS.length],
              }}
            />
            <span>{formatCell(xField ? row[xField] : index + 1)}</span>
            <strong>{((values[index] / total) * 100).toFixed(1)}%</strong>
          </div>
        ))}
      </div>
    </div>
  );
}

function FunnelChart({
  chart,
  rows,
  xField,
  yField,
}: {
  chart: ChartSpec;
  rows: Row[];
  xField?: string | null;
  yField: string;
}) {
  const visibleRows = rows.slice(0, 12);
  const values = visibleRows.map((row) => Math.max(Number(row[yField] ?? 0), 0));
  const maximum = Math.max(...values, 1);
  const firstValue = values[0] || 1;
  return (
    <div className="funnel-chart" role="img" aria-label={chart.title}>
      {visibleRows.map((row, index) => {
        const value = values[index];
        return (
          <div
            className="funnel-stage"
            key={`${String(row[xField ?? ""] ?? index)}`}
          >
            <div>
              <span>
                {formatCell(
                  xField ? row[xField] : chart.labels[yField] ?? yField,
                )}
              </span>
              <strong>{formatCell(value)}</strong>
            </div>
            <div className="funnel-track">
              <i
                style={{
                  width: `${Math.max(12, (value / maximum) * 100)}%`,
                  background: SERIES_COLORS[index % SERIES_COLORS.length],
                }}
              />
            </div>
            <small>
              {index === 0
                ? "起点"
                : `${Math.round((value / firstValue) * 100)}%`}
            </small>
          </div>
        );
      })}
    </div>
  );
}

function ScatterChart({
  chart,
  rows,
  xField,
  yField,
  compact,
}: {
  chart: ChartSpec;
  rows: Row[];
  xField?: string | null;
  yField: string;
  compact: boolean;
}) {
  const width = 520;
  const height = compact ? 260 : 300;
  const padding = 42;
  const xValues = rows.map((row) => Number(row[xField ?? ""] ?? 0));
  const yValues = rows.map((row) => Number(row[yField] ?? 0));
  const rawXMin = Math.min(...xValues);
  const rawXMax = Math.max(...xValues);
  const rawYMin = Math.min(...yValues);
  const rawYMax = Math.max(...yValues);
  const xPadding = (rawXMax - rawXMin || Math.abs(rawXMax) || 1) * 0.12;
  const yPadding = (rawYMax - rawYMin || Math.abs(rawYMax) || 1) * 0.12;
  const xMin = rawXMin - xPadding;
  const xMax = rawXMax + xPadding;
  const yMin = rawYMin - yPadding;
  const yMax = rawYMax + yPadding;
  const xRange = xMax - xMin || 1;
  const yRange = yMax - yMin || 1;
  const colorField = chart.encoding.color;
  const groups = Array.from(
    new Set(
      rows.map((row, index) =>
        formatCell(colorField ? row[colorField] : index),
      ),
    ),
  );
  return (
    <div className="scatter-chart" role="img" aria-label={chart.title}>
      <svg viewBox={`0 0 ${width} ${height}`}>
        <line
          className="scatter-axis"
          x1={padding}
          x2={width - padding}
          y1={height - padding}
          y2={height - padding}
        />
        <line
          className="scatter-axis"
          x1={padding}
          x2={padding}
          y1={padding}
          y2={height - padding}
        />
        {rows.map((row, index) => {
          const x =
            padding +
            ((xValues[index] - xMin) / xRange) * (width - padding * 2);
          const y =
            height -
            padding -
            ((yValues[index] - yMin) / yRange) * (height - padding * 2);
          const group = formatCell(colorField ? row[colorField] : index);
          const colorIndex = Math.max(groups.indexOf(group), 0);
          return (
            <g key={index}>
              <title>{`${chart.labels[xField ?? ""] ?? xField ?? "X"}: ${formatCell(xValues[index])}，${chart.labels[yField] ?? yField}: ${formatCell(yValues[index])}`}</title>
              <circle
                cx={x}
                cy={y}
                fill={SERIES_COLORS[colorIndex % SERIES_COLORS.length]}
                r="6"
              />
            </g>
          );
        })}
      </svg>
      {colorField ? (
        <div className="scatter-legend">
          {groups.map((group, index) => (
            <span key={group}>
              <i
                style={{
                  background: SERIES_COLORS[index % SERIES_COLORS.length],
                }}
              />
              {group}
            </span>
          ))}
        </div>
      ) : null}
      <div className="scatter-caption">
        <span>X · {chart.labels[xField ?? ""] ?? xField}</span>
        <span>Y · {chart.labels[yField] ?? yField}</span>
      </div>
    </div>
  );
}

function ChartCaption({
  chart,
  detail,
}: {
  chart: ChartSpec;
  detail: string;
}) {
  return (
    <div className="chart-caption">
      <span>
        {chart.encoding.y
          .map((field) => chart.labels[field] ?? field)
          .join(" / ")}
      </span>
      <small>{detail}</small>
    </div>
  );
}

function ChartLegend({ chart, fields }: { chart: ChartSpec; fields: string[] }) {
  return (
    <div className="chart-legend">
      {fields.map((field, index) => (
        <span key={field}>
          <i
            style={{
              background: SERIES_COLORS[index % SERIES_COLORS.length],
            }}
          />
          {chart.labels[field] ?? field}
        </span>
      ))}
    </div>
  );
}

function SeriesLegend({
  items,
}: {
  items: Array<{ label: string; color: string }>;
}) {
  return (
    <div className="chart-legend">
      {items.map((item) => (
        <span key={item.label}>
          <i style={{ background: item.color }} />
          {item.label}
        </span>
      ))}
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

function seriesSummary(
  row: Row | undefined,
  fields: string[],
  chart: ChartSpec,
): string {
  if (!row) return "无数据";
  return fields
    .map((field) => `${chart.labels[field] ?? field}: ${formatCell(row[field])}`)
    .join("，");
}

function rowLabel(row: Row, field?: string | null): string {
  return field ? formatCell(row[field]) : "";
}

function uniqueValues(
  rows: Row[],
  field?: string | null,
  limit?: number,
): string[] {
  const values = field
    ? Array.from(new Set(rows.map((row) => rowLabel(row, field))))
    : rows.map((_, index) => String(index + 1));
  return limit === undefined ? values : values.slice(0, limit);
}

function inferDataType(value: unknown): string {
  if (typeof value === "number") return "NUMBER";
  if (typeof value === "boolean") return "BOOLEAN";
  return "TEXT";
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
    return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(
      value,
    );
  }
  return String(value);
}
