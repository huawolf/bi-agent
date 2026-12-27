"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

import {
  addAccessGroupMember,
  createAccessGrant,
  createAccessGroup,
  getAccessGroupMembers,
  getAccessGrants,
  getAccessGroups,
  getMetrics,
  getSemanticModels,
  getUsers,
  revokeAccessGrant,
} from "@/lib/api";
import type {
  AccessGroup,
  AccessGroupMember,
  DataAccessGrant,
  MetricVersion,
  SemanticModelVersion,
  UserAccount,
} from "@/lib/types";

import { Icon } from "@/components/icons";
import { InlineError, PageHeader, PageLoading } from "@/components/page-header";

type GrantScope = "domain" | "metric" | "dimension";
type ExpiryPreset = "1m" | "3m" | "6m" | "1y";

const EXPIRY_PRESETS: Array<{ key: ExpiryPreset; label: string; months: number }> = [
  { key: "1m", label: "1 个月", months: 1 },
  { key: "3m", label: "3 个月", months: 3 },
  { key: "6m", label: "半年", months: 6 },
  { key: "1y", label: "1 年", months: 12 },
];

function expiryAfterMonths(months: number): string {
  const now = new Date();
  const targetMonth = new Date(
    now.getFullYear(),
    now.getMonth() + months,
    1,
  );
  const lastDay = new Date(
    targetMonth.getFullYear(),
    targetMonth.getMonth() + 1,
    0,
  ).getDate();
  targetMonth.setDate(Math.min(now.getDate(), lastDay));
  targetMonth.setHours(now.getHours(), now.getMinutes(), 0, 0);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${targetMonth.getFullYear()}-${pad(targetMonth.getMonth() + 1)}-${pad(targetMonth.getDate())}T${pad(targetMonth.getHours())}:${pad(targetMonth.getMinutes())}`;
}

export default function AdminAccessPage() {
  const [groups, setGroups] = useState<AccessGroup[]>([]);
  const [membersByGroup, setMembersByGroup] = useState<
    Record<string, AccessGroupMember[]>
  >({});
  const [grants, setGrants] = useState<DataAccessGrant[]>([]);
  const [metrics, setMetrics] = useState<MetricVersion[]>([]);
  const [models, setModels] = useState<SemanticModelVersion[]>([]);
  const [users, setUsers] = useState<UserAccount[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();

  const [groupName, setGroupName] = useState("");
  const [groupDescription, setGroupDescription] = useState("");
  const [memberGroupId, setMemberGroupId] = useState("");
  const [memberUserId, setMemberUserId] = useState("");
  const [subjectType, setSubjectType] = useState<"user" | "group">("group");
  const [subjectId, setSubjectId] = useState("");
  const [domainId, setDomainId] = useState("");
  const [grantScope, setGrantScope] = useState<GrantScope>("metric");
  const [resourceId, setResourceId] = useState("");
  const [capability, setCapability] = useState<"discover" | "use" | "manage">("use");
  const [effect, setEffect] = useState<"allow" | "deny">("allow");
  const [expiresAt, setExpiresAt] = useState("");
  const [expiryPreset, setExpiryPreset] = useState<ExpiryPreset>();
  const [saving, setSaving] = useState(false);
  const [confirmGrantId, setConfirmGrantId] = useState<string>();
  const [revokingGrantId, setRevokingGrantId] = useState<string>();

  useEffect(() => {
    async function load() {
      try {
        const [groupItems, grantItems, metricItems, modelItems, userItems] =
          await Promise.all([
            getAccessGroups(),
            getAccessGrants(),
            getMetrics(),
            getSemanticModels(),
            getUsers(),
          ]);
        const memberEntries = await Promise.all(
          groupItems.map(async (group) => [
            group.group_id,
            await getAccessGroupMembers(group.group_id),
          ] as const),
        );
        setGroups(groupItems);
        setMembersByGroup(Object.fromEntries(memberEntries));
        setGrants(grantItems);
        setMetrics(metricItems);
        setModels(modelItems);
        setUsers(userItems);
        setMemberGroupId(groupItems[0]?.group_id ?? "");
        setDomainId(modelItems[0]?.definition.model_id ?? "");
        setResourceId(metricItems[0]?.metric_id ?? "");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "访问权限加载失败");
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, []);

  useEffect(() => {
    if (loading || !window.location.hash) return;
    const target = document.getElementById(window.location.hash.slice(1));
    target?.scrollIntoView({ block: "start" });
  }, [loading]);

  const selectedModel = useMemo(
    () => models.find((item) => item.definition.model_id === domainId),
    [domainId, models],
  );
  const domainMetrics = useMemo(
    () => metrics.filter((item) => item.definition.model_id === domainId),
    [domainId, metrics],
  );
  const domainDimensions = useMemo(
    () => selectedModel?.definition.dimensions ?? [],
    [selectedModel],
  );

  const resourceOptions = useMemo(() => {
    if (grantScope === "domain") {
      return selectedModel
        ? [
            {
              value: selectedModel.definition.model_id,
              label: selectedModel.definition.name,
            },
          ]
        : [];
    }
    if (grantScope === "metric") {
      return domainMetrics.map((item) => ({
        value: item.metric_id,
        label: item.definition.display_name || item.definition.name,
      }));
    }
    return domainDimensions.map((dimension) => ({
      value: dimension.dimension_id || dimension.name,
      label: dimension.description || dimension.name,
    }));
  }, [domainDimensions, domainMetrics, grantScope, selectedModel]);

  useEffect(() => {
    if (!selectedModel) {
      setResourceId("");
      return;
    }
    if (grantScope === "domain") {
      setResourceId(selectedModel.definition.model_id);
      return;
    }
    if (grantScope === "metric") {
      setResourceId(domainMetrics[0]?.metric_id ?? "");
      return;
    }
    const firstDimension = selectedModel.definition.dimensions[0];
    setResourceId(firstDimension?.dimension_id || firstDimension?.name || "");
  }, [domainMetrics, grantScope, selectedModel]);

  const userNames = useMemo(
    () => new Map(users.map((user) => [user.user_id, user.display_name])),
    [users],
  );
  const memberships = useMemo(() => {
    const result = new Map<string, AccessGroup[]>();
    for (const group of groups) {
      for (const member of membersByGroup[group.group_id] ?? []) {
        result.set(member.user_id, [
          ...(result.get(member.user_id) ?? []),
          group,
        ]);
      }
    }
    return result;
  }, [groups, membersByGroup]);

  const modelNames = useMemo(
    () =>
      new Map(
        models.map((model) => [
          model.definition.model_id,
          model.definition.name,
        ]),
      ),
    [models],
  );
  const metricDefinitions = useMemo(
    () => new Map(metrics.map((metric) => [metric.metric_id, metric])),
    [metrics],
  );
  const dimensionDefinitions = useMemo(() => {
    const result = new Map<
      string,
      { label: string; modelIds: string[] }
    >();
    for (const model of models) {
      for (const dimension of model.definition.dimensions) {
        const id = dimension.dimension_id || dimension.name;
        const existing = result.get(id);
        result.set(id, {
          label: dimension.description || dimension.name,
          modelIds: [
            ...(existing?.modelIds ?? []),
            model.definition.model_id,
          ],
        });
      }
    }
    return result;
  }, [models]);

  function grantDomainLabel(grant: DataAccessGrant): string {
    if (grant.resource_type === "semantic_model") {
      return modelNames.get(grant.resource_id) ?? grant.resource_id;
    }
    if (grant.parent_model_id) {
      return modelNames.get(grant.parent_model_id) ?? grant.parent_model_id;
    }
    if (grant.resource_type === "metric") {
      const modelId = metricDefinitions.get(grant.resource_id)?.definition.model_id;
      return modelNames.get(modelId ?? "") ?? "未归属业务域";
    }
    const modelIds = dimensionDefinitions.get(grant.resource_id)?.modelIds ?? [];
    if (modelIds.length === 1) {
      return modelNames.get(modelIds[0]) ?? "未归属业务域";
    }
    return modelIds.length > 1 ? "共享维度" : "未归属业务域";
  }

  function grantAssetLabel(grant: DataAccessGrant): string {
    if (grant.resource_type === "semantic_model") return "整个业务域";
    if (grant.resource_type === "metric") {
      const definition = metricDefinitions.get(grant.resource_id)?.definition;
      return definition?.display_name || definition?.name || grant.resource_id;
    }
    return dimensionDefinitions.get(grant.resource_id)?.label ?? grant.resource_id;
  }

  async function refresh() {
    const [groupItems, grantItems] = await Promise.all([
      getAccessGroups(),
      getAccessGrants(),
    ]);
    const memberEntries = await Promise.all(
      groupItems.map(async (group) => [
        group.group_id,
        await getAccessGroupMembers(group.group_id),
      ] as const),
    );
    setGroups(groupItems);
    setMembersByGroup(Object.fromEntries(memberEntries));
    setGrants(grantItems);
    if (!memberGroupId && groupItems[0]) setMemberGroupId(groupItems[0].group_id);
  }

  async function submitGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!groupName.trim()) return;
    setSaving(true);
    setError(undefined);
    setNotice(undefined);
    try {
      await createAccessGroup({ name: groupName.trim(), description: groupDescription.trim() });
      setGroupName("");
      setGroupDescription("");
      await refresh();
      setNotice("用户组已创建");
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
    setNotice(undefined);
    try {
      await addAccessGroupMember(memberGroupId, memberUserId.trim());
      setMemberUserId("");
      setNotice("成员已加入用户组，下一次请求立即生效");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "成员添加失败");
    } finally {
      setSaving(false);
    }
  }

  async function submitGrant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!subjectId.trim() || !domainId || !resourceId) return;
    setSaving(true);
    setError(undefined);
    setNotice(undefined);
    try {
      await createAccessGrant({
        subject_type: subjectType,
        subject_id: subjectId.trim(),
        resource_type: grantScope === "domain" ? "semantic_model" : grantScope,
        resource_id: resourceId,
        parent_model_id: grantScope === "domain" ? null : domainId,
        capability,
        effect,
        inherit_children: grantScope === "domain",
        expires_at: expiresAt ? new Date(expiresAt).toISOString() : null,
      });
      setSubjectId("");
      setExpiresAt("");
      setExpiryPreset(undefined);
      await refresh();
      setNotice("数据授权已保存并立即生效");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "数据授权失败");
    } finally {
      setSaving(false);
    }
  }

  async function revokeGrant(grant: DataAccessGrant) {
    if (confirmGrantId !== grant.grant_id) {
      setConfirmGrantId(grant.grant_id);
      return;
    }
    setRevokingGrantId(grant.grant_id);
    setError(undefined);
    setNotice(undefined);
    try {
      await revokeAccessGrant(grant.grant_id);
      setGrants((current) =>
        current.filter((item) => item.grant_id !== grant.grant_id),
      );
      setConfirmGrantId(undefined);
      setNotice("授权已撤销，后续查询将立即按剩余权限重新校验");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "撤销授权失败");
    } finally {
      setRevokingGrantId(undefined);
    }
  }

  function chooseExpiryPreset(key: ExpiryPreset, months: number) {
    setExpiresAt(expiryAfterMonths(months));
    setExpiryPreset(key);
  }

  if (loading) return <PageLoading label="正在读取数据授权..." />;

  return (
    <div className="page-stack admin-page">
      <PageHeader
        description="先选择业务域，再控制整个业务域、指标或维度。显式拒绝优先，授权在查询、对话、看板和数字 Agent 中统一生效。"
        eyebrow="DATA ACCESS"
        title="用户与数据权限"
      />
      <datalist id="access-user-options">
        {users.map((user) => (
          <option key={user.user_id} value={user.user_id}>
            {user.display_name}
          </option>
        ))}
      </datalist>
      {error ? <InlineError message={error} /> : null}
      {notice ? (
        <div className="success-banner">
          <Icon name="check" size={16} />
          {notice}
        </div>
      ) : null}

      <section className="access-summary-row">
        <Summary label="演示用户" value={users.length} />
        <Summary label="用户组" value={groups.length} />
        <Summary label="数据授权" value={grants.length} />
        <Summary label="业务域" value={models.length} />
        <Summary label="指标资产" value={metrics.length} />
        <Summary label="维度资产" value={models.reduce((sum, item) => sum + item.definition.dimensions.length, 0)} />
      </section>

      <section className="surface-card access-directory">
        <div className="card-heading compact-heading">
          <div>
            <span className="section-kicker">IDENTITY DIRECTORY</span>
            <h2>演示用户与用户组</h2>
          </div>
          <span className="count-badge">
            {users.length} 个账号 · {groups.length} 个用户组
          </span>
        </div>
        <div className="access-directory-grid">
          <div className="directory-column">
            <div className="section-mini-heading">
              <span>用户目录</span>
              <small>统一演示密码见登录页</small>
            </div>
            <div className="user-directory">
              {users.map((user) => (
                <article key={user.user_id}>
                  <span className="directory-avatar">
                    {user.display_name.slice(0, 1)}
                  </span>
                  <div>
                    <strong>{user.display_name}</strong>
                    <code>{user.user_id}</code>
                    <div className="directory-tags">
                      {user.roles.map((role) => (
                        <span key={role}>{role}</span>
                      ))}
                      {(memberships.get(user.user_id) ?? []).map((group) => (
                        <span className="group-tag" key={group.group_id}>
                          {group.name}
                        </span>
                      ))}
                    </div>
                  </div>
                </article>
              ))}
            </div>
          </div>
          <div className="directory-column">
            <div className="section-mini-heading">
              <span>用户组与成员</span>
              <small>成员自动继承所在组的授权</small>
            </div>
            <div className="group-directory">
              {groups.map((group) => {
                const members = membersByGroup[group.group_id] ?? [];
                return (
                  <article key={group.group_id}>
                    <div>
                      <strong>{group.name}</strong>
                      <code>{group.group_id}</code>
                    </div>
                    <p>{group.description}</p>
                    <div className="directory-tags">
                      {members.length ? (
                        members.map((member) => (
                          <span key={member.user_id}>
                            {userNames.get(member.user_id) ?? member.user_id}
                          </span>
                        ))
                      ) : (
                        <span>暂无成员</span>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          </div>
        </div>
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
            <label>用户账号<input list="access-user-options" onChange={(event) => setMemberUserId(event.target.value)} placeholder="输入或选择用户账号" value={memberUserId} /></label>
          </div>
          <button className="button button-secondary" disabled={saving || !memberGroupId || !memberUserId.trim()} type="submit">加入用户组</button>
        </form>
      </section>

      <form
        className="surface-card access-grant-form"
        id="grant-form"
        onSubmit={(event) => void submitGrant(event)}
      >
        <div className="card-heading compact-heading">
          <div><span className="section-kicker">CREATE GRANT</span><h2>按业务域授权</h2></div>
          <span className="count-badge">一次授权立即生效</span>
        </div>
        <div className="grant-form-grid">
          <label>授权对象<select onChange={(event) => setSubjectType(event.target.value as "user" | "group")} value={subjectType}><option value="group">用户组</option><option value="user">用户</option></select></label>
          <label>{subjectType === "group" ? "用户组" : "用户账号"}{subjectType === "group" ? <select onChange={(event) => setSubjectId(event.target.value)} value={subjectId}><option value="">请选择</option>{groups.map((group) => <option key={group.group_id} value={group.group_id}>{group.name}</option>)}</select> : <input list="access-user-options" onChange={(event) => setSubjectId(event.target.value)} placeholder="输入或选择用户账号" value={subjectId} />}</label>
          <label>业务域 / 语义模型<select onChange={(event) => setDomainId(event.target.value)} value={domainId}>{models.map((item) => <option key={item.definition.model_id} value={item.definition.model_id}>{item.definition.name} · {item.definition.model_id}</option>)}</select></label>
          <label>授权范围<select onChange={(event) => setGrantScope(event.target.value as GrantScope)} value={grantScope}><option value="metric">指定指标</option><option value="dimension">指定维度</option><option value="domain">整个业务域</option></select></label>
          <label>具体资产<select disabled={grantScope === "domain"} onChange={(event) => setResourceId(event.target.value)} value={resourceId}>{resourceOptions.map((item) => <option key={item.value} value={item.value}>{item.label} · {item.value}</option>)}</select></label>
          <label>能力<select onChange={(event) => setCapability(event.target.value as typeof capability)} value={capability}><option value="use">可使用（查询、看板和对话）</option><option value="discover">可发现</option><option value="manage">可管理</option></select></label>
          <label>规则<select onChange={(event) => setEffect(event.target.value as "allow" | "deny")} value={effect}><option value="allow">允许</option><option value="deny">显式拒绝</option></select></label>
          <div className="expiry-field">
            <div className="expiry-field-heading">
              <span>到期时间（可选）</span>
              {expiresAt ? (
                <button
                  className="expiry-clear"
                  onClick={() => {
                    setExpiresAt("");
                    setExpiryPreset(undefined);
                  }}
                  type="button"
                >
                  清除
                </button>
              ) : null}
            </div>
            <div className="expiry-input-row">
              <input
                onChange={(event) => {
                  setExpiresAt(event.target.value);
                  setExpiryPreset(undefined);
                }}
                type="datetime-local"
                value={expiresAt}
              />
              <select
                aria-label="快捷期限"
                className="expiry-preset-select"
                onChange={(event) => {
                  const preset = EXPIRY_PRESETS.find(
                    (item) => item.key === event.target.value,
                  );
                  if (preset) chooseExpiryPreset(preset.key, preset.months);
                }}
                value={expiryPreset ?? ""}
              >
                <option disabled value="">
                  快捷期限
                </option>
                {EXPIRY_PRESETS.map((preset) => (
                  <option key={preset.key} value={preset.key}>
                    {preset.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>
        <div className="settings-form-footer">
          <span>{grantScope === "domain" ? `将${effect === "deny" ? "拒绝" : "允许"}“${selectedModel?.definition.name ?? "整个业务域"}”下的全部指标和维度，子级显式拒绝优先。` : "本次授权只作用于所选业务域中的指定资产，查询执行时会重新校验。"}</span>
          <button className="button button-primary" disabled={saving || !subjectId.trim() || !resourceId} type="submit">{saving ? "正在保存..." : "保存授权"}</button>
        </div>
      </form>

      <section className="surface-card grant-table-card" id="active-rules">
        <div className="card-heading compact-heading">
          <div><span className="section-kicker">ACTIVE RULES</span><h2>数据授权规则</h2></div>
          <span className="count-badge">{grants.length} 条</span>
        </div>
        <div className="grant-table">
          {grants.map((grant) => (
            <article key={grant.grant_id}>
              <span className={`grant-effect ${grant.effect}`}>{grant.effect === "deny" ? "拒绝" : "允许"}</span>
              <div><strong>{grant.subject_type === "group" ? "组" : "用户"} · {grant.subject_id}</strong><small>{grant.capability} · {grant.created_by || "系统"}</small></div>
              <div>
                <strong>{grantDomainLabel(grant)} · {grantAssetLabel(grant)}</strong>
                <small>
                  {grant.inherit_children ? "子级继承" : grant.parent_model_id ? "仅本业务域" : "兼容授权"}
                  {" · "}
                  {grant.expires_at ? `到期 ${new Date(grant.expires_at).toLocaleString("zh-CN")}` : "长期有效"}
                </small>
              </div>
              <div className="grant-actions">
                <code>{grant.grant_id.slice(0, 8)}</code>
                <button
                  className={confirmGrantId === grant.grant_id ? "confirm" : undefined}
                  disabled={revokingGrantId === grant.grant_id}
                  onClick={() => void revokeGrant(grant)}
                  type="button"
                >
                  {revokingGrantId === grant.grant_id
                    ? "撤销中..."
                    : confirmGrantId === grant.grant_id
                      ? "确认撤销"
                      : "撤销"}
                </button>
                {confirmGrantId === grant.grant_id ? (
                  <button
                    className="cancel"
                    disabled={revokingGrantId === grant.grant_id}
                    onClick={() => setConfirmGrantId(undefined)}
                    type="button"
                  >
                    取消
                  </button>
                ) : null}
              </div>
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
