# bi-agent

`bi-agent` is an AI-native business intelligence platform implemented with Python and Next.js. It combines catalog management, semantic modeling, versioned metrics, controlled SQL compilation, governance, analysis, dashboards, data products, digital agents, and a conversational data workspace.

All data access follows one deterministic path:

```text
QuerySpec
  -> semantic resolution
  -> authorization and row/column policy evaluation
  -> SQLGlot compilation and SQL guards
  -> read-only DuckDB execution
  -> ResultSet
```

An LLM selects semantic entities from controlled retrieval candidates and produces a structured plan. Compiled SQL, metric versions, permissions, resource limits, numeric calculations, and evidence remain owned by deterministic modules.

## Current capabilities

- **Data catalog and warehouse:** DuckDB source registration, `information_schema` synchronization, versioned catalog snapshots, SQL transformation models, materialization runs, and run history.
- **Semantic models and metrics:** Versioned semantic models and metrics, draft and publish flows, pinned metric dependencies, atomic, derived, ratio, and cumulative metrics, post-aggregation metric filters, and SQLGlot compilation.
- **Unified query execution:** `QuerySpec` compilation, policy evaluation, SQL guards, read-only execution, result truncation, SQL snapshots, metric-version citations, and `QueryRun` auditing.
- **Natural-language retrieval:** Tenant-scoped exact alias, jieba/BM25, vector, and dimension-value retrieval; weighted RRF; candidate de-duplication and type budgets; versioned SQLite FTS5 index generations; and single-channel failure degradation.
- **External embeddings:** The default runtime embedding is OpenRouter `baai/bge-m3` with 1024-dimensional cosine vectors. It reuses the active platform LLM API key and rejects index/query vectors with mismatched model specifications.
- **Controlled semantic planning:** The OpenAI-compatible planner retrieves a bounded candidate set, asks the model to judge only those candidates, validates the selection, resolves published IDs and versions, parses relative time ranges, and produces `QuerySpec` or `ComparisonRequest`. The deterministic planner is limited to tests and demo seeding.
- **Multi-step agent orchestration:** `AnalysisScheduler` executes dependency-aware read-only task DAGs with concurrency, budget, timeout, and cancellation boundaries. Every Data Agent turn passes through a two-node controlled plan for semantic mapping and capability execution.
- **Conversations:** Completed turns persist in SQLite. Users can list, reopen, and continue historical conversations. The Data Agent workspace stays mounted inside the portal shell, so drafts, results, and in-flight SSE streams survive navigation to other portal pages.
- **Knowledge and analysis:** Shared retrieval-backed knowledge answers with citations, period comparisons, dimensional contribution analysis, persisted evidence, findings, and evidence-validated reports.
- **Saved analyses and digital agents:** A completed Data Agent result can be saved as a `Robot` with its original question, controlled `QuerySpec` or `ComparisonRequest`, metric versions, and SQL snapshots. The “publish to data dashboard” option is enabled by default and controls `visible_on_dashboard`; saved analyses remain available in the Data Agent list and can be rerun through the semantic pipeline without another LLM planning call.
- **Visualization:** Controlled `ChartSpec` rendering for bar, line, pie, and metric-card results; saved views; dashboard drafts; immutable published versions; custom dashboards with folder and audience visibility; and user-specific dashboard selections.
- **Governance and identity:** Local login with PBKDF2-SHA256 password hashes and HMAC-SHA256 bearer tokens, tenant-aware principals, user groups, domain/metric/dimension grants, inherited grants, expirations, explicit deny, row policies, column masks, and query policy records.
- **Data products, robots, lineage, and worker:** Versioned data products, manual and scheduled robot execution, run history, asset lineage, and a polling background worker.

## Local development

Requirements are Python 3.10+, `uv`, and Node.js 20.9+.

```bash
uv sync
npm --prefix apps/web install
cp .env.example .env
make dev
```

`make dev` starts the API, worker, and web portal together, waits for health checks, and stops all child processes on interruption. Local state is stored under `var/` and persists across restarts.

Default services:

- Portal: `http://127.0.0.1:3101`
- API: `http://127.0.0.1:3102`
- OpenAPI: `http://127.0.0.1:3102/openapi.json`

The services can also be started separately:

```bash
make api
make worker
make web
```

With `BI_BOOTSTRAP_DEMO=true`, first startup loads the synthetic commerce dataset and reusable examples. Set `BI_BOOTSTRAP_DEMO=false` for an empty control plane. Local bootstrap account passwords are supplied through runtime settings.

## Portal

The portal uses a top navigation bar and five dedicated routes:

1. **Dashboards** `/dashboards`: the signed-in user’s personal dashboard, including selected visible dashboards and enabled saved analyses published to the dashboard.
2. **Custom Dashboards** `/custom-dashboards`: creation and publication of reusable dashboards composed from saved views. Published versions preserve audience and component definitions, and data permissions are checked for each viewer.
3. **Data Agent** `/analysis`: the primary conversational workspace, arranged as conversation history, Agent dialogue, and result canvas. It supports history restoration, multi-turn queries, knowledge answers, comparisons, attribution, reports, saved analyses, and direct reruns.
4. **Metric Center** `/metrics`: metric definitions, formulas, compatible dimensions, owners, versions, and publishing.
5. **Catalog** `/catalog`: data sources, table schemas, semantic models, dimensions, warehouse models, and lineage.

The root route redirects to `/dashboards`. Standalone reports and data products remain in their domain APIs and workflows.

## Model and embedding configuration

The Data Agent requires an enabled OpenAI-compatible LLM configuration. Administrators can configure the endpoint, model, timeout, and API key in the portal. Platform settings take precedence over environment variables; API keys are encrypted in the control plane and read APIs expose only configuration status and a short suffix.

Environment-based configuration uses:

- `BI_LLM_BASE_URL`, `BI_LLM_API_KEY`, `BI_LLM_MODEL`, and `BI_LLM_TIMEOUT_SECONDS`
- `BI_EMBEDDING_BASE_URL`, `BI_EMBEDDING_MODEL`, `BI_EMBEDDING_REVISION`, and `BI_EMBEDDING_DIMENSION`
- `BI_EMBEDDING_TIMEOUT_SECONDS`, `BI_EMBEDDING_BATCH_SIZE`, and `BI_EMBEDDING_MAX_CONCURRENCY`

The default embedding endpoint is `https://openrouter.ai/api/v1`, the model is `baai/bge-m3`, and the expected dimension is `1024`. When the embedding service is unavailable, exact alias and BM25 retrieval continue. If all non-exact channels fail and exact matching finds no result, the API returns a stable retrieval-unavailable error instead of treating the shortlist as empty.

## Authentication

The portal signs in through `POST /api/v1/auth/login` and restores identity through `GET /api/v1/auth/me`. Production and shared environments should enable `BI_REQUIRE_AUTH=true` and configure independent `BI_AUTH_SECRET` and `BI_PLATFORM_SECRET` values.

Development mode can accept `X-User-Id`, `X-Role`, and `X-Tenant-Id` identity headers. With strict authentication enabled, every business endpoint requires a valid bearer token.

## Background worker

The worker reuses the API composition root and executes due robots according to `interval_minutes`:

```bash
uv run bi-agent-worker --once
uv run bi-agent-worker --poll-seconds 60
```

Administrators can trigger the same scheduling pass through `POST /api/v1/robots/run-due`.

## Development checks

```bash
uv run ruff format .
uv run ruff check .
uv run pytest -q
uv run mypy .

npm --prefix apps/web run lint
npm --prefix apps/web run build
```

## Repository layout

- `packages/bi-contracts`: Public DTOs, query and agent contracts, stream events, evidence, and domain interfaces.
- `packages/bi-platform`: Local users, authentication, encrypted model settings, and identity context.
- `packages/bi-catalog`: Data sources, catalog snapshots, transformation models, and warehouse materialization.
- `packages/bi-semantic`: Semantic models, metric versions, semantic binding, projection, and SQLGlot compilation.
- `packages/bi-query`: Policy-aware query execution, SQL guards, DuckDB adapters, results, and audit records.
- `packages/bi-retrieval`: Chinese analysis, BM25 and vector indexes, retrievers, RRF fusion, embeddings, and retrieval evaluation.
- `packages/bi-governance`: Resource grants, row policies, and column masking.
- `packages/bi-lineage`: Asset nodes, edges, runtime lineage, and neighborhood traversal.
- `packages/bi-knowledge`: Knowledge documents, indexing, retrieval, and citations.
- `packages/bi-analysis`: Comparisons, contributions, evidence, findings, hypotheses, and reports.
- `packages/bi-visual`: Controlled charts, saved views, dashboards, and personal dashboard settings.
- `packages/bi-agent`: Chat orchestration, planning, candidate judgment, retrieval planning, SSE, and task scheduling.
- `packages/bi-products`: Data products, robots, schedules, and run history.
- `apps/api`: FastAPI composition root and HTTP/SSE API.
- `apps/worker`: Background task entry point.
- `apps/web`: Next.js portal.

## Design documentation

- [Overall design](docs/design/overall-design.md)
- [Natural-language retrieval and multi-agent design](docs/design/natural-language-retrieval-and-multi-agent-design.md)

## Contributing and security

- [Contributing guide](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [License](LICENSE)
