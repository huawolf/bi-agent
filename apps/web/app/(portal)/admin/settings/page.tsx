"use client";

import { FormEvent, useEffect, useState } from "react";

import {
  getEmbeddingSettings,
  getLlmSettings,
  updateEmbeddingSettings,
  updateLlmSettings,
} from "@/lib/api";
import type { EmbeddingSettings, LlmSettings } from "@/lib/types";

import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

type SavedSection = "llm" | "embedding";

export default function AdminSettingsPage() {
  const [settings, setSettings] = useState<LlmSettings>();
  const [endpoint, setEndpoint] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [timeoutSeconds, setTimeoutSeconds] = useState(30);
  const [enabled, setEnabled] = useState(true);
  const [clearApiKey, setClearApiKey] = useState(false);

  const [embeddingSettings, setEmbeddingSettings] =
    useState<EmbeddingSettings>();
  const [embeddingEndpoint, setEmbeddingEndpoint] = useState("");
  const [embeddingModelName, setEmbeddingModelName] = useState("");
  const [embeddingRevision, setEmbeddingRevision] = useState("");
  const [embeddingDimension, setEmbeddingDimension] = useState(1024);
  const [embeddingTimeoutSeconds, setEmbeddingTimeoutSeconds] = useState(8);
  const [embeddingBatchSize, setEmbeddingBatchSize] = useState(32);
  const [embeddingMaxConcurrency, setEmbeddingMaxConcurrency] = useState(3);
  const [embeddingEnabled, setEmbeddingEnabled] = useState(true);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<SavedSection>();
  const [savedSection, setSavedSection] = useState<SavedSection>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    Promise.all([getLlmSettings(), getEmbeddingSettings()])
      .then(([llmSettings, embeddingSettings]) => {
        setSettings(llmSettings);
        setEndpoint(llmSettings.endpoint ?? "");
        setModel(llmSettings.model ?? "");
        setTimeoutSeconds(llmSettings.timeout_seconds);
        setEnabled(llmSettings.enabled);

        setEmbeddingSettings(embeddingSettings);
        setEmbeddingEndpoint(embeddingSettings.endpoint ?? "");
        setEmbeddingModelName(embeddingSettings.model ?? "");
        setEmbeddingRevision(embeddingSettings.revision ?? "");
        setEmbeddingDimension(embeddingSettings.dimension);
        setEmbeddingTimeoutSeconds(embeddingSettings.timeout_seconds);
        setEmbeddingBatchSize(embeddingSettings.batch_size);
        setEmbeddingMaxConcurrency(embeddingSettings.max_concurrency);
        setEmbeddingEnabled(embeddingSettings.enabled);
      })
      .catch((cause: unknown) =>
        setError(
          cause instanceof Error ? cause.message : "平台设置加载失败",
        ),
      )
      .finally(() => setLoading(false));
  }, []);

  async function saveLlm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving("llm");
    setSavedSection(undefined);
    setError(undefined);
    try {
      const updated = await updateLlmSettings({
        endpoint: endpoint.trim(),
        model: model.trim(),
        api_key: apiKey.trim() || undefined,
        clear_api_key: clearApiKey,
        timeout_seconds: timeoutSeconds,
        enabled,
      });
      setSettings(updated);
      setApiKey("");
      setClearApiKey(false);
      setSavedSection("llm");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "模型设置保存失败");
    } finally {
      setSaving(undefined);
    }
  }

  async function saveEmbedding(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving("embedding");
    setSavedSection(undefined);
    setError(undefined);
    try {
      const updated = await updateEmbeddingSettings({
        endpoint: embeddingEndpoint.trim(),
        model: embeddingModelName.trim(),
        revision: embeddingRevision.trim(),
        dimension: embeddingDimension,
        timeout_seconds: embeddingTimeoutSeconds,
        batch_size: embeddingBatchSize,
        max_concurrency: embeddingMaxConcurrency,
        enabled: embeddingEnabled,
      });
      setEmbeddingSettings(updated);
      setSavedSection("embedding");
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Embedding 设置保存失败",
      );
    } finally {
      setSaving(undefined);
    }
  }

  if (loading) return <PageLoading label="正在读取平台设置..." />;

  const modelAvailable = Boolean(
    settings?.enabled && settings.endpoint && settings.model,
  );
  const embeddingAvailable = Boolean(
    embeddingSettings?.enabled &&
      embeddingSettings.endpoint &&
      embeddingSettings.model &&
      embeddingSettings.revision &&
      embeddingSettings.dimension > 0,
  );
  const embeddingNumbersValid =
    embeddingDimension >= 1 &&
    embeddingDimension <= 16384 &&
    embeddingTimeoutSeconds > 0 &&
    embeddingTimeoutSeconds <= 600 &&
    embeddingBatchSize >= 1 &&
    embeddingBatchSize <= 1024 &&
    embeddingMaxConcurrency >= 1 &&
    embeddingMaxConcurrency <= 64;
  const embeddingFormComplete = Boolean(
    embeddingNumbersValid &&
      (!embeddingEnabled ||
        (embeddingEndpoint.trim() &&
          embeddingModelName.trim() &&
          embeddingRevision.trim())),
  );

  return (
    <div className="page-stack admin-page">
      <PageHeader
        description="统一维护问数模型与向量检索连接。API Key 加密保存且不会通过接口回传明文。"
        eyebrow="ADMIN SETTINGS"
        title="模型与平台设置"
      />
      {error ? <InlineError message={error} /> : null}
      {savedSection ? (
        <div className="success-banner">
          <Icon name="check" size={16} />
          {savedSection === "embedding"
            ? "Embedding 配置已保存，下一次问数会按最新规格加载检索索引。"
            : "模型设置已保存，新的问数请求将使用最新配置。"}
        </div>
      ) : null}

      <section className="admin-settings-layout">
        <div className="settings-form-stack">
          <form
            className="surface-card settings-form"
            onSubmit={(event) => void saveLlm(event)}
          >
            <div className="card-heading compact-heading">
              <div>
                <span className="section-kicker">LLM CONNECTION</span>
                <h2>智能分析模型</h2>
              </div>
              <label className="switch-field">
                <input
                  checked={enabled}
                  onChange={(event) => setEnabled(event.target.checked)}
                  type="checkbox"
                />
                <span>{enabled ? "已启用" : "已停用"}</span>
              </label>
            </div>
            <p className="settings-description">
              平台只允许模型生成经过结构和语义校验的 QuerySpec，SQL 继续由确定性语义编译器生成。
            </p>
            <div className="settings-fields">
              <label>
                LLM Endpoint
                <input
                  onChange={(event) => setEndpoint(event.target.value)}
                  placeholder="https://api.example.com/v1"
                  value={endpoint}
                />
                <small>填写 OpenAI 兼容服务的基础地址，系统会调用 /chat/completions。</small>
              </label>
              <label>
                默认模型
                <input
                  onChange={(event) => setModel(event.target.value)}
                  placeholder="模型名称"
                  value={model}
                />
              </label>
              <label>
                API Key
                <input
                  autoComplete="new-password"
                  onChange={(event) => setApiKey(event.target.value)}
                  placeholder={
                    settings?.api_key_configured
                      ? `已配置（尾号 ${settings.api_key_hint ?? "***"}），输入新值可轮换`
                      : "输入 API Key"
                  }
                  type="password"
                  value={apiKey}
                />
                <small>密钥采用认证加密后写入控制面，页面和 API 永远不会返回明文。</small>
              </label>
              <label>
                请求超时（秒）
                <input
                  max={600}
                  min={1}
                  onChange={(event) =>
                    setTimeoutSeconds(Number(event.target.value))
                  }
                  step={1}
                  type="number"
                  value={timeoutSeconds}
                />
              </label>
            </div>
            {settings?.api_key_configured ? (
              <label className="clear-secret">
                <input
                  checked={clearApiKey}
                  onChange={(event) => setClearApiKey(event.target.checked)}
                  type="checkbox"
                />
                <span>清除当前 API Key</span>
              </label>
            ) : null}
            <div className="settings-form-footer">
              <span>
                {settings?.updated_at
                  ? `最近更新 ${new Date(settings.updated_at).toLocaleString("zh-CN")} · ${settings.updated_by ?? "管理员"}`
                  : "尚未保存平台级配置"}
              </span>
              <button
                className="button button-primary"
                disabled={saving === "llm" || !endpoint.trim() || !model.trim()}
                type="submit"
              >
                {saving === "llm" ? "正在保存..." : "保存模型配置"}
              </button>
            </div>
          </form>

          <form
            className="surface-card settings-form"
            onSubmit={(event) => void saveEmbedding(event)}
          >
            <div className="card-heading compact-heading">
              <div>
                <span className="section-kicker">EMBEDDING CONNECTION</span>
                <h2>向量检索模型</h2>
              </div>
              <label className="switch-field">
                <input
                  checked={embeddingEnabled}
                  onChange={(event) =>
                    setEmbeddingEnabled(event.target.checked)
                  }
                  type="checkbox"
                />
                <span>{embeddingEnabled ? "已启用" : "已停用"}</span>
              </label>
            </div>
            <p className="settings-description">
              用于语义实体和业务知识的向量召回。修改服务、模型、修订标识或向量维度后，系统会按新规格重建索引。
            </p>
            <div className="settings-fields">
              <label>
                Embedding Endpoint
                <input
                  onChange={(event) =>
                    setEmbeddingEndpoint(event.target.value)
                  }
                  placeholder="https://api.example.com/v1"
                  value={embeddingEndpoint}
                />
                <small>填写 OpenAI 兼容服务的基础地址，系统会调用 /embeddings。</small>
              </label>
              <label>
                Embedding 模型
                <input
                  onChange={(event) =>
                    setEmbeddingModelName(event.target.value)
                  }
                  placeholder="例如 baai/bge-m3"
                  value={embeddingModelName}
                />
              </label>
              <label>
                模型修订标识
                <input
                  onChange={(event) =>
                    setEmbeddingRevision(event.target.value)
                  }
                  placeholder="例如 openrouter-baai-bge-m3"
                  value={embeddingRevision}
                />
                <small>用于区分同名模型的不同向量规格，变更后会创建新的索引代次。</small>
              </label>
              <label>
                向量维度
                <input
                  max={16384}
                  min={1}
                  onChange={(event) =>
                    setEmbeddingDimension(Number(event.target.value))
                  }
                  step={1}
                  type="number"
                  value={embeddingDimension}
                />
                <small>必须与服务实际返回的向量长度一致。</small>
              </label>
              <label>
                请求超时（秒）
                <input
                  max={600}
                  min={1}
                  onChange={(event) =>
                    setEmbeddingTimeoutSeconds(Number(event.target.value))
                  }
                  step={1}
                  type="number"
                  value={embeddingTimeoutSeconds}
                />
              </label>
              <label>
                批大小
                <input
                  max={1024}
                  min={1}
                  onChange={(event) =>
                    setEmbeddingBatchSize(Number(event.target.value))
                  }
                  step={1}
                  type="number"
                  value={embeddingBatchSize}
                />
              </label>
              <label>
                最大并发
                <input
                  max={64}
                  min={1}
                  onChange={(event) =>
                    setEmbeddingMaxConcurrency(Number(event.target.value))
                  }
                  step={1}
                  type="number"
                  value={embeddingMaxConcurrency}
                />
              </label>
            </div>
            <p className="settings-note">
              <Icon name="data" size={16} />
              <span>
                认证复用当前 LLM API Key。Embedding 服务不可用时，精确别名和 BM25 检索继续工作。
              </span>
            </p>
            <div className="settings-form-footer">
              <span>
                {embeddingSettings?.updated_at
                  ? `最近更新 ${new Date(embeddingSettings.updated_at).toLocaleString("zh-CN")} · ${embeddingSettings.updated_by ?? "管理员"}`
                  : "尚未保存平台级配置，当前使用环境变量或默认值"}
              </span>
              <button
                className="button button-primary"
                disabled={saving === "embedding" || !embeddingFormComplete}
                type="submit"
              >
                {saving === "embedding"
                  ? "正在保存..."
                  : "保存 Embedding 配置"}
              </button>
            </div>
          </form>
        </div>

        <aside className="surface-card settings-status-card">
          <div className="settings-status-section">
            <span className="settings-status-icon">
              <Icon name="robot" size={23} />
            </span>
            <span className="section-kicker">LLM STATUS</span>
            <h2>{modelAvailable ? "模型连接已配置" : "未配置可用模型"}</h2>
            <p>
              {modelAvailable
                ? "数据 Agent 将使用当前模型生成结构化查询，SQL 仍由确定性语义编译器生成。"
                : "数据 Agent 必须配置并启用 LLM。完成配置前，问数、知识咨询、归因和报告均不可用。"}
            </p>
            <dl>
              <div>
                <dt>认证状态</dt>
                <dd>{settings?.api_key_configured ? "密钥已配置" : "未配置密钥"}</dd>
              </div>
              <div>
                <dt>API Key 尾号</dt>
                <dd>{settings?.api_key_hint ?? "—"}</dd>
              </div>
              <div>
                <dt>超时</dt>
                <dd>{settings?.timeout_seconds ?? timeoutSeconds} 秒</dd>
              </div>
              <div>
                <dt>配置来源</dt>
                <dd>{settings?.updated_at ? "平台数据库" : "环境变量"}</dd>
              </div>
            </dl>
          </div>

          <div className="settings-status-divider" />

          <div className="settings-status-section">
            <span className="settings-status-icon embedding-icon">
              <Icon name="search" size={23} />
            </span>
            <span className="section-kicker">EMBEDDING STATUS</span>
            <h2>
              {embeddingAvailable
                ? "Embedding 已配置"
                : embeddingSettings?.enabled === false
                  ? "Embedding 已停用"
                  : "Embedding 配置不完整"}
            </h2>
            <p>
              {embeddingAvailable
                ? "语义检索将使用当前向量模型；规格变化后会在下一次问数时重建索引。"
                : embeddingSettings?.enabled === false
                  ? "向量通道保持关闭，精确别名、BM25 和维度值检索继续提供候选。"
                  : "请补全 Endpoint、模型和修订标识后保存配置。"}
            </p>
            <dl>
              <div>
                <dt>认证方式</dt>
                <dd>复用 LLM API Key</dd>
              </div>
              <div>
                <dt>向量维度</dt>
                <dd>{embeddingSettings?.dimension ?? embeddingDimension}</dd>
              </div>
              <div>
                <dt>批量 / 并发</dt>
                <dd>
                  {embeddingSettings?.batch_size ?? embeddingBatchSize} /{" "}
                  {embeddingSettings?.max_concurrency ??
                    embeddingMaxConcurrency}
                </dd>
              </div>
              <div>
                <dt>配置来源</dt>
                <dd>
                  {embeddingSettings?.updated_at
                    ? "平台数据库"
                    : "环境变量 / 默认值"}
                </dd>
              </div>
            </dl>
          </div>
        </aside>
      </section>
    </div>
  );
}
