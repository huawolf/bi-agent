"use client";

import { FormEvent, useEffect, useState } from "react";

import { getLlmSettings, updateLlmSettings } from "@/lib/api";
import type { LlmSettings } from "@/lib/types";

import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

export default function AdminSettingsPage() {
  const [settings, setSettings] = useState<LlmSettings>();
  const [endpoint, setEndpoint] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [timeoutSeconds, setTimeoutSeconds] = useState(30);
  const [enabled, setEnabled] = useState(true);
  const [clearApiKey, setClearApiKey] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string>();

  useEffect(() => {
    getLlmSettings()
      .then((item) => {
        setSettings(item);
        setEndpoint(item.endpoint ?? "");
        setModel(item.model ?? "");
        setTimeoutSeconds(item.timeout_seconds);
        setEnabled(item.enabled);
      })
      .catch((cause: unknown) => setError(cause instanceof Error ? cause.message : "平台设置加载失败"))
      .finally(() => setLoading(false));
  }, []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setSaved(false);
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
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "平台设置保存失败");
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <PageLoading label="正在读取平台设置..." />;

  const modelAvailable = Boolean(
    settings?.enabled && settings.endpoint && settings.model,
  );

  return (
    <div className="page-stack admin-page">
      <PageHeader
        description="统一维护租户使用的 OpenAI 兼容模型连接。API Key 加密保存且不会通过接口回传明文。"
        eyebrow="ADMIN SETTINGS"
        title="模型与平台设置"
      />
      {error ? <InlineError message={error} /> : null}
      {saved ? <div className="success-banner"><Icon name="check" size={16} />设置已保存，新的问数请求将使用最新配置。</div> : null}

      <section className="admin-settings-layout">
        <form className="surface-card settings-form" onSubmit={(event) => void save(event)}>
          <div className="card-heading compact-heading">
            <div>
              <span className="section-kicker">LLM CONNECTION</span>
              <h2>智能分析模型</h2>
            </div>
            <label className="switch-field">
              <input checked={enabled} onChange={(event) => setEnabled(event.target.checked)} type="checkbox" />
              <span>{enabled ? "已启用" : "已停用"}</span>
            </label>
          </div>
          <p className="settings-description">平台只允许模型生成经过结构和语义校验的 QuerySpec，SQL 继续由确定性语义编译器生成。</p>
          <div className="settings-fields">
            <label>
              LLM Endpoint
              <input onChange={(event) => setEndpoint(event.target.value)} placeholder="https://api.example.com/v1" value={endpoint} />
              <small>填写 OpenAI 兼容服务的基础地址，系统会调用 /chat/completions。</small>
            </label>
            <label>
              默认模型
              <input onChange={(event) => setModel(event.target.value)} placeholder="模型名称" value={model} />
            </label>
            <label>
              API Key
              <input autoComplete="new-password" onChange={(event) => setApiKey(event.target.value)} placeholder={settings?.api_key_configured ? `已配置（尾号 ${settings.api_key_hint ?? "***"}），输入新值可轮换` : "输入 API Key"} type="password" value={apiKey} />
              <small>密钥采用认证加密后写入控制面，页面和 API 永远不会返回明文。</small>
            </label>
            <label>
              请求超时（秒）
              <input min={1} max={600} onChange={(event) => setTimeoutSeconds(Number(event.target.value))} step={1} type="number" value={timeoutSeconds} />
            </label>
          </div>
          {settings?.api_key_configured ? (
            <label className="clear-secret">
              <input checked={clearApiKey} onChange={(event) => setClearApiKey(event.target.checked)} type="checkbox" />
              <span>清除当前 API Key</span>
            </label>
          ) : null}
          <div className="settings-form-footer">
            <span>{settings?.updated_at ? `最近更新 ${new Date(settings.updated_at).toLocaleString("zh-CN")} · ${settings.updated_by ?? "管理员"}` : "尚未保存平台级配置"}</span>
            <button className="button button-primary" disabled={saving || !endpoint.trim() || !model.trim()} type="submit">
              {saving ? "正在保存..." : "保存模型配置"}
            </button>
          </div>
        </form>

        <aside className="surface-card settings-status-card">
          <span className="settings-status-icon"><Icon name="robot" size={23} /></span>
          <span className="section-kicker">CURRENT STATUS</span>
          <h2>{modelAvailable ? "模型连接已配置" : "未配置可用模型"}</h2>
          <p>
            {modelAvailable
              ? "数据 Agent 将使用当前模型生成结构化查询，SQL 仍由确定性语义编译器生成。"
              : "数据 Agent 必须配置并启用 LLM。完成配置前，问数、知识咨询、归因和报告均不可用。"}
          </p>
          <dl>
            <div><dt>认证状态</dt><dd>{settings?.api_key_configured ? "密钥已配置" : "未配置密钥"}</dd></div>
            <div><dt>API Key 尾号</dt><dd>{settings?.api_key_hint ?? "—"}</dd></div>
            <div><dt>超时</dt><dd>{settings?.timeout_seconds ?? timeoutSeconds} 秒</dd></div>
            <div><dt>配置来源</dt><dd>{settings?.updated_at ? "平台数据库" : "环境变量"}</dd></div>
          </dl>
        </aside>
      </section>
    </div>
  );
}
