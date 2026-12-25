# bi-agent overall design

## 1. Product positioning

`bi-agent` is an AI-native business intelligence platform for enterprise data analysis. It provides a relatively complete set of traditional BI capabilities and exposes intelligent analysis through a web portal and a unified conversational entry point.

Core BI capabilities include data warehouse and dataset modeling, semantic models, metric management, data products, data lineage, authorization, and auditing.

Intelligent capabilities include data questions, business knowledge consultation, AI-generated tables and charts, attribution analysis and reports, and digital application robots.

The project is implemented in Python and managed with `uv`. The web portal uses Next.js. Semantic modeling covers data models, semantic models, metrics, dimensions, relationships, join paths, time grains, and query rewriting, and connects them with query execution, authorization governance, auditing, and business knowledge.

## 2. Core design principles

### 2.1 All data access uses a unified semantic pipeline

Chat, metric catalogs, charts, dashboards, analysis reports, and digital robots all access data through one query pipeline:

```text
QuerySpec
  -> semantic model and metric resolution
  -> authorization and row/column policy evaluation
  -> SQLGlot AST compilation
  -> read-only execution and resource limits
  -> ResultSet
  -> table, chart, attribution, or report
```

Natural language turns a question into a structured `QuerySpec`. SQL is produced by the semantic query engine, and the default tool set does not expose arbitrary SQL execution.

### 2.2 Deterministic code enforces business rules

The LLM handles intent understanding, tool selection, clarification, knowledge summarization, and natural-language expression. Deterministic code handles SQL compilation, dialect conversion, metric formulas and dimension expansion, authorization and row/column security, query resource limits, chart specifications, numeric calculations, data versions, and audit records.

### 2.3 Authoritative state has clear ownership

- The semantic module owns metrics and semantic query definitions.
- The query module owns execution results and query evidence.
- The agent module owns conversation context and reasoning state and does not own authoritative business state.
- The portal, enterprise messaging systems, and external APIs are clients of the same domain capabilities.

### 2.4 Phase 1 uses a modular monolith

The backend initially uses one FastAPI application process and one task process, with domain code isolated by package. Modules communicate only through public interfaces and DTOs. If services are separated later, external protocols will remain stable.

## 3. Phased scope

### 3.1 Phase 1 interaction model

```text
User -> authenticated web analytics portal
          +- top navigation and dedicated routes
             |- Dashboards /dashboards (default): dashboards, products, robots, and reports
             |- Custom Dashboards /custom-dashboards: personal and permission-controlled shared dashboards
             |- My Data /data: saved views and reruns
             |- Analysis Workspace /analysis: data questions, knowledge, charts, attribution, and briefs
             |- Metric Center /metrics: definitions, formulas, dependencies, and versions
             +- Catalog /catalog: sources, schemas, semantic models, and lineage
```

Phase 1 centers on the web analytics portal. The five primary navigation entries and Custom Dashboards use dedicated routes and pages. The portal uses top navigation, a light workspace, blue primary actions, and card-based information hierarchy. A fixed chat area in the Analysis Workspace calls the unified Chat API, and the backend continues to use the agent and semantic query capabilities. Digital application robots, WeCom, Feishu, in-depth reports, and full data-product operations are scheduled for later phases, while the Chat API contract is defined in Phase 1.

### 3.2 P1 scope

- Login, tenants, users, basic roles, and resource-level authorization
- Data-source registration and catalog synchronization
- A minimal but complete semantic model and metric lifecycle
- Metric drafts, publishing, immutable versions, and version references
- Structured semantic queries, SQL compilation, read-only execution, and query auditing
- The web portal framework, five primary navigation pages, and the fixed intelligence workspace
- Conversation history and structured streaming messages
- Tables, bar charts, line charts, pie charts, and metric cards
- Knowledge retrieval for metric definitions, terminology, and the data dictionary
- Simple period comparisons, dimensional contributions, and drill-down
- Saved views, pinning to the workspace, and exports
- Row filters, column visibility, and basic masking

The Phase 1 acceptance path is:

```text
Ask for last week's net revenue
  -> break it down by channel in a chart
  -> restrict to East China
  -> inspect the metric definition source
  -> save the chart to the workspace
```

This path must pass through the semantic layer, query engine, authorization, agent, knowledge base, visualization, and audit layers.

### 3.3 P2 scope

- Transformation models, SQL materialization, scheduling, and refresh state
- Lineage across tables, fields, models, metrics, charts, and reports
- Dashboard editing, sharing, and versioning
- The data-product lifecycle, resource composition, owners, and access policies
- Ratio decomposition, anomaly detection, multi-step attribution, and analysis reports
- Scheduled portal robots, run history, and result delivery
- Document management and hybrid retrieval
- Complete authorization approval and masking policies

### 3.4 P3 scope

- Robot delivery channels such as WeCom, Feishu, and email
- Dataset APIs for external systems
- OLAP adapters for ClickHouse, Doris, StarRocks, and similar engines
- Query acceleration and materialization routing
- Metric-change impact analysis, subscriptions, and batch evaluation
- Multi-organization, multi-domain, and cross-domain query governance

## 4. Engineering baseline

`bi-agent` is built outward from public contracts and domain boundaries:

1. Application code lives under `apps/`, domain capabilities live under `packages/bi_*`, and shared dependencies remain within the workspace.
2. All data access uses structured `QuerySpec` objects, a semantic SQL compiler, and a unified query interface as its protocol foundation.
3. Deterministic modules implement authorization, security filtering, numeric calculations, version records, and auditing.
4. Conversations and file artifacts store stable references and controlled definitions rather than copied database connection information or arbitrary executable content generated by a model.
5. Local execution uses SQLite as the control plane and DuckDB for analytical storage. Domain modules isolate infrastructure through adapters and Ports.

## 5. Overall architecture

```mermaid
flowchart TB
    UI["Web Analytics Portal"] --> API["FastAPI Application"]

    API --> AGENT["Agent Runtime"]
    API --> DOMAIN["BI Domain Services"]
    API --> PRODUCT["Data Products and Robots"]

    AGENT --> SEM["Semantic Models and Metrics"]
    AGENT --> KNOW["Business Knowledge"]
    AGENT --> ANALYSIS["Analysis and Reports"]
    AGENT --> VISUAL["Charts and Dashboards"]
    AGENT --> PRODUCT

    DOMAIN --> CATALOG["Catalog and Warehouse Models"]
    DOMAIN --> SEM
    DOMAIN --> VISUAL
    DOMAIN --> GOV["Authorization, Audit, and Lineage"]
    DOMAIN --> PRODUCT

    SEM --> QUERY["Query Engine"]
    QUERY --> GOV
    QUERY --> EXEC["Database and Warehouse Adapters"]
    ANALYSIS --> QUERY
    KNOW --> INDEX["Retrieval Index"]

    EXEC --> SOURCE[("Operational DB / Warehouse / DuckDB")]
    API --> META[("SQLite Control Plane")]
    PRODUCT --> WORKER["Background Worker"]
```

Local and single-node validation uses three processes: `api`, `web`, and `worker`. SQLite stores tenants, users, catalogs, semantic models, metrics, conversations, authorization data, tasks, and audit records. DuckDB stores demo analytical data and materialized results. Knowledge indexes and runtime files remain in local directories. The control plane and analytical storage are isolated, and data access is wrapped by SQLAlchemy and DuckDB adapters, so future PostgreSQL, pgvector, and object-storage extensions do not change domain interfaces.

## 6. BI domain objects

| Domain | Core objects | Key constraints |
|---|---|---|
| Catalog | DataSource, CatalogSnapshot, Table, Column | Preserve actual schemas, data types, keys, update times, and collection sources |
| Warehouse model | TransformationModel, Materialization, Dataset | Define SQL, input datasets, output datasets, and scheduling policy |
| Semantic model | SemanticModel, Entity, Dimension, Relation, JoinPath | Each version stores grain, keys, time basis, time zone, and definitions |
| Metric center | Metric, MetricVersion, Owner, Review | Published versions are immutable, and queries record the versions used |
| Query | QuerySpec, CompiledQuery, QueryRun, ResultSet | Preserve metric versions, policy decisions, SQL summaries, row counts, and timing |
| Visualization | Chart, Dashboard, SavedView | Charts store semantic queries and visual encodings, and permissions are revalidated on read |
| Business knowledge | Document, Chunk, Citation | Documents retain source, version, domain, and access scope |
| Analysis reports | AnalysisRun, Finding, Evidence, Report | Store computed results separately from AI-written narrative |
| Lineage | LineageNode, LineageEdge, Evidence | Distinguish declared, SQL-parsed, runtime-observed, and inferred relationships |
| Data products | DataProduct, ProductVersion, AccessPolicy | Aggregate models, metrics, dashboards, reports, APIs, and robots |
| Digital robots | RobotSpec, Trigger, Run, Delivery | Bind tools, resources, identities, channels, and approval rules |

## 7. Metric center

A metric definition includes at least a stable identifier, name, synonyms, business description, owner, domain, atomic or derived type, base metric references, calculation expression, aggregation, statistical grain, filters, null handling, precision, time field, time basis, calendar rules, display time zone, unit, currency, conversion rules, data-quality notes, physical field, upstream model, metric dependencies, and version differences.

The lifecycle is `draft -> reviewed -> published -> deprecated`. Draft edits do not change published versions. Query plans record exact metric IDs and versions. A request for a missing version returns an error instead of falling back to the latest version. Old and new versions of the same metric may be compared side by side. Metric changes must identify affected semantic models, charts, reports, products, and robots.

Relative times in user questions are resolved to absolute half-open intervals and stored with their business time zone.

## 8. Query protocol

### 8.1 QuerySpec

```python
class QuerySpec(BaseModel):
    model_ids: list[ModelRef]
    metrics: list[VersionedRef]
    dimensions: list[DimensionSelection]
    filters: list[FilterExpr]
    time_range: TimeRange | None
    order_by: list[OrderTerm]
    limit: int = 1000
    parameters: dict[str, JsonValue] = {}
```

### 8.2 CompiledQuery

```text
CompiledQuery
  dialect
  sql_ast
  sql
  parameters
  applied_metric_versions
  applied_policies
  warnings
```

### 8.3 ResultSet

```text
ResultSet
  query_run_id
  columns
  rows
  total_rows
  truncated
  metric_versions
  time_range
  source_snapshot
  execution_time_ms
  warnings
```

Large result sets are stored in object storage or referenced through pagination. Conversation messages store `query_run_id` to avoid duplicating full detail datasets.

## 9. Intelligent capabilities

### 9.1 Querying data

The agent understands the question and context, selects authorized datasets, retrieves and binds metrics and dimensions, generates or revises a `QuerySpec`, invokes the semantic query service, and produces text and charts from the results. Multi-turn questions retain the current `QuerySpec` and artifact so requests such as breaking a result down by channel, restricting the period, or changing the comparison directly revise structured conditions.

### 9.2 Business data knowledge

The knowledge base contains metric descriptions, the data dictionary, terminology, business rules, analysis templates, and historical reports. Retrieval combines keyword and vector recall and filters by user permissions, business domain, and version. Answers include source citations. When a question matches both a knowledge document and a published metric definition, the metric definition is authoritative and conflicts must be reported explicitly.

### 9.3 AI charts

The agent expresses chart intent such as comparison, trend, share, distribution, correlation, or detail. The visualization module creates a controlled `ChartSpec` based on data shape. A `ChartSpec` describes data references, mark type, axes, colors, grouping, sorting, formatting, and interaction. The frontend renders charts from `ChartSpec` and does not persist a complete model-generated ECharts option.

### 9.4 Attribution analysis and reports

Shallow analysis first determines the target metric, current and baseline periods, and statistical grain. It then calculates dimensional contributions, contribution share, change rates, and ordering; decomposes additive metrics; expands ratio metrics using numerators, denominators, and grain changes; identifies anomalous dimension members for further drill-down; retrieves possible explanations from the knowledge base and labels them as hypotheses; and finally generates a report containing findings, evidence, calculations, and limitations.

Each `Finding` references a query result or knowledge source and is classified as an observation, calculation, hypothesis, or conclusion. The LLM organizes narrative, while the analysis module calculates values and contributions.

### 9.5 Digital application robots

Digital robots reuse agent, tool, conversation, and authorization interfaces. A robot definition includes role instructions, allowed resources and tools, an input form, trigger configuration, execution identity, output templates, and delivery channels. Phase 1 defines the public APIs and contracts required to run a robot. Phase 2 adds scheduled portal execution, run history, and result delivery. Phase 3 adds WeCom, Feishu, and email delivery.

## 10. Module boundaries

The goal is to let different LLMs or developers implement modules in parallel. Each module imports only public interfaces and does not directly access another module's internal models or tables.

```text
apps/
  api/                 FastAPI composition root
  worker/              Background jobs, materialization, robots, and reports
  web/                 Next.js portal

packages/
  bi_contracts/        Shared DTOs, IDs, errors, QuerySpec, message blocks, and Ports
  bi_platform/         Tenants, users, authentication, auditing, jobs, and file infrastructure
  bi_catalog/          Sources, catalog sync, warehouse transformations, and materialization
  bi_semantic/         Semantic models, metrics, QuerySpec binding, and SQL compilation
  bi_governance/       Resource authorization and row/column policies
  bi_lineage/          Asset lineage, impact analysis, and neighborhood traversal
  bi_query/            Query guards, database adapters, caching, and result storage
  bi_visual/           ChartSpec, dashboards, saved views, and exports
  bi_knowledge/        Document ingestion, indexing, hybrid retrieval, and citations
  bi_analysis/         Comparisons, contribution analysis, anomalies, drill-down, and reports
  bi_agent/            Conversation state, planning, tool registry, and model gateway
  bi_products/         Data products, robot definitions, triggers, and delivery
```

| Module | Responsibility | Dependency direction |
|---|---|---|
| `bi_contracts` | Stable input/output protocols, domain IDs, error codes, and stream events | No business implementation |
| `bi_platform` | Authentication, tenant context, base RBAC, auditing, files, and job abstractions | Infrastructure adapters |
| `bi_catalog` | Source connections, metadata sync, transformations, datasets, and materialization | Public `bi_platform` and `bi_contracts` interfaces |
| `bi_semantic` | Model versions, metric versions, dimensions, time rules, join paths, and query compilation | Public `bi_catalog` Port |
| `bi_query` | Dialect adaptation, resource guards, read-only execution, result storage, and query tracing | `bi_contracts` |
| `bi_governance` | ACLs, row policies, column policies, and authorization decisions | Public resource Ports |
| `bi_lineage` | Lineage nodes, relationships, runtime evidence, and impact traversal | Public resource Ports |
| `bi_visual` | Chart selection, ChartSpec, dashboards, saved views, and exports | Query result references |
| `bi_knowledge` | Document management, chunking, indexing, retrieval, citations, and conflict detection | `bi_platform` |
| `bi_analysis` | Comparisons, contributions, drill-down, Findings, and report structures | Public query and knowledge Ports |
| `bi_agent` | Conversations, context, planning, tool calls, model calls, and streaming output | Capability Facades |
| `bi_products` | Product publishing, robots, scheduling, run history, and delivery channels | Agent and content modules |

## 11. Chat and streaming protocol

Chat responses consist of structured blocks such as `text`, `table`, `chart`, `metric_card`, `sources`, `analysis`, `clarify`, `action`, `artifact_ref`, and `error`. Streaming responses use SSE with these events:

```text
turn.started
block.started
block.delta
block.completed
action.requested
turn.completed
turn.failed
```

Each block contains a stable `block_id` and `schema_version`.

## 12. Technology and runtime design

| Layer | Current local runtime |
|---|---|
| Python workspace | `uv workspace`, Python 3.10+ |
| API | FastAPI, Pydantic v2, SSE |
| Metadata persistence | SQLite, SQLAlchemy 2, with a PostgreSQL extension point |
| Semantic SQL | SQLGlot AST, dialect conversion, and structural validation |
| Analytical storage | DuckDB files and materialized tables |
| Retrieval | Local hash embeddings and keyword hybrid retrieval, with a pgvector adapter extension point |
| Background jobs | Standalone worker, SQLite run records, and polling scheduler |
| Files and exports | Local `var/` and `uploads/` directories, with an object-storage adapter extension point |
| Web | Next.js, TypeScript, controlled ChartSpec rendering |
| Model access | Model Gateway with OpenAI-compatible and local model support |
| Local orchestration | `bi-agent-local` starts the API, worker, and web portal, checks health, and manages child processes |
| Observability | `query_run_id`, robot run IDs, query SQL, policies, timing, and knowledge citations |

## 13. Security and governance

- Tenant identity is a core domain field.
- User authorization includes resource permissions, row policies, and column policies.
- The query compiler and execution layer enforce authorization.
- The agent sees only datasets, metrics, and fields accessible to the caller.
- Operational databases use read-only accounts.
- SQL parsing rejects multiple statements and non-read-only operations.
- Queries enforce timeouts, maximum rows, scan limits, and concurrency limits.
- Complete audit records include the user, question, QuerySpec, metric versions, SQL summary, policy decisions, row count, and timing.
- Secrets and database credentials never enter prompts.

## 14. Implementation sequence

1. Fix `QuerySpec`, `CompiledQuery`, `ResultSet`, message blocks, stream events, and module Ports.
2. Build an end-to-end vertical path on a fixed commerce dataset: source connection, catalog sync, semantic model, metric publishing, QuerySpec, SQL compilation and execution, tables, streaming chat, charts, and saving to the workspace.
3. After the vertical path is stable, extend it with knowledge retrieval, shallow analysis, dashboards, data products, robots, warehouse models, and lineage.

Each module task includes at least its module directory and public interfaces, domain models and business flows, persistence and external adapters, tests against public interfaces, a small fixed-dataset acceptance case, and dependencies injected through Ports.

## 15. Current implementation progress

### Completed

- Step 1: the shared contracts are fixed.
- Step 2: the end-to-end path is complete, including source registration and catalog sync, semantic model and metric publishing, QuerySpec compilation, DuckDB execution, result tables, charts, structured chat and SSE, workspace saving, query auditing, and a minimal Next.js portal.
- Step 3: the planned scope is complete, including knowledge retrieval, shallow analysis, attribution reports, dashboards, data products, digital robots, warehouse materialization, lineage, and the background worker.
- The demo dataset is a deterministic synthetic fresh-retail order-item dataset in DuckDB `commerce`: 3,036 orders and 8,210 detail rows, plus `fact_order`, `dim_customer`, `dim_sku`, and `dim_warehouse` helper tables. It covers 7 regions, 13 cities, 28 fulfillment locations, 4 channels, 8 primary categories, 24 secondary categories, 72 SKUs, and 705 customers, as well as membership, household structure, acquisition, campaigns, coupons, payment, delivery window, weather, holidays, and fulfillment status. The semantic model contains 37 published metrics for GMV, revenue, cost, gross profit, discounts, fulfillment, repurchase, and complaints.
- Semantic models and queries: immutable semantic-model and metric versions, pinned derived-metric dependencies, SQLGlot compilation, AST guards, read-only DuckDB execution, result truncation, and complete `QueryRun` auditing.
- Catalog and warehouse: DuckDB source registration, versioned catalog snapshots, SQL transformation models, materialization runs, and run records.
- Security and governance: PBKDF2-SHA256 password hashing, short-lived HMAC-SHA256 Bearer tokens, tenant and user Principals, resource ACLs, `allow / deny / mask` decisions, row filters, column masks, and query policy records. The portal provides a login page. Development mode accepts trust headers, while `BI_REQUIRE_AUTH=true` requires authentication for business APIs.
- Agent and analysis: structured message blocks, SSE, multi-turn QuerySpec revisions, an OpenAI-compatible structured planner with deterministic fallback, hybrid knowledge retrieval with citations, period comparisons, dimensional contributions, Finding evidence, and persisted reports.
- Visualization and products: controlled ChartSpec objects, saved views, dashboard drafts and published versions, data-product versions, robot definitions, runs and run records, and portal execution controls.
- Lineage and background jobs: asset creation records lineage, with support for declared edges, runtime edges, and BFS neighborhood queries. The worker reuses the API composition root to execute due robots.
- Local runtime infrastructure: SQLite stores control-plane state, and DuckDB stores analytical and materialized data. `make dev` starts the API, worker, and portal, waits for health checks, and cleans up processes. Data under `var/` persists across restarts.
- The deterministic demo planner supports metrics such as revenue, GMV, gross profit, average order value, discounts, fulfillment, repurchase, and complaints, as well as dimensions such as channel, city, warehouse, category, SKU, customer, campaign, and weather.
- Automated verification covers shared contracts, SQL compilation and guards, governance, knowledge, analysis, visualization, products and robots, catalog materialization, lineage, authentication, LLM planner fallback, the worker composition root, chat and SSE APIs, and Next.js type and production builds.

### Future scope

- External delivery through WeCom, Feishu, and email, plus external dataset APIs.
- Optional deployment extensions for PostgreSQL and pgvector, object storage, and multiple worker replicas.
- OLAP adapters for ClickHouse, Doris, and StarRocks, query caching, and materialization routing.
- A complete dashboard designer, metric-approval operations, complex ratio attribution, and batch metric-change impact evaluation.

## 16. Permissions, metric design, platform settings, and custom dashboards

### 16.1 Data authorization

Platform roles handle administrative functions, while data access is determined by grants from a user or user group to metrics, dimensions, and semantic models. Capabilities are `discover`, `use`, and `manage`. Personal grants cover temporary exceptions, and long-lived access should be granted through user groups. Grants may include expiration times, explicit deny overrides allow, and legacy role policies remain as a compatibility source.

Before compilation, the query service converts a QuerySpec into resource requirements and validates them in a batch. Dashboard listings similarly deduplicate the resources required by every component and evaluate authorization once. The frontend consumes only component state returned by the server, while the query service revalidates authorization during execution.

### 16.2 Metric and dimension design

Metric definitions include display aliases, English names, synonyms, definition notes, approvers, business lines, tags, tiers, precision, null handling, additivity, and compatible dimensions. Published versions remain immutable, and derived metrics pin their base metric versions.

Dimensions support a stable `dimension_id` and fall back to the dimension name for compatibility with existing models. Before execution, the semantic compiler rejects dimension combinations that a metric marks as incompatible. The semantic catalog also verifies that dimensions referenced by compatibility configuration exist.

### 16.3 Platform settings

Platform administrators configure the OpenAI-compatible endpoint, model name, timeout, and API key through the admin center. API keys are written to the control plane using authenticated encryption. Read APIs return only whether a key is configured and its final characters. The encryption master key can be configured independently through `BI_PLATFORM_SECRET`. After configuration changes, the question planner reads the new connection on the next request; validation failures still fall back to the deterministic planner.

### 16.4 Custom dashboards

Custom dashboards use the dedicated `/custom-dashboards` route. Every user can create and publish personal dashboards. Published versions store the owner, folder, visibility scope, and audience. Visibility includes private, named users or groups, and the tenant gallery.

Dashboard audience and data authorization are evaluated independently. Explicitly selected users can see a dashboard and its locked components, but a component returns its query definition and executes only when the user has `use` authorization for every required metric and explicit dimension. The tenant gallery shows a dashboard only to users who can execute at least one component. Sharing a dashboard never transfers metric permissions, and the execution identity is always the current viewer.
