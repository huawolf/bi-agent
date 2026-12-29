export type ResultColumn = {
  name: string;
  data_type: string;
};

export type Principal = {
  tenant_id: string;
  user_id: string;
  roles: string[];
};

export type UserAccount = {
  user_id: string;
  tenant_id: string;
  display_name: string;
  roles: string[];
  enabled: boolean;
  created_at: string;
};

export type AuthSession = {
  access_token: string;
  token_type: "bearer";
  expires_at: string;
  principal: Principal;
};

export type MetricVersionCitation = {
  metric_id: string;
  version: number;
  citation: string;
};

export type TimeRange = {
  start: string;
  end: string;
  timezone: string;
  field?: string | null;
};

export type FilterExpr = {
  field: string;
  operator: string;
  value: unknown;
};

export type DimensionSelection = {
  name: string;
  alias?: string | null;
  grain?: string | null;
};

export type QuerySpec = {
  model_ids: Array<{ model_id: string; version?: number | null }>;
  metrics: Array<{ metric_id: string; version?: number | null }>;
  query_mode?: string;
  dimensions: DimensionSelection[];
  filters: FilterExpr[];
  metric_filters?: Array<{
    metric_id: string;
    operator: string;
    value: number;
  }>;
  time_range?: TimeRange | null;
  order_by: Array<{ field: string; direction: "asc" | "desc" }>;
  limit: number;
};

export type ResultSet = {
  query_run_id: string;
  columns: ResultColumn[];
  rows: Array<Record<string, unknown>>;
  total_rows?: number | null;
  truncated: boolean;
  metric_versions: MetricVersionCitation[];
  time_range?: TimeRange | null;
  source_snapshot?: string | null;
  execution_time_ms: number;
  warnings: string[];
};

export type ChartSpec = {
  chart_type:
    | "bar"
    | "line"
    | "pie"
    | "metric_card"
    | "table"
    | "scatter"
    | "funnel";
  title: string;
  encoding: {
    x?: string | null;
    y: string[];
    color?: string | null;
  };
  labels: Record<string, string>;
};

export type SavedView = {
  view_id: string;
  name: string;
  description: string;
  owner?: string | null;
  query_spec: QuerySpec;
  chart_spec: ChartSpec;
  query_run_id?: string | null;
  metric_versions: MetricVersionCitation[];
  created_at: string;
  updated_at: string;
};

export type TextBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "text";
  content: string;
};

export type TableBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "table";
  query_run_id: string;
  columns: ResultColumn[];
  rows: Array<Record<string, unknown>>;
  total_rows?: number | null;
  truncated: boolean;
};

export type ChartBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "chart";
  query_run_id: string;
  chart: ChartSpec;
};

export type ActionBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "action";
  action: "save_to_workspace";
  label: string;
  suggested_name?: string | null;
};

export type ArtifactRefBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "artifact_ref";
  artifact_type: "saved_view";
  artifact_id: string;
  label: string;
};

export type KnowledgeCitation = {
  document_id: string;
  chunk_id: string;
  title: string;
  snippet: string;
  source_ref?: string | null;
  score: number;
};

export type SourcesBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "sources";
  citations: KnowledgeCitation[];
};

export type ContributionItem = {
  dimension_value: string;
  current_value: number;
  baseline_value: number;
  delta: number;
  growth_rate?: number | null;
  contribution_share?: number | null;
  current_query_run_id: string;
  baseline_query_run_id: string;
};

export type AnalysisFinding = {
  finding_type: "observation" | "calculation" | "hypothesis" | "conclusion";
  title: string;
  statement: string;
  evidence_refs: string[];
};

export type AnalysisResult = {
  analysis_run_id: string;
  title: string;
  metric_id: string;
  dimension: string;
  current_value: number;
  baseline_value: number;
  delta: number;
  growth_rate?: number | null;
  contributions: ContributionItem[];
  findings: AnalysisFinding[];
  limitations: string[];
  created_at: string;
};

export type AnalysisBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "analysis";
  analysis: AnalysisResult;
};

export type ReportBlock = {
  block_id: string;
  schema_version: "1.0";
  block_type: "report";
  report_id: string;
  title: string;
  summary: string;
};

export type AnalysisEvent = {
  event: string;
  run_id: string;
  sequence: number;
  task_id?: string | null;
  title?: string | null;
  status?: string | null;
  evidence_ids: string[];
  message?: string | null;
  error_code?: string | null;
};

export type MessageBlock =
  | TextBlock
  | TableBlock
  | ChartBlock
  | ActionBlock
  | ArtifactRefBlock
  | SourcesBlock
  | AnalysisBlock
  | ReportBlock;

export type ClarificationRequest = {
  clarification_id: string;
  question_id?: string | null;
  reason_code: string;
  slot: string;
  mention?: string | null;
  message: string;
  original_message: string;
  mode: "auto" | "query" | "knowledge" | "analysis" | "report";
  options?: ClarificationOption[];
  state_revision?: number;
};

export type ClarificationOption = {
  option_id: string;
  label: string;
  description?: string;
  entity_type?: string | null;
  entity_id?: string | null;
  version?: number | null;
};

export type ChatTurn = {
  turn_id: string;
  conversation_id: string;
  user_text: string;
  status?: "completed" | "clarification_required" | "failed";
  query_spec?: QuerySpec | null;
  comparison_request?: Record<string, unknown> | null;
  blocks: MessageBlock[];
  result?: ResultSet | null;
  saved_view?: SavedView | null;
  sql_snapshots?: Array<{
    query_run_id: string;
    purpose: string;
    dialect: string;
    sql: string;
    parameters: Record<string, unknown>;
    metric_versions: MetricVersionCitation[];
    corrections?: Array<{
      rule_id: string;
      rule_version: string;
      before?: unknown;
      after?: unknown;
      reason: string;
    }>;
    compiled_at: string;
  }>;
  analysis_events?: AnalysisEvent[];
  clarification?: ClarificationRequest | null;
  error_code?: string | null;
  error_message?: string | null;
  created_at: string;
};

export type ChatAvailability = {
  available: boolean;
  message: string;
};

export type ChatStreamEvent = {
  event:
    | "turn.started"
    | "block.started"
    | "block.delta"
    | "block.completed"
    | "turn.completed"
    | "turn.failed"
    | "analysis.started"
    | "plan.created"
    | "task.started"
    | "task.progress"
    | "task.completed"
    | "task.failed"
    | "evidence.created"
    | "clarification.requested"
    | "report.completed"
    | "analysis.completed"
    | "analysis.failed";
  event_id: string;
  turn_id: string;
  conversation_id: string;
  block?: MessageBlock;
  analysis_event?: AnalysisEvent;
  clarification?: ClarificationRequest | null;
  delta?: string;
  response?: ChatTurn;
  error_code?: string;
  error_message?: string;
};

export type Conversation = {
  conversation_id: string;
  owner?: string | null;
  turns: ChatTurn[];
  context?: ConversationContext | null;
  updated_at: string;
};

export type ConversationContext = {
  conversation_id: string;
  state_revision: number;
  active_question?: string | null;
  mode?: "auto" | "query" | "knowledge" | "analysis" | "report" | null;
  resolved_slots: Record<string, ConversationSlotValue>;
  answered_slots: string[];
  pending_clarification?: ClarificationRequest | null;
  active_query_spec?: QuerySpec | null;
  active_comparison_request?: Record<string, unknown> | null;
  last_successful_turn_id?: string | null;
  recent_turns?: ConversationTurnMemory[];
};

export type ConversationTurnMemory = {
  turn_id: string;
  user_text: string;
  assistant_text?: string;
  status: "completed" | "clarification_required" | "failed";
  query_spec?: QuerySpec | null;
  comparison_request?: Record<string, unknown> | null;
  clarification?: ClarificationRequest | null;
  result?: ConversationResultMemory | null;
  created_at: string;
};

export type ConversationResultMemory = {
  query_run_id: string;
  columns: ResultColumn[];
  rows: Array<Record<string, unknown>>;
  total_rows?: number | null;
  truncated: boolean;
};

export type ConversationSlotValue = {
  value: string;
  source: "question" | "answer" | "selected_option" | "derived";
  mention?: string | null;
  entity?: {
    entity_type: string;
    entity_id: string;
    version?: number | null;
  } | null;
};

export type ConversationSummary = {
  conversation_id: string;
  title: string;
  preview: string;
  turn_count: number;
  updated_at: string;
};

export type MetricVersion = {
  metric_id: string;
  version: number;
  definition: {
    name: string;
    display_name?: string | null;
    english_name?: string | null;
    synonyms: string[];
    description: string;
    formula_description: string;
    model_id: string;
    metric_type: "atomic" | "derived" | "ratio" | "cumulative" | "conversion";
    aggregation?: string | null;
    expression?: string | null;
    base_metrics: Array<{
      metric_id: string;
      version?: number | null;
    }>;
    filters: FilterExpr[];
    time_dimension?: string | null;
    timezone?: string | null;
    unit?: string | null;
    currency?: string | null;
    owner?: string | null;
    approver?: string | null;
    domain?: string | null;
    business_line?: string | null;
    tags: string[];
    tier?: string | null;
    sensitivity: string;
    precision?: number | null;
    null_policy: string;
    additivity: string;
    supported_dimensions: string[];
    excluded_dimensions: string[];
  };
  change_note: string;
  published_at: string;
  published_by?: string | null;
};

export type DataSource = {
  data_source_id: string;
  name: string;
  kind: string;
  connection_ref: string;
  snapshot_version?: number | null;
  last_sync_at?: string | null;
};

export type CatalogColumn = {
  name: string;
  data_type: string;
  nullable: boolean;
  ordinal_position: number;
};

export type CatalogTable = {
  schema_name: string;
  table_name: string;
  columns: CatalogColumn[];
};

export type CatalogSnapshot = {
  data_source_id: string;
  version: number;
  captured_at: string;
  tables: CatalogTable[];
};

export type DimensionDefinition = {
  dimension_id?: string | null;
  name: string;
  expression: string;
  data_type: string;
  description: string;
  synonyms: string[];
  values: Array<{
    value: string;
    display_name?: string | null;
    aliases: string[];
    hierarchy_path: string[];
  }>;
};

export type SemanticModelVersion = {
  definition: {
    model_id: string;
    name: string;
    description: string;
    dataset_name: string;
    table_name: string;
    default_time_dimension: string;
    timezone: string;
    dimensions: DimensionDefinition[];
  };
  version: number;
  published_at: string;
  published_by?: string | null;
};

export type LineageNode = {
  node_id: string;
  node_type:
    | "datasource"
    | "table"
    | "field"
    | "semantic_model"
    | "metric"
    | "transformation"
    | "chart"
    | "dashboard"
    | "report"
    | "data_product"
    | "robot";
  name: string;
  metadata: Record<string, unknown>;
};

export type LineageEdge = {
  source_id: string;
  target_id: string;
  evidence_type: "declared" | "sql_parsed" | "runtime" | "inferred";
  evidence: string;
};

export type LineageGraph = {
  nodes: LineageNode[];
  edges: LineageEdge[];
};

export type DashboardWidget = {
  view_id?: string | null;
  query_spec?: QuerySpec | null;
  chart_spec?: ChartSpec | null;
  title?: string | null;
  column: number;
  row: number;
  width: number;
  height: number;
};

export type DashboardVersion = {
  dashboard_id: string;
  name: string;
  description: string;
  folder: string;
  owner?: string | null;
  visibility: "private" | "restricted" | "tenant";
  audiences: Array<{ subject_type: "user" | "group"; subject_id: string }>;
  widgets: DashboardWidget[];
  version: number;
  change_note: string;
  published_at: string;
  published_by?: string | null;
};

export type DashboardDraft = {
  dashboard_id: string;
  name: string;
  description: string;
  folder: string;
  owner?: string | null;
  visibility: "private" | "restricted" | "tenant";
  audiences: Array<{ subject_type: "user" | "group"; subject_id: string }>;
  widgets: DashboardWidget[];
  draft_revision: number;
  latest_published_version?: number | null;
  updated_at: string;
};

export type AccessRequirement = {
  resource_type: "semantic_model" | "metric" | "dimension";
  resource_id: string;
  parent_model_id?: string | null;
  capability: "discover" | "use" | "manage";
};

export type DashboardWidgetAccess = {
  widget: DashboardWidget;
  allowed: boolean;
  view_name?: string | null;
  query_spec?: QuerySpec | null;
  chart_spec?: ChartSpec | null;
  required_resources: AccessRequirement[];
  denied_resources: AccessRequirement[];
};

export type CustomDashboardSummary = {
  dashboard_id: string;
  name: string;
  description: string;
  folder: string;
  owner?: string | null;
  visibility: "private" | "restricted" | "tenant";
  version: number;
  accessible_widget_count: number;
  total_widget_count: number;
  can_edit: boolean;
  published_at: string;
};

export type CustomDashboardDetail = {
  dashboard: DashboardVersion;
  widgets: DashboardWidgetAccess[];
  can_edit: boolean;
};

export type PersonalDashboardSettings = {
  dashboard_ids: string[];
  robot_ids: string[];
  configured: boolean;
  updated_at?: string | null;
};

export type AccessGroup = {
  group_id: string;
  tenant_id: string;
  name: string;
  description: string;
  created_at: string;
};

export type AccessGroupMember = {
  group_id: string;
  user_id: string;
  tenant_id: string;
  added_at: string;
};

export type DataAccessGrant = {
  grant_id: string;
  tenant_id: string;
  subject_type: "user" | "group";
  subject_id: string;
  resource_type: "semantic_model" | "metric" | "dimension";
  resource_id: string;
  parent_model_id?: string | null;
  capability: "discover" | "use" | "manage";
  effect: "allow" | "deny";
  inherit_children: boolean;
  expires_at?: string | null;
  enabled: boolean;
  created_at: string;
  created_by?: string | null;
};

export type EffectiveAccessSummary = {
  user_id: string;
  group_ids: string[];
  grants: DataAccessGrant[];
};

export type LlmSettings = {
  tenant_id: string;
  endpoint?: string | null;
  model?: string | null;
  api_key_configured: boolean;
  api_key_hint?: string | null;
  timeout_seconds: number;
  enabled: boolean;
  updated_at?: string | null;
  updated_by?: string | null;
};

export type EmbeddingSettings = {
  tenant_id: string;
  endpoint?: string | null;
  model?: string | null;
  revision?: string | null;
  dimension: number;
  timeout_seconds: number;
  batch_size: number;
  max_concurrency: number;
  enabled: boolean;
  updated_at?: string | null;
  updated_by?: string | null;
};

export type DataProductVersion = {
  product_id: string;
  definition: {
    name: string;
    description: string;
    domain: string;
    owner: string;
    resources: Array<{
      resource_type: string;
      resource_id: string;
      version?: number | null;
    }>;
  };
  version: number;
  status: string;
};

export type Robot = {
  robot_id: string;
  definition: {
    name: string;
    description: string;
    question?: string;
    source_turn_id?: string | null;
    capability: "query" | "analysis" | "report" | "knowledge";
    instruction: string;
    sql_snapshots?: Array<{
      query_run_id: string;
      purpose: string;
      dialect: string;
      sql: string;
    }>;
    visible_on_dashboard?: boolean;
    interval_minutes?: number | null;
    enabled: boolean;
  };
  owner?: string | null;
  created_at: string;
  last_run_at?: string | null;
};

export type RobotRun = {
  run_id: string;
  robot_id: string;
  status: "succeeded" | "failed";
  result?: Record<string, unknown> | null;
  error?: string | null;
  started_at: string;
  completed_at: string;
};

export type ReportSection = {
  heading: string;
  content: string;
  evidence_refs: string[];
};

export type ReportDocument = {
  report_id: string;
  title: string;
  description: string;
  owner?: string | null;
  analysis: AnalysisResult;
  sections: ReportSection[];
  created_at: string;
};

export type KnowledgeDocument = {
  document_id: string;
  title: string;
  content: string;
  domain: string;
  tags: string[];
  source_ref?: string | null;
  version: string;
};
