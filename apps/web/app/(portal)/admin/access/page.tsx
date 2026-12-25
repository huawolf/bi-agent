"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

import {
  addAccessGroupMember,
  createAccessGrant,
  createAccessGroup,
  getAccessGrants,
  getAccessGroups,
  getMetrics,
  getSemanticModels,
} from "@/lib/api";
import type {
  AccessGroup,
  DataAccessGrant,
  MetricVersion,
  SemanticModelVersion,
} from "@/lib/types";

import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

type ResourceType = "metric" | "dimension" | "semantic_model";

export default function AdminAccessPage() {
  const [groups, setGroups] = useState<AccessGroup[]>([]);
  const [grants, setGrants] = useState<DataAccessGrant[]>([]);
  const [metrics, setMetrics] = useState<MetricVersion[]>([]);
  const [models, setModels] = useState<SemanticModelVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();

  const [groupName, setGroupName] = useState("");
  const [groupDescription, setGroupDescription] = useState("");
  const [memberGroupId, setMemberGroupId] = useState("");
  const [memberUserId, setMemberUserId] = useState("");
  const [subjectType, setSubjectType] = useState<"user" | "group">("group");
  const [subjectId, setSubjectId] = useState("");
  const [resourceType, setResourceType] = useState<ResourceType>("metric");
  const [resourceId, setResourceId] = useState("");
  const [capability, setCapability] = useState<"discover" | "use" | "manage">("use");
  const [effect, setEffect] = useState<"allow" | "deny">("allow");
  const [expiresAt, setExpiresAt] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    async function load() {
      try {
        const [groupItems, grantItems, metricItems, modelItems] = await Promise.all([
          getAccessGroups(),
          getAccessGrants(),
          getMetrics(),
          getSemanticModels(),
        ]);
        setGroups(groupItems);
        setGrants(grantItems);
        setMetrics(metricItems);
        setModels(modelItems);
        setMemberGroupId(groupItems[0]?.group_id ?? "");
        setResourceId(metricItems[0]?.metric_id ?? "");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "访问权限加载失败");
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, []);

  const resourceOptions = useMemo(() => {
    if (resourceType === "metric") {
      return metrics.map((item) => ({ value: item.metric_id, label: item.definition.display_name || item.definition.name }));
    }
    if (resourceType === "semantic_model") {
      return models.map((item) => ({ value: item.definition.model_id, label: item.definition.name }));
    }
    return models.flatMap((item) => item.definition.dimensions.map((dimension) => ({
      value: dimension.dimension_id || dimension.name,
      label: `${item.definition.name} · ${dimension.description || dimension.name}`,
    })));
  }, [metrics, models, resourceType]);

  async function refresh() {
    const [groupItems, grantItems] = await Promise.all([
      getAccessGroups(),
      getAccessGrants(),
    ]);
    setGroups(groupItems);
    setGrants(grantItems);
    if (!memberGroupId && groupItems[0]) setMemberGroupId(groupItems[0].group_id);
  }

  async function submitGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!groupName.trim()) return;
    setSaving(true);
    setError(undefined);
    try {
      await createAccessGroup({ name: groupName.trim(), description: groupDescription.trim() });
      setGroupName("");
      setGroupDescription("");
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "用户组创建失败");
    } finally {
      setSaving(false);
    }
  }

  async function submitMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!memberGroupId || !memberUserId.trim()) return;
    setSaving(true);
    setError(undefined);
    try {
      await addAccessGroupMember(memberGroupId, memberUserId.trim());
      setMemberUserId("");
      setError("成员已加入用户组，下一次请求立即生效");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "成员添加失败");
    } finally {
      setSaving(false);
    }
  }

  async function submitGrant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!subjectId.trim() || !resourceId) return;
    setSaving(true);
    setError(undefined);
    try {
      await createAccessGrant({
        subject_type: subjectType,
        subject_id: subjectId.trim(),
        resource_type: resourceType,
        resource_id: resourceId,
        capability,
        effect,
        expires_at: expiresAt ? new Date(expiresAt).toISOString() : null,
      });
      setSubjectId("");
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "数据授权失败");
    } finally {
      setSaving(false);
    }
  }

  function changeResourceType(value: ResourceType) {
    setResourceType(value);
    if (value === "metric") setResourceId(metrics[0]?.metric_id ?? "");
    else if (value === "semantic_model") setResourceId(models[0]?.definition.model_id ?? "");
    else setResourceId(models[0]?.definition.dimensions[0]?.dimension_id || models[0]?.definition.dimensions[0]?.name || "");
  }

  if (loading) return <PageLoading label="正在读取数据授权..." />;

  return (
    <div className="page-stack admin-page">
      <PageHeader
        description="按用户和用户组控制指标、维度与语义模型。显式拒绝优先，授权在查询、对话、看板和机器人中统一生效。"
        eyebrow="DATA ACCESS"
        title="用户与数据权限"
      />
      {error ? <InlineError message={error} /> : null}

      <section className="access-summary-row">
        <Summary label="用户组" value={groups.length} />
        <Summary label="数据授权" value={grants.length} />
        <Summary label="指标资产" value={metrics.length} />
        <Summary label="维度资产" value={models.reduce((sum, item) => sum + item.definition.dimensions.length, 0)} />
      </section>

      <section className="admin-access-grid">
        <form className="surface-card access-card" onSubmit={(event) => void submitGroup(event)}>
          <div className="card-heading compact-heading">
            <div><span className="section-kicker">ACCESS GROUPS</span><h2>创建用户组</h2></div>
          </div>
          <div className="settings-fields">
            <label>用户组名称<input onChange={(event) => setGroupName(event.target.value)} placeholder="例如：华东运营组" value={groupName} /></label>
            <label>说明<input onChange={(event) => setGroupDescription(event.target.value)} placeholder="这个组负责的业务范围" value={groupDescription} /></label>
          </div>
          <button className="button button-secondary" disabled={saving || !groupName.trim()} type="submit">创建用户组</button>
        </form>

        <form className="surface-card access-card" onSubmit={(event) => void submitMember(event)}>
          <div className="card-heading compact-heading">
            <div><span className="section-kicker">GROUP MEMBERS</span><h2>添加组成员</h2></div>
          </div>
          <div className="settings-fields">
            <label>用户组<select onChange={(event) => setMemberGroupId(event.target.value)} value={memberGroupId}>{groups.map((group) => <option key={group.group_id} value={group.group_id}>{group.name} · {group.group_id}</option>)}</select></label>
            <label>用户账号<input onChange={(event) => setMemberUserId(event.target.value)} placeholder="user@example.com" value={memberUserId} /></label>
          </div>
          <button className="button button-secondary" disabled={saving || !memberGroupId || !memberUserId.trim()} type="submit">加入用户组</button>
        </form>
      </section>

      <form className="surface-card access-grant-form" onSubmit={(event) => void submitGrant(event)}>
        <div className="card-heading compact-heading">
          <div><span className="section-kicker">CREATE GRANT</span><h2>授予指标和维度权限</h2></div>
          <span className="count-badge">一次授权立即生效</span>
        </div>
        <div className="grant-form-grid">
          <label>授权对象<select onChange={(event) => setSubjectType(event.target.value as "user" | "group")} value={subjectType}><option value="group">用户组</option><option value="user">用户</option></select></label>
          <label>{subjectType === "group" ? "用户组" : "用户账号"}{subjectType === "group" ? <select onChange={(event) => setSubjectId(event.target.value)} value={subjectId}><option value="">请选择</option>{groups.map((group) => <option key={group.group_id} value={group.group_id}>{group.name}</option>)}</select> : <input onChange={(event) => setSubjectId(event.target.value)} placeholder="user@example.com" value={subjectId} />}</label>
          <label>资产类型<select onChange={(event) => changeResourceType(event.target.value as ResourceType)} value={resourceType}><option value="metric">指标</option><option value="dimension">维度</option><option value="semantic_model">语义模型</option></select></label>
          <label>具体资产<select onChange={(event) => setResourceId(event.target.value)} value={resourceId}>{resourceOptions.map((item) => <option key={item.value} value={item.value}>{item.label} · {item.value}</option>)}</select></label>
          <label>能力<select onChange={(event) => setCapability(event.target.value as typeof capability)} value={capability}><option value="use">可使用（查询、看板和对话）</option><option value="discover">可发现</option><option value="manage">可管理</option></select></label>
          <label>规则<select onChange={(event) => setEffect(event.target.value as "allow" | "deny")} value={effect}><option value="allow">允许</option><option value="deny">显式拒绝</option></select></label>
          <label>到期时间（可选）<input onChange={(event) => setExpiresAt(event.target.value)} type="datetime-local" value={expiresAt} /></label>
        </div>
        <div className="settings-form-footer">
          <span>查询执行时会重新校验；分享看板不会自动转授指标权限。</span>
          <button className="button button-primary" disabled={saving || !subjectId.trim() || !resourceId} type="submit">{saving ? "正在保存..." : "保存授权"}</button>
        </div>
      </form>

      <section className="surface-card grant-table-card">
        <div className="card-heading compact-heading">
          <div><span className="section-kicker">ACTIVE RULES</span><h2>数据授权规则</h2></div>
          <span className="count-badge">{grants.length} 条</span>
        </div>
        <div className="grant-table">
          {grants.map((grant) => (
            <article key={grant.grant_id}>
              <span className={`grant-effect ${grant.effect}`}>{grant.effect === "deny" ? "拒绝" : "允许"}</span>
              <div><strong>{grant.subject_type === "group" ? "组" : "用户"} · {grant.subject_id}</strong><small>{grant.capability} · {grant.created_by || "系统"}</small></div>
              <div><strong>{grant.resource_type} · {grant.resource_id}</strong><small>{grant.expires_at ? `到期 ${new Date(grant.expires_at).toLocaleString("zh-CN")}` : "长期有效"}</small></div>
              <code>{grant.grant_id.slice(0, 8)}</code>
            </article>
          ))}
          {!grants.length ? <div className="compact-empty"><span><Icon name="catalog" size={22} /></span><strong>暂无个人或用户组授权</strong><p>旧角色策略仍可被读取，新授权建议统一配置在用户组上。</p></div> : null}
        </div>
      </section>
    </div>
  );
}

function Summary({ label, value }: { label: string; value: number }) {
  return <article className="summary-card"><span className="summary-icon"><Icon name="check" size={18} /></span><div><small>{label}</small><strong>{value}</strong></div></article>;
}
