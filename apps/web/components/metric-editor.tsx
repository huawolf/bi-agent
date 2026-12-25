"use client";

import { FormEvent, useMemo, useState } from "react";

import {
  createMetricDraft,
  publishMetric,
  type MetricDraftPayload,
} from "@/lib/api";
import type { SemanticModelVersion } from "@/lib/types";

import { Icon } from "./icons";

export function MetricEditor({
  models,
  onPublished,
  onClose,
}: {
  models: SemanticModelVersion[];
  onPublished: () => Promise<void>;
  onClose: () => void;
}) {
  const [metricId, setMetricId] = useState("");
  const [modelId, setModelId] = useState(models[0]?.definition.model_id ?? "");
  const [name, setName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [englishName, setEnglishName] = useState("");
  const [description, setDescription] = useState("");
  const [formulaDescription, setFormulaDescription] = useState("");
  const [metricType, setMetricType] = useState<"atomic" | "derived">("atomic");
  const [aggregation, setAggregation] = useState<"sum" | "avg" | "min" | "max" | "count" | "count_distinct">("sum");
  const [expression, setExpression] = useState("");
  const [baseMetrics, setBaseMetrics] = useState("");
  const [unit, setUnit] = useState("");
  const [owner, setOwner] = useState("");
  const [approver, setApprover] = useState("");
  const [domain, setDomain] = useState("commerce");
  const [businessLine, setBusinessLine] = useState("");
  const [tags, setTags] = useState("");
  const [tier, setTier] = useState("核心");
  const [precision, setPrecision] = useState("2");
  const [additivity, setAdditivity] = useState("additive");
  const [nullPolicy, setNullPolicy] = useState("preserve");
  const [supportedDimensions, setSupportedDimensions] = useState<string[]>([]);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<string>();

  const selectedModel = useMemo(
    () => models.find((item) => item.definition.model_id === modelId),
    [modelId, models],
  );

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!metricId.trim() || !name.trim() || !expression.trim() || publishing) return;
    setPublishing(true);
    setError(undefined);
    try {
      const bases = baseMetrics
        .split(/[,\n，]/)
        .map((item) => item.trim())
        .filter(Boolean)
        .map((item) => ({ metric_id: item }));
      const definition: MetricDraftPayload["definition"] = {
        model_id: modelId,
        name: name.trim(),
        display_name: displayName.trim() || null,
        english_name: englishName.trim() || null,
        synonyms: [displayName, englishName].filter(Boolean),
        description: description.trim(),
        formula_description: formulaDescription.trim(),
        metric_type: metricType,
        aggregation: metricType === "atomic" ? aggregation : null,
        expression: expression.trim(),
        base_metrics: metricType === "derived" ? bases : [],
        filters: [],
        time_dimension: selectedModel?.definition.default_time_dimension ?? null,
        timezone: selectedModel?.definition.timezone ?? null,
        unit: unit.trim() || null,
        currency: unit.includes("元") ? "CNY" : null,
        owner: owner.trim() || null,
        approver: approver.trim() || null,
        domain: domain.trim() || null,
        business_line: businessLine.trim() || null,
        tags: tags.split(/[,\n，]/).map((item) => item.trim()).filter(Boolean),
        tier: tier.trim() || null,
        sensitivity: "internal",
        precision: precision ? Number(precision) : null,
        null_policy: nullPolicy,
        additivity,
        supported_dimensions: supportedDimensions,
        excluded_dimensions: [],
      };
      const draft = await createMetricDraft({
        metricId: metricId.trim(),
        payload: { definition },
      });
      await publishMetric(draft.metric_id, draft.draft_revision, "通过指标设计器发布");
      await onPublished();
      onClose();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "指标发布失败");
    } finally {
      setPublishing(false);
    }
  }

  return (
    <form className="surface-card metric-editor" onSubmit={(event) => void submit(event)}>
      <div className="card-heading compact-heading">
        <div><span className="section-kicker">METRIC DESIGNER</span><h2>设计新指标</h2></div>
        <button className="button button-secondary" onClick={onClose} type="button">取消</button>
      </div>
      {error ? <div className="error-banner">{error}</div> : null}
      <div className="metric-form-grid">
        <label>稳定 ID<input onChange={(event) => setMetricId(event.target.value)} placeholder="gross_margin_rate" value={metricId} /></label>
        <label>标准名称<input onChange={(event) => setName(event.target.value)} placeholder="毛利额" value={name} /></label>
        <label>展示别名<input onChange={(event) => setDisplayName(event.target.value)} placeholder="业务开放名称" value={displayName} /></label>
        <label>英文名<input onChange={(event) => setEnglishName(event.target.value)} placeholder="Gross margin" value={englishName} /></label>
        <label>语义模型<select onChange={(event) => setModelId(event.target.value)} value={modelId}>{models.map((item) => <option key={item.definition.model_id} value={item.definition.model_id}>{item.definition.name}</option>)}</select></label>
        <label>指标类型<select onChange={(event) => setMetricType(event.target.value as "atomic" | "derived")} value={metricType}><option value="atomic">原子指标</option><option value="derived">派生指标</option></select></label>
        {metricType === "atomic" ? <label>聚合方式<select onChange={(event) => setAggregation(event.target.value as typeof aggregation)} value={aggregation}><option value="sum">SUM</option><option value="avg">AVG</option><option value="count">COUNT</option><option value="count_distinct">COUNT DISTINCT</option><option value="min">MIN</option><option value="max">MAX</option></select></label> : <label>基础指标 ID<input onChange={(event) => setBaseMetrics(event.target.value)} placeholder="paid_revenue, refund_amount" value={baseMetrics} /></label>}
        <label>单位<input onChange={(event) => setUnit(event.target.value)} placeholder="元 / 单 / %" value={unit} /></label>
        <label>负责人<input onChange={(event) => setOwner(event.target.value)} placeholder="finance" value={owner} /></label>
        <label>审批人<input onChange={(event) => setApprover(event.target.value)} placeholder="data_steward" value={approver} /></label>
        <label>业务域<input onChange={(event) => setDomain(event.target.value)} value={domain} /></label>
        <label>业务线<input onChange={(event) => setBusinessLine(event.target.value)} placeholder="零售 / 电商" value={businessLine} /></label>
        <label>标签<input onChange={(event) => setTags(event.target.value)} placeholder="经营, 财务" value={tags} /></label>
        <label>指标等级<input onChange={(event) => setTier(event.target.value)} placeholder="核心 / 通用 / 探索" value={tier} /></label>
        <label>小数位<input max={8} min={0} onChange={(event) => setPrecision(event.target.value)} type="number" value={precision} /></label>
        <label>可加性<select onChange={(event) => setAdditivity(event.target.value)} value={additivity}><option value="additive">可加</option><option value="semi_additive">半可加</option><option value="non_additive">不可加</option></select></label>
        <label>空值规则<select onChange={(event) => setNullPolicy(event.target.value)} value={nullPolicy}><option value="preserve">保留空值</option><option value="zero">按零计算</option><option value="ignore">忽略</option></select></label>
        <label className="wide-field">业务说明<input onChange={(event) => setDescription(event.target.value)} placeholder="解释指标的业务含义" value={description} /></label>
        <label className="wide-field">口径说明<input onChange={(event) => setFormulaDescription(event.target.value)} placeholder="用自然语言描述计算公式与边界" value={formulaDescription} /></label>
        <label className="wide-field">计算表达式<input onChange={(event) => setExpression(event.target.value)} placeholder={metricType === "atomic" ? "paid_amount_cents / 100.0" : "paid_revenue - refund_amount"} value={expression} /></label>
      </div>
      <div className="compatibility-picker">
        <span>明确允许的维度（留空表示遵循语义模型默认兼容范围）</span>
        <div>
          {selectedModel?.definition.dimensions.map((dimension) => {
            const selected = supportedDimensions.includes(dimension.name);
            return (
              <button
                className={selected ? "active" : ""}
                key={dimension.name}
                onClick={() => setSupportedDimensions((current) => selected ? current.filter((item) => item !== dimension.name) : [...current, dimension.name])}
                type="button"
              >
                {dimension.description || dimension.name}
              </button>
            );
          })}
        </div>
      </div>
      <div className="settings-form-footer">
        <span>发布后生成不可变版本，查询和看板会记录实际使用的版本。</span>
        <button className="button button-primary" disabled={publishing || !metricId.trim() || !name.trim() || !expression.trim()} type="submit">
          <Icon name="check" size={16} />{publishing ? "正在发布..." : "发布指标"}
        </button>
      </div>
    </form>
  );
}
