# bi-agent

`bi-agent` is an AI-native business intelligence platform implemented with Python and Next.js. It combines traditional BI assets, controlled natural-language querying, semantic metrics, analytical execution, governance, evidence, dashboards, and digital agents.

## Architecture

The platform separates Agent reasoning from deterministic BI control. Every data-bearing request follows one controlled path.

```text
User / Portal / API / Worker
  -> Agent Orchestration
       intent routing, planning, tool execution, SSE
  -> NL2SQL
       hybrid retrieval -> LLM candidate judgment -> semantic binding -> QuerySpec
  -> Validation & Governance
       semantic validation, version resolution, permissions, row and column policies
  -> SQL Compiler & Guard
       metric expansion -> SQLGlot AST -> syntax, read-only, and resource checks
  -> Analytical Runtime
       DuckDB | PostgreSQL | ClickHouse
  -> Result & Evidence
       ResultSet -> QueryRun audit -> citations -> charts, dashboards, reports, robots
```

| Stage | Primary modules | Authority |
|---|---|---|
| Agent Orchestration | `bi-agent` | Intent routing, planning, tool calls, scheduling, SSE events |
| NL2SQL | `bi-retrieval`, `bi-agent`, `bi-semantic` | Candidate retrieval, LLM judgment, semantic binding, `QuerySpec` |
| Validation & Governance | `bi-semantic`, `bi-governance` | Semantic validation, versions, access grants, row and column policies |
| SQL Compiler & Guard | `bi-semantic`, `bi-query` | Metric expansion, SQLGlot AST, read-only and resource checks |
| Analytical Runtime | `bi-query` | Driver isolation, execution deadlines, result normalization, database errors |
| Result & Evidence | `bi-query`, `bi-analysis`, `bi-visual`, `bi-products` | Audit records, evidence, charts, dashboards, reports, digital agents |

The LLM handles intent, planning, and candidate selection. Semantic binding, metric versions, validation, permissions, numeric calculations, SQL generation, execution limits, and evidence remain owned by deterministic modules.

## Core capabilities

- **Semantic BI foundation:** Catalog snapshots, semantic models, dimensions, immutable metric versions, draft and publish flows, atomic and composite metrics, warehouse transformations, materialization history, and lineage.
- **Agent orchestration:** Stateful conversations, intent routing, SSE streaming, dependency-aware task DAGs, budgets, timeouts, knowledge consultation, analysis, and report delivery. `AnalysisScheduler` coordinates every Data Agent turn through semantic mapping and capability execution.
- **Controlled NL2SQL:** Tenant-scoped alias, BM25, vector, and dimension-value retrieval feed weighted RRF. The LLM judges only bounded candidates. Deterministic binding resolves published resources, versions, dimensions, time ranges, and produces a validated `QuerySpec` or `ComparisonRequest`.
- **Validation and governance:** Semantic correction and validation, query policies, tenant-aware access grants, row policies, column masks, SQL syntax checks, read-only enforcement, and bounded result limits.
- **Analytical runtime:** DuckDB is the default backend. PostgreSQL and ClickHouse use read-only execution adapters with dialect-specific SQL, connection and statement deadlines, normalized results, and credential-safe errors.
- **Evidence and artifacts:** Every query records its `QuerySpec`, compiled SQL, metric versions, applied policies, timing, and result metadata. Analysis outputs retain evidence references and feed controlled charts, saved views, dashboards, reports, and digital agents.
- **Operations and delivery:** Local authentication, tenant isolation, data products, scheduled robots, a background worker, and a five-route Next.js portal.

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

## Analytical database configuration

DuckDB is the default analytical backend. Select PostgreSQL or ClickHouse before starting the API and worker. The selected backend is used by semantic query compilation and read-only execution while the control plane remains in SQLite.

PostgreSQL:

```bash
BI_ANALYTICS_BACKEND=postgres
BI_POSTGRES_DSN=postgresql://bi_agent:password@postgres.example:5432/warehouse
BI_BOOTSTRAP_DEMO=false
```

ClickHouse:

```bash
BI_ANALYTICS_BACKEND=clickhouse
BI_CLICKHOUSE_DSN=clickhouse://bi_agent:password@clickhouse.example:8123/warehouse
BI_BOOTSTRAP_DEMO=false
```

Set `BI_ANALYTICS_QUERY_TIMEOUT_SECONDS` and `BI_ANALYTICS_CONNECT_TIMEOUT_SECONDS` to bound execution and connection attempts. PostgreSQL queries run in a `READ ONLY` transaction. ClickHouse queries are sent with `readonly=1`. The SQL guard applies before either adapter executes. Demo data bootstrap remains scoped to the default DuckDB backend so selecting an external database does not create or query a local demo source.

Published semantic models refer to tables in the selected analytical database. Their model expressions must be valid for the selected PostgreSQL or ClickHouse dialect.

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

The Data Agent requires an enabled OpenAI-compatible LLM configuration. Administrators can configure the LLM endpoint, model, timeout, and API key in the portal. The same settings page configures the OpenAI-compatible Embedding endpoint, model, revision, vector dimension, timeout, batch size, maximum concurrency, and enabled state. Embedding calls reuse the active platform LLM API key. Platform settings take precedence over environment variables; the LLM API key is encrypted in the control plane and read APIs expose only configuration status and a short suffix.

Environment-based configuration uses:

- `BI_LLM_BASE_URL`, `BI_LLM_API_KEY`, `BI_LLM_MODEL`, and `BI_LLM_TIMEOUT_SECONDS`
- `BI_EMBEDDING_BASE_URL`, `BI_EMBEDDING_MODEL`, `BI_EMBEDDING_REVISION`, and `BI_EMBEDDING_DIMENSION`
- `BI_EMBEDDING_TIMEOUT_SECONDS`, `BI_EMBEDDING_BATCH_SIZE`, and `BI_EMBEDDING_MAX_CONCURRENCY`

The default embedding endpoint is `https://openrouter.ai/api/v1`, the model is `baai/bge-m3`, and the expected dimension is `1024`. Saved platform settings are read on each request. A changed model, revision, or dimension is part of the retrieval cache signature, so the next question builds a new vector index generation. When the embedding service is disabled or unavailable, exact alias and BM25 retrieval continue. If all non-exact channels fail and exact matching finds no result, the API returns a stable retrieval-unavailable error instead of treating the shortlist as empty.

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

Live NL2SQL acceptance tests call the configured LLM through the running API.
They are skipped by normal `pytest` runs and execute only with an explicit
trigger:

```bash
BI_RUN_LIVE_LLM_TESTS=1 uv run pytest -q -m live_llm apps/api/tests/test_nl2sql_llm_live.py
```

The live client defaults to `http://127.0.0.1:3102` and the demo portal account.
Use `BI_LIVE_API_URL`, `BI_LIVE_ADMIN_USER_ID`, `BI_LIVE_RESTRICTED_USER_ID`,
`BI_LIVE_TENANT_ID`, or `BI_LIVE_PASSWORD` to target another local environment.

## Repository layout

- `packages/bi-contracts`: Public DTOs, query and agent contracts, stream events, evidence, and domain interfaces.
- `packages/bi-platform`: Local users, authentication, encrypted model settings, and identity context.
- `packages/bi-catalog`: Data sources, catalog snapshots, transformation models, and warehouse materialization.
- `packages/bi-semantic`: Semantic models, metric versions, semantic binding, projection, and SQLGlot compilation.
- `packages/bi-query`: Policy-aware query execution, SQL guards, DuckDB, PostgreSQL, and ClickHouse adapters, results, and audit records.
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
