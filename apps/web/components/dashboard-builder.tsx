"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  createDashboard,
  publishDashboard,
  runQuery,
  updateDashboardDraft,
} from "@/lib/api";
import type {
  ChartSpec,
  DashboardDraft,
  FilterExpr,
  MetricVersion,
  QuerySpec,
  ResultSet,
  SavedView,
  SemanticModelVersion,
} from "@/lib/types";

import { ChartRenderer } from "@/components/chart-renderer";
import { Icon } from "@/components/icons";

type Visibility = "private" | "restricted" | "tenant";
type ChartType = ChartSpec["chart_type"];
type TimeGrain = "day" | "week" | "month" | "quarter" | "year";

type BuilderFilter = {
  field: string;
  operator: string;
  value: string;
};

type BuilderWidget = {
  key: string;
  title: string;
  modelId: string;
  modelVersion?: number;
  metricIds: string[];
  metricVersions: Record<string, number>;
  dimensionNames: string[];
  grain: TimeGrain;
  filters: BuilderFilter[];
  sortField: string;
  sortDirection: "asc" | "desc";
  timeStart: string;
  timeEnd: string;
  limit: number;
  chartType: ChartType;
  width: number;
  height: number;
  column: number;
  row: number;
};

type WidgetPreview = {
  result: ResultSet;
  chart: ChartSpec;
};

const VISIBILITY_LABELS: Record<Visibility, string> = {
  private: "仅自己",
  restricted: "指定用户或用户组",
  tenant: "租户内符合权限的用户",
};

const CHART_TYPES: Array<{ value: ChartType; label: string; icon: "chart" | "metrics" | "table" | "analysis" }> = [
  { value: "bar", label: "柱状图", icon: "chart" },
  { value: "line", label: "折线图", icon: "analysis" },
  { value: "pie", label: "饼图", icon: "chart" },
  { value: "metric_card", label: "指标卡", icon: "metrics" },
  { value: "table", label: "数据表", icon: "table" },
  { value: "scatter", label: "散点图", icon: "analysis" },
  { value: "funnel", label: "漏斗图", icon: "chart" },
];

const FILTER_OPERATORS = [
  { value: "eq", label: "等于" },
  { value: "ne", label: "不等于" },
  { value: "gt", label: "大于" },
  { value: "gte", label: "大于等于" },
  { value: "lt", label: "小于" },
  { value: "lte", label: "小于等于" },
  { value: "contains", label: "包含" },
  { value: "starts_with", label: "开头是" },
  { value: "ends_with", label: "结尾是" },
  { value: "in", label: "属于（逗号分隔）" },
  { value: "not_in", label: "不属于（逗号分隔）" },
  { value: "is_null", label: "为空" },
  { value: "not_null", label: "非空" },
];

const SINGLE_METRIC_CHARTS = new Set<ChartType>([
  "metric_card",
  "pie",
  "funnel",
]);

export function DashboardBuilder({
  draft,
  metrics,
  models,
  savedViews,
  onCancel,
  onPublished,
}: {
  draft?: DashboardDraft;
  metrics: MetricVersion[];
  models: SemanticModelVersion[];
  savedViews: SavedView[];
  onCancel: () => void;
  onPublished: (dashboardId: string) => Promise<void>;
}) {
  const initial = useMemo(
    () => buildInitialState(draft, metrics, models, savedViews),
    [draft, metrics, models, savedViews],
  );
  const [name, setName] = useState(draft?.name ?? "");
  const [description, setDescription] = useState(draft?.description ?? "");
  const [folder, setFolder] = useState(draft?.folder ?? "默认文件夹");
  const [visibility, setVisibility] = useState<Visibility>(
    draft?.visibility ?? "tenant",
  );
  const [audienceType, setAudienceType] = useState<"user" | "group">(
    draft?.audiences[0]?.subject_type ?? "user",
  );
  const [audienceText, setAudienceText] = useState(
    draft?.audiences.map((item) => item.subject_id).join("\n") ?? "",
  );
  const [widgets, setWidgets] = useState<BuilderWidget[]>(initial);
  const [selectedKey, setSelectedKey] = useState<string | undefined>(
    initial[0]?.key,
  );
  const [previews, setPreviews] = useState<Record<string, WidgetPreview>>({});
  const [previewErrors, setPreviewErrors] = useState<Record<string, string>>({});
  const [previewingKeys, setPreviewingKeys] = useState<Record<string, boolean>>({});
  const previewRevisions = useRef<Record<string, number>>({});
  const previewSignatures = useRef<Record<string, string>>(
    Object.fromEntries(
      initial.map((widget) => [widget.key, previewSignature(widget)]),
    ),
  );
  const autoPreviewTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const [createModelId, setCreateModelId] = useState(
    models[0]?.definition.model_id ?? "",
  );
  const [createMetricId, setCreateMetricId] = useState("");
  const [createDimension, setCreateDimension] = useState("");
  const [createChartType, setCreateChartType] = useState<ChartType>("bar");
  const [viewPickerOpen, setViewPickerOpen] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<string>();
  const initialPreviewStarted = useRef(false);

  useEffect(() => {
    if (initialPreviewStarted.current) return;
    initialPreviewStarted.current = true;
    for (const widget of initial) {
      void previewWidget(widget);
    }
    // Existing draft components should render immediately when the editor opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const pending = widgets.filter(
      (widget) =>
        previewSignatures.current[widget.key] !== previewSignature(widget),
    );
    if (!pending.length) return;
    if (autoPreviewTimer.current) clearTimeout(autoPreviewTimer.current);
    autoPreviewTimer.current = setTimeout(() => {
      autoPreviewTimer.current = undefined;
      for (const widget of pending) {
        previewSignatures.current[widget.key] = previewSignature(widget);
        void previewWidget(widget);
      }
    }, 320);
    return () => {
      if (autoPreviewTimer.current) {
        clearTimeout(autoPreviewTimer.current);
        autoPreviewTimer.current = undefined;
      }
    };
    // Query-affecting widget fields are encoded in previewSignature.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [widgets, metrics, models]);

  const selectedWidget = widgets.find((item) => item.key === selectedKey);
  const createModel = models.find(
    (item) => item.definition.model_id === createModelId,
  );
  const createMetrics = metrics.filter(
    (item) => item.definition.model_id === createModelId,
  );
  const selectedModel = models.find(
    (item) => item.definition.model_id === selectedWidget?.modelId,
  );
  const selectedMetricDefinitions = useMemo(
    () =>
      metrics.filter((item) =>
        selectedWidget?.metricIds.includes(item.metric_id),
      ),
    [metrics, selectedWidget],
  );
  const selectedDimensions = useMemo(
    () =>
      dimensionsFor(selectedModel, selectedMetricDefinitions).filter((item) =>
        selectedWidget?.dimensionNames.includes(item.name),
      ),
    [selectedModel, selectedMetricDefinitions, selectedWidget],
  );

  function updateWidget(
    key: string,
    update: Partial<BuilderWidget> | ((widget: BuilderWidget) => BuilderWidget),
  ) {
    setWidgets((current) =>
      current.map((widget) => {
        if (widget.key !== key) return widget;
        return typeof update === "function"
          ? update(widget)
          : { ...widget, ...update };
      }),
    );
  }

  function addWidget() {
    const metric = metrics.find((item) => item.metric_id === createMetricId);
    if (!metric || !createModel) return;
    const metricLabel = metric.definition.display_name || metric.definition.name;
    const widget: BuilderWidget = {
      key: `widget_${Date.now()}_${widgets.length}`,
      title: metricLabel,
      modelId: createModel.definition.model_id,
      modelVersion: createModel.version,
      metricIds: [metric.metric_id],
      metricVersions: { [metric.metric_id]: metric.version },
      dimensionNames:
        createDimension && createChartType !== "metric_card"
          ? [createDimension]
          : [],
      grain: "day",
      filters: [],
      sortField: metric.metric_id,
      sortDirection: "desc",
      timeStart: "",
      timeEnd: "",
      limit: 100,
      chartType: createChartType,
      width: 6,
      height: 5,
      column: 0,
      row: 0,
    };
    previewSignatures.current[widget.key] = previewSignature(widget);
    setWidgets((current) => [...current, widget]);
    setSelectedKey(widget.key);
    void previewWidget(widget);
  }

  function addSavedView(view: SavedView) {
    const widget = widgetFromInline(
      `widget_${Date.now()}_${widgets.length}`,
      view.name,
      view.query_spec,
      view.chart_spec,
      metrics,
      models,
    );
    previewSignatures.current[widget.key] = previewSignature(widget);
    setWidgets((current) => [...current, widget]);
    setSelectedKey(widget.key);
    setViewPickerOpen(false);
    void previewWidget(widget);
  }

  function removeWidget(key: string) {
    setWidgets((current) => current.filter((item) => item.key !== key));
    previewRevisions.current[key] = (previewRevisions.current[key] ?? 0) + 1;
    delete previewSignatures.current[key];
    setPreviewingKeys((current) => {
      const next = { ...current };
      delete next[key];
      return next;
    });
    if (selectedKey === key) {
      const remaining = widgets.filter((item) => item.key !== key);
      setSelectedKey(remaining[0]?.key);
    }
    setPreviews((current) => {
      const next = { ...current };
      delete next[key];
      return next;
    });
  }

  function moveWidget(key: string, direction: -1 | 1) {
    setWidgets((current) => {
      const index = current.findIndex((item) => item.key === key);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= current.length) return current;
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  async function previewWidget(widget: BuilderWidget) {
    const invalid = validateWidget(widget);
    if (invalid) {
      setPreviewErrors((current) => ({ ...current, [widget.key]: invalid }));
      return;
    }
    const revision = (previewRevisions.current[widget.key] ?? 0) + 1;
    previewRevisions.current[widget.key] = revision;
    setPreviewingKeys((current) => ({ ...current, [widget.key]: true }));
    setPreviewErrors((current) => {
      const next = { ...current };
      delete next[widget.key];
      return next;
    });
    try {
      const result = await runQuery(
        buildQuerySpec(widget, metrics, models),
      );
      if (previewRevisions.current[widget.key] !== revision) return;
      setPreviews((current) => ({
        ...current,
        [widget.key]: {
          result,
          chart: buildChartSpec(widget, metrics, models),
        },
      }));
    } catch (cause) {
      if (previewRevisions.current[widget.key] !== revision) return;
      setPreviewErrors((current) => ({
        ...current,
        [widget.key]:
          cause instanceof Error ? cause.message : "组件预览失败",
      }));
    } finally {
      if (previewRevisions.current[widget.key] === revision) {
        setPreviewingKeys((current) => {
          const next = { ...current };
          delete next[widget.key];
          return next;
        });
      }
    }
  }

  async function submitDashboard(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || !widgets.length || publishing) return;
    const invalidWidget = widgets.find((item) => validateWidget(item));
    if (invalidWidget) {
      setSelectedKey(invalidWidget.key);
      setError(validateWidget(invalidWidget));
      return;
    }
    setPublishing(true);
    setError(undefined);
    try {
      const packed = packWidgets(widgets);
      const payload = {
        name: name.trim(),
        description: description.trim(),
        folder: folder.trim() || "默认文件夹",
        visibility,
        audiences:
          visibility === "restricted"
            ? audienceText
                .split(/[\n，,]/)
                .map((item) => item.trim())
                .filter(Boolean)
                .map((subjectId) => ({
                  subject_type: audienceType,
                  subject_id: subjectId,
                }))
            : [],
        widgets: packed.map((widget) => ({
          title: widget.title.trim() || "未命名组件",
          query_spec: buildQuerySpec(widget, metrics, models),
          chart_spec: buildChartSpec(widget, metrics, models),
          column: widget.column,
          row: widget.row,
          width: widget.width,
          height: widget.height,
        })),
      };
      let dashboardId = draft?.dashboard_id;
      if (draft) {
        await updateDashboardDraft(draft.dashboard_id, {
          ...payload,
          expected_revision: draft.draft_revision,
        });
      } else {
        const created = await createDashboard(payload);
        dashboardId = created.dashboard_id;
      }
      if (!dashboardId) throw new Error("看板 ID 创建失败");
      await publishDashboard(
        dashboardId,
        draft ? "更新画板并发布" : "首次发布",
      );
      await onPublished(dashboardId);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "看板发布失败");
    } finally {
      setPublishing(false);
    }
  }

  const modelOptions = models.map((item) => ({
    value: item.definition.model_id,
    label: item.definition.name,
  }));
  const selectedDimensionOptions = dimensionsFor(
    selectedModel,
    selectedMetricDefinitions,
  );
  const sortOptions = selectedWidget
    ? sortableFields(selectedWidget, selectedModel, metrics)
    : [];
  const laidOutWidgets = packWidgets(widgets);

  return (
    <form className="dashboard-builder" onSubmit={(event) => void submitDashboard(event)}>
      <div className="builder-topbar">
        <div>
          <span className="section-kicker">
            {draft ? `EDIT DRAFT · REV ${draft.draft_revision}` : "NEW DASHBOARD"}
          </span>
          <h2>{draft ? "编辑定制看板" : "创建定制看板"}</h2>
        </div>
        <div className="builder-topbar-actions">
          <button className="button button-secondary" onClick={onCancel} type="button">
            取消
          </button>
          <button
            className="button button-primary"
            disabled={publishing || !name.trim() || !widgets.length}
            type="submit"
          >
            {publishing ? "正在发布..." : draft ? "保存并发布新版本" : "创建并发布"}
          </button>
        </div>
      </div>

      {error ? <div className="builder-error">{error}</div> : null}

      <div className="builder-meta-grid">
        <label>
          看板名称
          <input
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：华东经营看板"
            value={name}
          />
        </label>
        <label>
          文件夹
          <input
            onChange={(event) => setFolder(event.target.value)}
            placeholder="默认文件夹"
            value={folder}
          />
        </label>
        <label className="builder-wide-field">
          看板说明
          <input
            onChange={(event) => setDescription(event.target.value)}
            placeholder="说明看板服务的业务场景"
            value={description}
          />
        </label>
        <label>
          可见范围
          <select
            onChange={(event) => setVisibility(event.target.value as Visibility)}
            value={visibility}
          >
            {Object.entries(VISIBILITY_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {visibility === "restricted" ? (
          <label>
            指定对象
            <span className="audience-field">
              <select
                onChange={(event) =>
                  setAudienceType(event.target.value as "user" | "group")
                }
                value={audienceType}
              >
                <option value="user">用户</option>
                <option value="group">用户组</option>
              </select>
              <input
                onChange={(event) => setAudienceText(event.target.value)}
                placeholder={audienceType === "user" ? "用户账号" : "用户组 ID"}
                value={audienceText}
              />
            </span>
          </label>
        ) : null}
      </div>

      <div className="builder-workspace">
        <aside className="builder-library">
          <div className="builder-panel-heading">
            <span>添加组件</span>
            <small>{widgets.length} 个</small>
          </div>
          <label>
            语义模型
            <select
              onChange={(event) => {
                setCreateModelId(event.target.value);
                setCreateMetricId("");
                setCreateDimension("");
              }}
              value={createModelId}
            >
              {modelOptions.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            指标
            <select
              onChange={(event) => {
                const metric = createMetrics.find(
                  (item) => item.metric_id === event.target.value,
                );
                setCreateMetricId(event.target.value);
                if (metric) {
                  setCreateChartType(
                    createDimension ===
                      createModel?.definition.default_time_dimension
                      ? "line"
                      : "bar",
                  );
                }
              }}
              value={createMetricId}
            >
              <option value="">选择指标</option>
              {createMetrics.map((item) => (
                <option key={item.metric_id} value={item.metric_id}>
                  {item.definition.display_name || item.definition.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            维度（可选）
            <select
              onChange={(event) => setCreateDimension(event.target.value)}
              value={createDimension}
            >
              <option value="">不拆分</option>
              {(createModel?.definition.dimensions ?? []).map((item) => (
                <option key={item.name} value={item.name}>
                  {item.description || item.name}
                </option>
              ))}
            </select>
          </label>
          <fieldset className="builder-chart-type-field">
            <legend>图形</legend>
            <div className="chart-type-picker">
              {CHART_TYPES.map((item) => (
                <label key={item.value}>
                  <input
                    checked={createChartType === item.value}
                    name="new-widget-chart-type"
                    onChange={() => setCreateChartType(item.value)}
                    type="radio"
                    value={item.value}
                  />
                  <span className="chart-type-option">
                    <Icon name={item.icon} size={16} />
                    <span>{item.label}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <button
            className="button button-primary builder-add-button"
            disabled={
              !createMetricId ||
              (["pie", "funnel"].includes(createChartType) && !createDimension)
            }
            onClick={addWidget}
            type="button"
          >
            <span>+</span>
            添加到画布
          </button>

          <div className="builder-saved-views">
            <button
              aria-controls="builder-saved-view-list"
              aria-expanded={viewPickerOpen}
              className="builder-collapse-button"
              onClick={() => setViewPickerOpen((value) => !value)}
              type="button"
            >
              <span>从保存的分析添加</span>
              <Icon name="chevron" size={14} />
            </button>
            {viewPickerOpen ? (
              <div className="builder-view-list" id="builder-saved-view-list">
                {savedViews.map((view) => (
                  <button key={view.view_id} onClick={() => addSavedView(view)} type="button">
                    <span><Icon name="chart" size={14} /></span>
                    <span>
                      <strong>{view.name}</strong>
                      <small>{view.metric_versions.map((item) => item.metric_id).join(" · ")}</small>
                    </span>
                    <b>+</b>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        </aside>

        <section className="builder-canvas-panel">
          <div className="builder-canvas-toolbar">
            <div>
              <strong>画布</strong>
              <span>选择组件后可调整数据、图形和尺寸</span>
            </div>
            <span>{widgets.length ? "已启用实时预览" : "等待添加组件"}</span>
          </div>
          {widgets.length ? (
            <div className="builder-canvas-grid">
              {laidOutWidgets.map((widget, index) => {
                const preview = previews[widget.key];
                const previewError = previewErrors[widget.key];
                const previewing = Boolean(previewingKeys[widget.key]);
                const selected = selectedKey === widget.key;
                return (
                  <article
                    aria-label={`配置组件 ${widget.title || "未命名组件"}`}
                    className={`builder-widget-card${selected ? " selected" : ""}`}
                    key={widget.key}
                    onClick={() => setSelectedKey(widget.key)}
                    style={{
                      gridColumn: `${widget.column + 1} / span ${widget.width}`,
                      minHeight: `${Math.max(250, widget.height * 52)}px`,
                    }}
                  >
                    <header>
                      <button
                        className="builder-widget-select"
                        onClick={(event) => {
                          event.stopPropagation();
                          setSelectedKey(widget.key);
                        }}
                        type="button"
                      >
                        <span>
                          <strong>{widget.title || "未命名组件"}</strong>
                          <small>
                            {chartTypeLabel(widget.chartType)} · {" "}
                            {widget.metricIds.join(" · ")}
                          </small>
                        </span>
                      </button>
                      <div className="builder-widget-actions">
                        <button
                          aria-label="前移组件"
                          disabled={index === 0}
                          onClick={(event) => {
                            event.stopPropagation();
                            moveWidget(widget.key, -1);
                          }}
                          title="前移"
                          type="button"
                        >
                          ←
                        </button>
                        <button
                          aria-label="后移组件"
                          disabled={index === widgets.length - 1}
                          onClick={(event) => {
                            event.stopPropagation();
                            moveWidget(widget.key, 1);
                          }}
                          title="后移"
                          type="button"
                        >
                          →
                        </button>
                        <button
                          aria-label="删除组件"
                          onClick={(event) => {
                            event.stopPropagation();
                            removeWidget(widget.key);
                          }}
                          title="删除"
                          type="button"
                        >
                          ×
                        </button>
                      </div>
                    </header>
                    {previewing && !preview ? (
                      <div className="builder-preview-state">
                        <span className="loading-spinner" />
                        <span>正在计算预览...</span>
                      </div>
                    ) : previewError && !preview ? (
                      <div className="builder-preview-error">{previewError}</div>
                    ) : preview ? (
                      <div className="builder-preview-content">
                        {previewError ? (
                          <div
                            className="builder-preview-error builder-preview-error-inline"
                            role="alert"
                          >
                            {previewError}
                          </div>
                        ) : null}
                        <ChartRenderer
                          chart={preview.chart}
                          columns={preview.result.columns}
                          compact
                          rows={preview.result.rows}
                        />
                        {previewing ? (
                          <span className="builder-preview-updating">
                            <span className="loading-spinner" />
                            更新中
                          </span>
                        ) : null}
                      </div>
                    ) : (
                      <div className="builder-preview-state">
                        <Icon name="chart" size={24} />
                        <span>配置完成后将自动生成预览</span>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          ) : (
            <div className="builder-empty-canvas">
              <span><Icon name="dashboard" size={28} /></span>
              <strong>从左侧添加第一个组件</strong>
              <p>一个组件只选择一个语义模型，看板可以混合来自多个模型和图形类型的组件。</p>
            </div>
          )}
        </section>

        <aside className="builder-config">
          {selectedWidget ? (
            <WidgetConfiguration
              dimensionOptions={selectedDimensionOptions}
              metrics={metrics}
              model={selectedModel}
              onPreview={() => void previewWidget(selectedWidget)}
              onUpdate={(update) => updateWidget(selectedWidget.key, update)}
              previewing={Boolean(previewingKeys[selectedWidget.key])}
              sortOptions={sortOptions}
              widget={selectedWidget}
            />
          ) : (
            <div className="builder-config-empty">
              <Icon name="catalog" size={24} />
              <strong>选择一个组件</strong>
              <p>这里会显示指标、维度、筛选、排序和画布尺寸等配置。</p>
            </div>
          )}
        </aside>
      </div>
    </form>
  );
}

function WidgetConfiguration({
  dimensionOptions,
  metrics,
  model,
  onPreview,
  onUpdate,
  previewing,
  sortOptions,
  widget,
}: {
  dimensionOptions: SemanticModelVersion["definition"]["dimensions"];
  metrics: MetricVersion[];
  model?: SemanticModelVersion;
  onPreview: () => void;
  onUpdate: (update: Partial<BuilderWidget>) => void;
  previewing: boolean;
  sortOptions: Array<{ value: string; label: string }>;
  widget: BuilderWidget;
}) {
  const modelMetrics = metrics.filter(
    (item) => item.definition.model_id === widget.modelId,
  );
  const validation = validateWidget(widget);
  const singleMetric = SINGLE_METRIC_CHARTS.has(widget.chartType);
  const multiDimension = widget.chartType === "table";
  const dimensionRequired = ["pie", "funnel"].includes(widget.chartType);
  const selectedMetricLabels = widget.metricIds.flatMap((metricId) => {
    const metric = modelMetrics.find((item) => item.metric_id === metricId);
    return metric
      ? [metric.definition.display_name || metric.definition.name]
      : [];
  });
  const selectedDimensionLabels = widget.dimensionNames.flatMap(
    (dimensionName) => {
      const dimension = dimensionOptions.find(
        (item) => item.name === dimensionName,
      );
      return dimension ? [dimension.description || dimension.name] : [];
    },
  );

  function toggleMetric(metricId: string) {
    if (singleMetric) {
      onUpdate({ metricIds: [metricId] });
      return;
    }
    const metricIds = widget.metricIds.includes(metricId)
      ? widget.metricIds.filter((item) => item !== metricId)
      : [...widget.metricIds, metricId];
    onUpdate({ metricIds });
  }

  function toggleDimension(dimensionName: string) {
    if (widget.dimensionNames.includes(dimensionName)) {
      onUpdate({
        dimensionNames: widget.dimensionNames.filter(
          (item) => item !== dimensionName,
        ),
      });
      return;
    }
    const dimensionNames =
      widget.chartType === "table"
        ? [...widget.dimensionNames, dimensionName]
        : [dimensionName];
    onUpdate({ dimensionNames });
  }

  function changeChartType(chartType: ChartType) {
    const metricIds = SINGLE_METRIC_CHARTS.has(chartType)
      ? widget.metricIds.slice(0, 1)
      : widget.metricIds;
    const dimensionNames = chartType === "metric_card"
      ? []
      : chartType === "table"
        ? widget.dimensionNames
        : widget.dimensionNames.slice(0, 1);
    onUpdate({ chartType, metricIds, dimensionNames });
  }

  return (
    <div className="builder-config-inner">
      <div className="builder-panel-heading">
        <span>组件配置</span>
        <small>{model?.definition.name || widget.modelId}</small>
      </div>
      <p className="builder-config-context">
        修改画布中当前选中的组件，查询条件变化后会自动重新计算预览。
      </p>
      <label>
        标题
        <input
          onChange={(event) => onUpdate({ title: event.target.value })}
          value={widget.title}
        />
      </label>
      <label>
        图形
        <select
          onChange={(event) => changeChartType(event.target.value as ChartType)}
          value={widget.chartType}
        >
          {CHART_TYPES.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
      </label>

      <section
        aria-labelledby={`metric-options-${widget.key}`}
        className="builder-config-section"
      >
        <div className="builder-config-section-heading">
          <h3 id={`metric-options-${widget.key}`}>指标</h3>
          <small>
            {singleMetric
              ? "单选"
              : widget.chartType === "scatter"
                ? `选择 2 项 · 已选 ${widget.metricIds.length}/2`
                : `可多选 · 已选 ${widget.metricIds.length} 项`}
          </small>
        </div>
        {selectedMetricLabels.length ? (
          <p
            aria-live="polite"
            className="builder-option-summary"
            title={selectedMetricLabels.join("、")}
          >
            已选：{selectedMetricLabels.join(" → ")}
          </p>
        ) : null}
        <div className="builder-option-list">
          {modelMetrics.map((metric) => {
            const checked = widget.metricIds.includes(metric.metric_id);
            const disabled =
              !checked &&
              widget.chartType === "scatter" &&
              widget.metricIds.length >= 2;
            return (
              <label
                className={`${checked ? "selected" : ""}${disabled ? " disabled" : ""}`}
                key={metric.metric_id}
                title={disabled ? "散点图最多选择两个指标" : undefined}
              >
                <input
                  checked={checked}
                  disabled={disabled}
                  name={singleMetric ? `metric-${widget.key}` : undefined}
                  onChange={() => toggleMetric(metric.metric_id)}
                  type={singleMetric ? "radio" : "checkbox"}
                  value={metric.metric_id}
                />
                <span>{metric.definition.display_name || metric.definition.name}</span>
                <small>v{metric.version}</small>
              </label>
            );
          })}
        </div>
      </section>

      {widget.chartType !== "metric_card" ? (
        <section
          aria-labelledby={`dimension-options-${widget.key}`}
          className="builder-config-section"
        >
          <div className="builder-config-section-heading">
            <h3 id={`dimension-options-${widget.key}`}>维度</h3>
            <small>
              {multiDimension
                ? `可多选 · 已选 ${widget.dimensionNames.length} 项`
                : dimensionRequired
                  ? "必选 1 项"
                  : "单选，可取消分组"}
            </small>
          </div>
          {selectedDimensionLabels.length ? (
            <p
              aria-live="polite"
              className="builder-option-summary"
              title={selectedDimensionLabels.join("、")}
            >
              已选：{selectedDimensionLabels.join(" → ")}
            </p>
          ) : null}
          <div className="builder-option-list">
            {!multiDimension && !dimensionRequired ? (
              <label className={widget.dimensionNames.length ? "" : "selected"}>
                <input
                  checked={!widget.dimensionNames.length}
                  name={`dimension-${widget.key}`}
                  onChange={() => onUpdate({ dimensionNames: [] })}
                  type="radio"
                  value=""
                />
                <span>不分组</span>
                <small>无维度</small>
              </label>
            ) : null}
            {dimensionOptions.map((dimension) => {
              const checked = widget.dimensionNames.includes(dimension.name);
              return (
                <label
                  className={checked ? "selected" : ""}
                  key={dimension.name}
                >
                  <input
                    checked={checked}
                    name={
                      multiDimension ? undefined : `dimension-${widget.key}`
                    }
                    onChange={() => toggleDimension(dimension.name)}
                    type={multiDimension ? "checkbox" : "radio"}
                    value={dimension.name}
                  />
                  <span>{dimension.description || dimension.name}</span>
                  <small>{dimension.data_type}</small>
                </label>
              );
            })}
          </div>
        </section>
      ) : null}

      {widget.dimensionNames.some(isTemporalDimension) ? (
        <label>
          时间粒度
          <select
            onChange={(event) => onUpdate({ grain: event.target.value as TimeGrain })}
            value={widget.grain}
          >
            <option value="day">按日</option>
            <option value="week">按周</option>
            <option value="month">按月</option>
            <option value="quarter">按季度</option>
            <option value="year">按年</option>
          </select>
        </label>
      ) : null}

      <div className="builder-inline-fields">
        <label>
          开始日期
          <input
            onChange={(event) => onUpdate({ timeStart: event.target.value })}
            type="date"
            value={widget.timeStart}
          />
        </label>
        <label>
          结束日期
          <input
            onChange={(event) => onUpdate({ timeEnd: event.target.value })}
            type="date"
            value={widget.timeEnd}
          />
        </label>
      </div>

      <label>
        排序
        <span className="builder-sort-row">
          <select
            onChange={(event) => onUpdate({ sortField: event.target.value })}
            value={widget.sortField}
          >
            <option value="">不指定</option>
            {sortOptions.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
          <select
            onChange={(event) =>
              onUpdate({ sortDirection: event.target.value as "asc" | "desc" })
            }
            value={widget.sortDirection}
          >
            <option value="desc">降序</option>
            <option value="asc">升序</option>
          </select>
        </span>
      </label>

      <section
        aria-labelledby={`dimension-filters-${widget.key}`}
        className="builder-config-section"
      >
        <div className="builder-config-section-heading">
          <h3 id={`dimension-filters-${widget.key}`}>维度筛选</h3>
          <button
            onClick={() =>
              onUpdate({
                filters: [
                  ...widget.filters,
                  {
                    field: dimensionOptions[0]?.name ?? "",
                    operator: "eq",
                    value: "",
                  },
                ],
              })
            }
            type="button"
          >
            + 添加
          </button>
        </div>
        <div className="builder-filter-list">
          {widget.filters.map((filter, index) => {
            const emptyValue = ["is_null", "not_null"].includes(filter.operator);
            return (
              <div className="builder-filter-row" key={`${index}-${filter.field}`}>
                <select
                  onChange={(event) => {
                    const filters = [...widget.filters];
                    filters[index] = { ...filter, field: event.target.value };
                    onUpdate({ filters });
                  }}
                  value={filter.field}
                >
                  {dimensionOptions.map((dimension) => (
                    <option key={dimension.name} value={dimension.name}>
                      {dimension.description || dimension.name}
                    </option>
                  ))}
                </select>
                <select
                  onChange={(event) => {
                    const filters = [...widget.filters];
                    filters[index] = { ...filter, operator: event.target.value };
                    onUpdate({ filters });
                  }}
                  value={filter.operator}
                >
                  {FILTER_OPERATORS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <input
                  disabled={emptyValue}
                  onChange={(event) => {
                    const filters = [...widget.filters];
                    filters[index] = { ...filter, value: event.target.value };
                    onUpdate({ filters });
                  }}
                  placeholder={emptyValue ? "无需填写" : "筛选值"}
                  value={filter.value}
                />
                <button
                  onClick={() =>
                    onUpdate({
                      filters: widget.filters.filter((_, itemIndex) => itemIndex !== index),
                    })
                  }
                  title="删除筛选"
                  type="button"
                >
                  ×
                </button>
              </div>
            );
          })}
          {!widget.filters.length ? (
            <p>尚未添加筛选条件，查询仅受当前账号的数据权限约束。</p>
          ) : null}
        </div>
      </section>

      <div className="builder-inline-fields">
        <label>
          宽度
          <select
            onChange={(event) => onUpdate({ width: Number(event.target.value) })}
            value={widget.width}
          >
            <option value={4}>1/3 画布</option>
            <option value={6}>半幅</option>
            <option value={8}>2/3 画布</option>
            <option value={12}>整行</option>
          </select>
        </label>
        <label>
          高度
          <select
            onChange={(event) => onUpdate({ height: Number(event.target.value) })}
            value={widget.height}
          >
            <option value={3}>紧凑</option>
            <option value={5}>标准</option>
            <option value={7}>加高</option>
          </select>
        </label>
      </div>
      <label>
        返回行数上限
        <input
          max={10000}
          min={10}
          onChange={(event) => onUpdate({ limit: Number(event.target.value) || 100 })}
          type="number"
          value={widget.limit}
        />
      </label>

      {validation ? <div className="builder-validation">{validation}</div> : null}
      <button
        className="button button-secondary builder-preview-button"
        disabled={previewing || Boolean(validation)}
        onClick={onPreview}
        type="button"
      >
        <Icon name="refresh" size={15} />
        {previewing ? "正在预览..." : "刷新预览"}
      </button>
    </div>
  );
}

function buildInitialState(
  draft: DashboardDraft | undefined,
  metrics: MetricVersion[],
  models: SemanticModelVersion[],
  savedViews: SavedView[],
): BuilderWidget[] {
  if (!draft) return [];
  return draft.widgets.flatMap((widget, index) => {
    if (widget.query_spec && widget.chart_spec) {
      return [
        widgetFromInline(
          `widget_${index}`,
          widget.title || widget.chart_spec.title,
          widget.query_spec,
          widget.chart_spec,
          metrics,
          models,
          widget,
        ),
      ];
    }
    if (widget.view_id) {
      const view = savedViews.find((item) => item.view_id === widget.view_id);
      if (view) {
        return [
          widgetFromInline(
            `widget_${index}`,
            widget.title || view.name,
            view.query_spec,
            view.chart_spec,
            metrics,
            models,
            widget,
          ),
        ];
      }
    }
    return [];
  });
}

function widgetFromInline(
  key: string,
  title: string,
  querySpec: QuerySpec,
  chartSpec: ChartSpec,
  metrics: MetricVersion[],
  models: SemanticModelVersion[],
  layout?: {
    column?: number;
    row?: number;
    width?: number;
    height?: number;
  },
): BuilderWidget {
  const metricIndex = new Map(metrics.map((item) => [item.metric_id, item]));
  const modelId = querySpec.model_ids[0]?.model_id ?? "";
  const metricVersions: Record<string, number> = {};
  for (const metric of querySpec.metrics) {
    const version = metric.version ?? metricIndex.get(metric.metric_id)?.version;
    if (version !== undefined) metricVersions[metric.metric_id] = version;
  }
  const model = models.find(
    (item) => item.definition.model_id === modelId,
  );
  const firstTimeDimension = querySpec.dimensions.find((dimension) =>
    model?.definition.dimensions.some(
      (item) => item.name === dimension.name && isTemporalDimension(item.data_type),
    ),
  );
  return {
    key,
    title: title || chartSpec.title,
    modelId,
    modelVersion:
      querySpec.model_ids[0]?.version ?? model?.version,
    metricIds: querySpec.metrics.map((item) => item.metric_id),
    metricVersions,
    dimensionNames: querySpec.dimensions.map((item) => item.name),
    grain: isTimeGrain(firstTimeDimension?.grain)
      ? firstTimeDimension.grain
      : "day",
    filters: querySpec.filters.map((item) => ({
      field: item.field,
      operator: item.operator,
      value: filterValueToText(item.value),
    })),
    sortField: querySpec.order_by[0]?.field ?? "",
    sortDirection: querySpec.order_by[0]?.direction ?? "desc",
    timeStart: querySpec.time_range
      ? isoToDateInput(querySpec.time_range.start, querySpec.time_range.timezone)
      : "",
    timeEnd: querySpec.time_range
      ? isoToDateInput(
          new Date(
            new Date(querySpec.time_range.end).getTime() - 86_400_000,
          ).toISOString(),
          querySpec.time_range.timezone,
        )
      : "",
    limit: querySpec.limit,
    chartType: chartSpec.chart_type,
    width: Math.min(12, Math.max(4, layout?.width ?? 6)),
    height: Math.min(7, Math.max(3, layout?.height ?? 5)),
    column: layout?.column ?? 0,
    row: layout?.row ?? 0,
  };
}

function buildQuerySpec(
  widget: BuilderWidget,
  metrics: MetricVersion[],
  models: SemanticModelVersion[],
): QuerySpec {
  const model = models.find(
    (item) => item.definition.model_id === widget.modelId,
  );
  const metricIndex = new Map(metrics.map((item) => [item.metric_id, item]));
  const dimensionIndex = new Map(
    (model?.definition.dimensions ?? []).map((item) => [item.name, item]),
  );
  const dimensions = widget.dimensionNames.flatMap((name) => {
    const dimension = dimensionIndex.get(name);
    if (!dimension) return [];
    return [
      {
        name,
        grain: isTemporalDimension(dimension.data_type) ? widget.grain : null,
      },
    ];
  });
  const outputFields = new Set([
    ...widget.dimensionNames,
    ...widget.metricIds,
  ]);
  const orderBy =
    widget.sortField && outputFields.has(widget.sortField)
      ? [{ field: widget.sortField, direction: widget.sortDirection }]
      : [];
  return {
    model_ids: [
      {
        model_id: widget.modelId,
        version: widget.modelVersion ?? model?.version ?? null,
      },
    ],
    metrics: widget.metricIds.map((metricId) => ({
      metric_id: metricId,
      version:
        widget.metricVersions[metricId] ?? metricIndex.get(metricId)?.version ?? null,
    })),
    query_mode: queryModeFor(widget),
    dimensions,
    filters: widget.filters
      .filter(
        (item) =>
          item.field &&
          (["is_null", "not_null"].includes(item.operator) ||
            item.value.trim().length > 0),
      )
      .map((item) =>
        buildFilter(item, dimensionIndex.get(item.field)?.data_type),
      ),
    metric_filters: [],
    time_range: buildTimeRange(widget, model),
    order_by: orderBy,
    limit: Math.min(10_000, Math.max(1, widget.limit)),
  };
}

function buildChartSpec(
  widget: BuilderWidget,
  metrics: MetricVersion[],
  models: SemanticModelVersion[],
): ChartSpec {
  const metricLabels: Record<string, string> = {};
  const metricIndex = new Map(metrics.map((item) => [item.metric_id, item]));
  const model = models.find(
    (item) => item.definition.model_id === widget.modelId,
  );
  const dimensionIndex = new Map(
    (model?.definition.dimensions ?? []).map((item) => [item.name, item]),
  );
  for (const metricId of widget.metricIds) {
    const definition = metricIndex.get(metricId)?.definition;
    metricLabels[metricId] =
      definition?.display_name || definition?.name || metricId;
  }
  for (const dimension of widget.dimensionNames) {
    metricLabels[dimension] =
      dimensionIndex.get(dimension)?.description || dimension;
  }
  const metricIds = widget.metricIds;
  const dimensions = widget.dimensionNames;
  let x: string | null = dimensions[0] ?? null;
  let y = metricIds;
  let color: string | null = dimensions[1] ?? null;
  if (widget.chartType === "metric_card") {
    x = null;
    y = metricIds.slice(0, 1);
    color = null;
  } else if (widget.chartType === "pie" || widget.chartType === "funnel") {
    y = metricIds.slice(0, 1);
    color = null;
  } else if (widget.chartType === "scatter") {
    x = metricIds[1] ?? null;
    y = metricIds.slice(0, 1);
    color = dimensions[0] ?? null;
  }
  return {
    chart_type: widget.chartType,
    title: widget.title.trim() || "未命名组件",
    encoding: { x, y, color },
    labels: metricLabels,
  };
}

function buildFilter(
  filter: BuilderFilter,
  dataType?: string,
): FilterExpr {
  if (["is_null", "not_null"].includes(filter.operator)) {
    return { field: filter.field, operator: filter.operator, value: null };
  }
  const rawValues = ["in", "not_in"].includes(filter.operator)
    ? filter.value
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean)
    : filter.value.trim();
  if (Array.isArray(rawValues)) {
    return {
      field: filter.field,
      operator: filter.operator,
      value: rawValues.map((value) => coerceFilterValue(value, dataType)),
    };
  }
  return {
    field: filter.field,
    operator: filter.operator,
    value: coerceFilterValue(rawValues, dataType),
  };
}

function buildTimeRange(
  widget: BuilderWidget,
  model?: SemanticModelVersion,
): QuerySpec["time_range"] {
  if (!widget.timeStart && !widget.timeEnd) return null;
  if (!widget.timeStart || !widget.timeEnd) return null;
  const timezone = model?.definition.timezone || "UTC";
  return {
    start: zonedStart(widget.timeStart, timezone),
    end: zonedStart(addDays(widget.timeEnd, 1), timezone),
    timezone,
    field: model?.definition.default_time_dimension ?? null,
  };
}

function validateWidget(widget: BuilderWidget): string | undefined {
  if (!widget.modelId || !widget.metricIds.length) {
    return "请至少选择一个指标";
  }
  if (SINGLE_METRIC_CHARTS.has(widget.chartType) && widget.metricIds.length !== 1) {
    return `${chartTypeLabel(widget.chartType)}只能选择一个指标`;
  }
  if (widget.chartType === "scatter" && widget.metricIds.length !== 2) {
    return "散点图需要选择两个指标";
  }
  if (
    ["pie", "funnel"].includes(widget.chartType) &&
    !widget.dimensionNames.length
  ) {
    return `${chartTypeLabel(widget.chartType)}需要至少一个维度`;
  }
  if (Boolean(widget.timeStart) !== Boolean(widget.timeEnd)) {
    return "开始日期和结束日期需要同时填写";
  }
  if (widget.timeStart && widget.timeEnd && widget.timeStart > widget.timeEnd) {
    return "开始日期不能晚于结束日期";
  }
  const emptyFilter = widget.filters.find(
    (item) =>
      !item.field ||
      (!["is_null", "not_null"].includes(item.operator) && !item.value.trim()),
  );
  if (emptyFilter) return "请补全或删除未填写值的筛选条件";
  return undefined;
}

function dimensionsFor(
  model: SemanticModelVersion | undefined,
  metrics: MetricVersion[],
) {
  const dimensions = model?.definition.dimensions ?? [];
  if (!metrics.length) return dimensions;
  return dimensions.filter((dimension) =>
    metrics.every((metric) => {
      const supported = metric.definition.supported_dimensions;
      return (
        !supported.length ||
        supported.includes("*") ||
        supported.includes(dimension.name)
      );
    }),
  );
}

function sortableFields(
  widget: BuilderWidget,
  model: SemanticModelVersion | undefined,
  metrics: MetricVersion[],
) {
  const dimensions = model?.definition.dimensions ?? [];
  const metricIndex = new Map(metrics.map((item) => [item.metric_id, item]));
  return [
    ...widget.dimensionNames.map((name) => ({
      value: name,
      label: dimensions.find((item) => item.name === name)?.description || name,
    })),
    ...widget.metricIds.map((metricId) => ({
      value: metricId,
      label:
        metricIndex.get(metricId)?.definition.display_name ||
        metricIndex.get(metricId)?.definition.name ||
        metricId,
    })),
  ];
}

function queryModeFor(widget: BuilderWidget): string {
  if (["pie", "funnel"].includes(widget.chartType)) return "distribution";
  if (widget.chartType === "line") return "trend";
  if (widget.sortField && widget.chartType === "bar") return "ranking";
  return "metric_aggregate";
}

function coerceFilterValue(value: string, dataType?: string): unknown {
  if (["integer", "number"].includes(dataType ?? "")) {
    const number = Number(value);
    return Number.isFinite(number) ? number : value;
  }
  if (dataType === "boolean") {
    return value.toLowerCase() === "true" || value === "1";
  }
  return value;
}

function filterValueToText(value: unknown): string {
  if (Array.isArray(value)) return value.map(String).join(", ");
  if (value === null || value === undefined) return "";
  return String(value);
}

function packWidgets(widgets: BuilderWidget[]): BuilderWidget[] {
  let column = 0;
  let row = 0;
  let rowHeight = 0;
  return widgets.map((widget) => {
    if (column > 0 && column + widget.width > 12) {
      row += rowHeight;
      column = 0;
      rowHeight = 0;
    }
    const packed = { ...widget, column, row };
    column += widget.width;
    rowHeight = Math.max(rowHeight, widget.height);
    if (column >= 12) {
      row += rowHeight;
      column = 0;
      rowHeight = 0;
    }
    return packed;
  });
}

function previewSignature(widget: BuilderWidget): string {
  return JSON.stringify({
    modelId: widget.modelId,
    modelVersion: widget.modelVersion,
    metricIds: widget.metricIds,
    metricVersions: widget.metricVersions,
    dimensionNames: widget.dimensionNames,
    grain: widget.grain,
    filters: widget.filters,
    sortField: widget.sortField,
    sortDirection: widget.sortDirection,
    timeStart: widget.timeStart,
    timeEnd: widget.timeEnd,
    limit: widget.limit,
    chartType: widget.chartType,
  });
}

function isTemporalDimension(value: unknown): boolean {
  if (typeof value === "string") {
    return ["date", "datetime"].includes(value.toLowerCase());
  }
  if (value && typeof value === "object" && "name" in value) {
    const dimension = value as {
      name: string;
      data_type: string;
    };
    return ["date", "datetime"].includes(dimension.data_type.toLowerCase());
  }
  return false;
}

function isTimeGrain(value: unknown): value is TimeGrain {
  return ["day", "week", "month", "quarter", "year"].includes(
    String(value),
  );
}

function chartTypeLabel(value: ChartType): string {
  return CHART_TYPES.find((item) => item.value === value)?.label ?? value;
}

function addDays(date: string, days: number): string {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

function zonedStart(date: string, timezone: string): string {
  const utcMidnight = new Date(`${date}T00:00:00Z`);
  const offsetMinutes = timezoneOffsetMinutes(timezone, utcMidnight);
  return new Date(utcMidnight.getTime() - offsetMinutes * 60_000).toISOString();
}

function timezoneOffsetMinutes(timezone: string, date: Date): number {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      hour: "2-digit",
      hourCycle: "h23",
      minute: "2-digit",
      timeZone: timezone,
      timeZoneName: "longOffset",
    }).formatToParts(date);
    const offset = parts.find((part) => part.type === "timeZoneName")?.value ?? "GMT";
    const match = offset.match(/GMT([+-])(\d{2}):(\d{2})/);
    if (!match) return 0;
    const minutes = Number(match[2]) * 60 + Number(match[3]);
    return match[1] === "+" ? minutes : -minutes;
  } catch {
    return 0;
  }
}

function isoToDateInput(value: string, timezone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    day: "2-digit",
    month: "2-digit",
    timeZone: timezone,
    year: "numeric",
  }).formatToParts(new Date(value));
  const get = (type: string) =>
    parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

