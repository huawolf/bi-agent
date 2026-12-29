import type {
  AccessGroup,
  AccessGroupMember,
  AuthSession,
  CatalogSnapshot,
  ChatAvailability,
  ChatStreamEvent,
  Conversation,
  ConversationSummary,
  CustomDashboardDetail,
  CustomDashboardSummary,
  DashboardDraft,
  DashboardVersion,
  DashboardWidget,
  DataAccessGrant,
  DataProductVersion,
  DataSource,
  EffectiveAccessSummary,
  EmbeddingSettings,
  KnowledgeDocument,
  LineageGraph,
  LlmSettings,
  MetricVersion,
  PersonalDashboardSettings,
  Principal,
  QuerySpec,
  ReportDocument,
  ResultSet,
  Robot,
  RobotRun,
  SavedView,
  SemanticModelVersion,
  UserAccount,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:3102";

const USER_ID = "portal@bi-agent.local";

let accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

function identityHeaders(): Record<string, string> {
  return accessToken
    ? { Authorization: `Bearer ${accessToken}` }
    : { "X-User-Id": USER_ID };
}

async function jsonRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...identityHeaders(),
      ...init?.headers,
    },
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as
      | { error?: { message?: string } }
      | null;
    throw new Error(payload?.error?.message ?? `请求失败（${response.status}）`);
  }
  if (response.status === 204) return undefined as T;
  const body = await response.text();
  return body ? (JSON.parse(body) as T) : (undefined as T);
}

export function login(payload: {
  user_id: string;
  password: string;
  tenant_id?: string;
}): Promise<AuthSession> {
  return jsonRequest<AuthSession>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getCurrentPrincipal(): Promise<Principal> {
  return jsonRequest<Principal>("/api/v1/auth/me");
}

export function getMetrics(): Promise<MetricVersion[]> {
  return jsonRequest<MetricVersion[]>("/api/v1/metrics");
}

export type MetricDraftPayload = {
  metric_id?: string;
  definition: {
    model_id: string;
    name: string;
    display_name?: string | null;
    english_name?: string | null;
    synonyms?: string[];
    description?: string;
    formula_description?: string;
    metric_type: "atomic" | "derived" | "ratio" | "cumulative" | "conversion";
    aggregation?: "sum" | "avg" | "min" | "max" | "count" | "count_distinct" | null;
    expression?: string | null;
    base_metrics?: Array<{ metric_id: string; version?: number | null }>;
    filters?: Array<{ field: string; operator: string; value: unknown }>;
    time_dimension?: string | null;
    timezone?: string | null;
    unit?: string | null;
    currency?: string | null;
    owner?: string | null;
    approver?: string | null;
    domain?: string | null;
    business_line?: string | null;
    tags?: string[];
    tier?: string | null;
    sensitivity?: string;
    precision?: number | null;
    null_policy?: string;
    additivity?: string;
    supported_dimensions?: string[];
    excluded_dimensions?: string[];
  };
};

export function createMetricDraft(args: {
  metricId: string;
  payload: MetricDraftPayload;
}): Promise<{ metric_id: string; draft_revision: number }> {
  return jsonRequest("/api/v1/metrics", {
    method: "POST",
    body: JSON.stringify({ ...args.payload, metric_id: args.metricId }),
  });
}

export function publishMetric(
  metricId: string,
  expectedRevision: number,
  changeNote: string,
): Promise<MetricVersion> {
  return jsonRequest<MetricVersion>(`/api/v1/metrics/${metricId}/publish`, {
    method: "POST",
    body: JSON.stringify({
      expected_revision: expectedRevision,
      change_note: changeNote,
    }),
  });
}

export function getDataSources(): Promise<DataSource[]> {
  return jsonRequest<DataSource[]>("/api/v1/catalog/datasources");
}

export function getCatalogSnapshot(
  dataSourceId: string,
): Promise<CatalogSnapshot> {
  return jsonRequest<CatalogSnapshot>(
    `/api/v1/catalog/datasources/${dataSourceId}/snapshot`,
  );
}

export function syncCatalog(dataSourceId: string): Promise<CatalogSnapshot> {
  return jsonRequest<CatalogSnapshot>(
    `/api/v1/catalog/datasources/${dataSourceId}/sync`,
    { method: "POST" },
  );
}

export function getSemanticModels(): Promise<SemanticModelVersion[]> {
  return jsonRequest<SemanticModelVersion[]>("/api/v1/semantic/models");
}

export function getLineageGraph(
  nodeId?: string,
  depth = 3,
): Promise<LineageGraph> {
  const params = new URLSearchParams({ depth: String(depth) });
  if (nodeId) params.set("node_id", nodeId);
  return jsonRequest<LineageGraph>(`/api/v1/lineage/graph?${params.toString()}`);
}

export function getSavedViews(): Promise<SavedView[]> {
  return jsonRequest<SavedView[]>("/api/v1/workspace/views");
}

export function getDashboards(): Promise<DashboardVersion[]> {
  return jsonRequest<DashboardVersion[]>("/api/v1/dashboards");
}

export function getDashboard(dashboardId: string): Promise<DashboardVersion> {
  return jsonRequest<DashboardVersion>(`/api/v1/dashboards/${dashboardId}`);
}

export function getDashboardDraft(
  dashboardId: string,
): Promise<DashboardDraft> {
  return jsonRequest<DashboardDraft>(
    `/api/v1/dashboards/${dashboardId}/draft`,
  );
}

export function getCustomDashboards(): Promise<CustomDashboardSummary[]> {
  return jsonRequest<CustomDashboardSummary[]>("/api/v1/custom-dashboards");
}

export function getCustomDashboard(
  dashboardId: string,
): Promise<CustomDashboardDetail> {
  return jsonRequest<CustomDashboardDetail>(
    `/api/v1/custom-dashboards/${dashboardId}`,
  );
}

export function deleteCustomDashboard(dashboardId: string): Promise<void> {
  return jsonRequest<void>(`/api/v1/custom-dashboards/${dashboardId}`, {
    method: "DELETE",
  });
}

export function getPersonalDashboardSettings(): Promise<PersonalDashboardSettings> {
  return jsonRequest<PersonalDashboardSettings>(
    "/api/v1/personal-dashboard/settings",
  );
}

export function updatePersonalDashboardSettings(payload: {
  dashboard_ids: string[];
  robot_ids: string[];
}): Promise<PersonalDashboardSettings> {
  return jsonRequest<PersonalDashboardSettings>(
    "/api/v1/personal-dashboard/settings",
    { method: "PUT", body: JSON.stringify(payload) },
  );
}

export function createDashboard(payload: {
  name: string;
  description?: string;
  folder?: string;
  visibility: "private" | "restricted" | "tenant";
  audiences?: Array<{ subject_type: "user" | "group"; subject_id: string }>;
  widgets: Array<{
    view_id?: string | null;
    query_spec?: QuerySpec | null;
    chart_spec?: DashboardWidget["chart_spec"];
    title?: string | null;
    column: number;
    row: number;
    width: number;
    height: number;
  }>;
}): Promise<DashboardDraft> {
  return jsonRequest<DashboardDraft>("/api/v1/dashboards", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateDashboardDraft(
  dashboardId: string,
  payload: {
    name?: string;
    description?: string;
    folder?: string;
    visibility?: "private" | "restricted" | "tenant";
    audiences?: Array<{ subject_type: "user" | "group"; subject_id: string }>;
    widgets?: Array<{
      view_id?: string | null;
      query_spec?: QuerySpec | null;
      chart_spec?: DashboardWidget["chart_spec"];
      title?: string | null;
      column: number;
      row: number;
      width: number;
      height: number;
    }>;
    expected_revision?: number;
  },
): Promise<DashboardDraft> {
  return jsonRequest<DashboardDraft>(
    `/api/v1/dashboards/${dashboardId}/draft`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}

export function publishDashboard(
  dashboardId: string,
  changeNote = "",
): Promise<DashboardVersion> {
  return jsonRequest<DashboardVersion>(
    `/api/v1/dashboards/${dashboardId}/publish`,
    { method: "POST", body: JSON.stringify({ change_note: changeNote }) },
  );
}

export function getAccessGroups(): Promise<AccessGroup[]> {
  return jsonRequest<AccessGroup[]>("/api/v1/governance/groups");
}

export function createAccessGroup(payload: {
  group_id?: string;
  name: string;
  description?: string;
}): Promise<AccessGroup> {
  return jsonRequest<AccessGroup>("/api/v1/governance/groups", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getAccessGroupMembers(
  groupId: string,
): Promise<AccessGroupMember[]> {
  return jsonRequest<AccessGroupMember[]>(
    `/api/v1/governance/groups/${groupId}/members`,
  );
}

export function addAccessGroupMember(
  groupId: string,
  userId: string,
): Promise<void> {
  return jsonRequest<void>(
    `/api/v1/governance/groups/${groupId}/members`,
    { method: "POST", body: JSON.stringify({ user_id: userId }) },
  );
}

export function getAccessGrants(): Promise<DataAccessGrant[]> {
  return jsonRequest<DataAccessGrant[]>("/api/v1/governance/access-grants");
}

export function createAccessGrant(payload: {
  subject_type: "user" | "group";
  subject_id: string;
  resource_type: "semantic_model" | "metric" | "dimension";
  resource_id: string;
  parent_model_id?: string | null;
  capability: "discover" | "use" | "manage";
  effect: "allow" | "deny";
  inherit_children?: boolean;
  expires_at?: string | null;
}): Promise<DataAccessGrant> {
  return jsonRequest<DataAccessGrant>("/api/v1/governance/access-grants", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function revokeAccessGrant(grantId: string): Promise<void> {
  return jsonRequest<void>(
    `/api/v1/governance/access-grants/${grantId}`,
    { method: "DELETE" },
  );
}

export function getMyAccess(): Promise<EffectiveAccessSummary> {
  return jsonRequest<EffectiveAccessSummary>("/api/v1/governance/me");
}

export function getUsers(): Promise<UserAccount[]> {
  return jsonRequest<UserAccount[]>("/api/v1/admin/users");
}

export function getLlmSettings(): Promise<LlmSettings> {
  return jsonRequest<LlmSettings>("/api/v1/admin/settings/llm");
}

export function updateLlmSettings(payload: {
  endpoint?: string;
  model?: string;
  api_key?: string;
  clear_api_key?: boolean;
  timeout_seconds: number;
  enabled: boolean;
}): Promise<LlmSettings> {
  return jsonRequest<LlmSettings>("/api/v1/admin/settings/llm", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getEmbeddingSettings(): Promise<EmbeddingSettings> {
  return jsonRequest<EmbeddingSettings>("/api/v1/admin/settings/embedding");
}

export function updateEmbeddingSettings(payload: {
  endpoint?: string;
  model?: string;
  revision?: string;
  dimension: number;
  timeout_seconds: number;
  batch_size: number;
  max_concurrency: number;
  enabled: boolean;
}): Promise<EmbeddingSettings> {
  return jsonRequest<EmbeddingSettings>("/api/v1/admin/settings/embedding", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getProducts(): Promise<DataProductVersion[]> {
  return jsonRequest<DataProductVersion[]>("/api/v1/products");
}

export function getRobots(available = false): Promise<Robot[]> {
  const suffix = available ? "?available=true" : "";
  return jsonRequest<Robot[]>(`/api/v1/robots${suffix}`);
}

export function getReports(): Promise<ReportDocument[]> {
  return jsonRequest<ReportDocument[]>("/api/v1/reports");
}

export function getReport(reportId: string): Promise<ReportDocument> {
  return jsonRequest<ReportDocument>(`/api/v1/reports/${reportId}`);
}

export function getKnowledgeDocuments(): Promise<KnowledgeDocument[]> {
  return jsonRequest<KnowledgeDocument[]>("/api/v1/knowledge/documents");
}

export function runRobot(robotId: string): Promise<RobotRun> {
  return jsonRequest<RobotRun>(`/api/v1/robots/${robotId}/run`, {
    method: "POST",
  });
}

export function saveAnalysisTurn(
  turnId: string,
  publishToDashboard: boolean,
): Promise<Robot> {
  return jsonRequest<Robot>(`/api/v1/chat/turns/${turnId}/save-analysis`, {
    method: "POST",
    body: JSON.stringify({ publish_to_dashboard: publishToDashboard }),
  });
}

export function getSavedView(viewId: string): Promise<SavedView> {
  return jsonRequest<SavedView>(`/api/v1/workspace/views/${viewId}`);
}

export function runQuery(querySpec: QuerySpec): Promise<ResultSet> {
  return jsonRequest<ResultSet>("/api/v1/semantic/query", {
    method: "POST",
    body: JSON.stringify(querySpec),
  });
}

export function saveView(payload: {
  name: string;
  description?: string;
  query_spec: QuerySpec;
  chart_spec: SavedView["chart_spec"];
  query_run_id?: string | null;
}): Promise<SavedView> {
  return jsonRequest<SavedView>("/api/v1/workspace/views", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getChatAvailability(): Promise<ChatAvailability> {
  return jsonRequest<ChatAvailability>("/api/v1/chat/availability");
}

export function getConversations(): Promise<ConversationSummary[]> {
  return jsonRequest<ConversationSummary[]>("/api/v1/conversations");
}

export function getConversation(conversationId: string): Promise<Conversation> {
  return jsonRequest<Conversation>(
    `/api/v1/conversations/${encodeURIComponent(conversationId)}`,
  );
}

export async function streamChat(
  input: {
    message: string;
    conversation_id?: string;
    conversation_action?: "auto" | "answer" | "new_question" | "reset";
    question_id?: string;
    answers?: Record<string, string>;
    state_revision?: number;
    query_spec?: QuerySpec;
    save_to_workspace?: boolean;
    mode?: "auto" | "query" | "knowledge" | "analysis" | "report";
  },
  onEvent: (event: ChatStreamEvent) => void,
): Promise<void> {
  const response = await fetch(`${API_BASE}/api/v1/chat/turns`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...identityHeaders(),
    },
    body: JSON.stringify(input),
  });
  if (!response.ok || !response.body) {
    const payload = (await response.json().catch(() => null)) as
      | { error?: { message?: string } }
      | null;
    throw new Error(payload?.error?.message ?? `请求失败（${response.status}）`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const data = frame
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim())
        .join("");
      if (data) {
        onEvent(JSON.parse(data) as ChatStreamEvent);
      }
      boundary = buffer.indexOf("\n\n");
    }
    if (done) break;
  }
}
