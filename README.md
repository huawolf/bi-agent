# bi-agent

`bi-agent` is an open-source, AI-native business intelligence platform built with Python, Next.js, SQLite, and DuckDB. It provides catalogs, warehouse materialization, semantic models, metric management, data products, lineage, authentication, and governance, together with a web analytics portal and a unified chat interface for data questions, business knowledge, AI-generated tables and charts, attribution analysis, reports, and digital robots.

The current release includes shared contracts, an end-to-end query workflow, knowledge retrieval, analysis reports, dashboards, data products, robots, warehouse modeling, lineage, and a background worker.

## Implemented capabilities

- **Data catalog:** DuckDB source registration, `information_schema` synchronization, and versioned catalog snapshots.
- **Warehouse models:** SQL transformation models, DuckDB table materialization, and materialization run records.
- **Semantic models and metrics:** Versioned semantic models, metric drafts, revision conflict detection, immutable published versions, pinned dependencies for derived metrics, and SQLGlot compilation.
- **Unified query pipeline:** `QuerySpec -> semantic resolution -> policy evaluation -> SQL guard -> read-only execution -> ResultSet`. Every execution records metric versions, SQL, policies, and timing.
- **Governance:** Resource ACLs, row-level filters, column-level masks, and development and strict authentication modes.
- **Intelligent analysis:** Structured chat and SSE, multi-turn `QuerySpec` revisions, an OpenAI-compatible LLM planner, and deterministic fallback.
- **Knowledge retrieval:** Document chunking, hybrid retrieval, metric-definition answers, and traceable citations.
- **Analysis reports:** Period comparisons, dimensional contribution analysis, finding classification, evidence run IDs, and persisted reports.
- **Visualization:** Controlled `ChartSpec` objects, bar, line, and metric-card charts, saved views, dashboard drafts, and immutable published versions.
- **Data products and robots:** Product resource aggregation and publishing, robot definitions, manual runs, scheduled run records, and worker execution.
- **Lineage:** Nodes and edges for sources, tables, models, metrics, transformations, views, dashboards, products, robots, and reports.

## Local development

The project requires Python 3.10+, and dependencies and workspaces are managed with `uv`. The local control plane uses SQLite, while analytical data and materialized results use DuckDB. No additional database service is required.

```bash
uv sync
cp .env.example .env
make dev
```

`make dev` runs `bi-agent-local`, which starts the API, worker, and web portal in one terminal, checks frontend dependencies, waits for service health, and cleans up all child processes when interrupted. On first run it creates `var/control.db` and `var/analytics.duckdb` and loads demo catalog, semantic model, metric, governance, knowledge, dashboard, data product, and robot data.

The demo analytical database contains deterministic synthetic fresh-retail orders from 2026-01-01 through 2026-12-27: 3,036 orders and 8,210 order-item rows, plus `fact_order`, `dim_customer`, `dim_sku`, and `dim_warehouse` helper tables. It covers 7 regions, 13 cities, 28 fulfillment locations, 4 sales channels, 8 primary categories, 24 secondary categories, 72 SKUs, and 705 customers, together with membership tier, household structure, acquisition channel, campaign, coupon, payment method, delivery window, weather, holiday, and fulfillment status dimensions. The semantic model publishes 37 metrics, including GMV, collected revenue, net revenue, gross profit, gross margin, average order value, discount rate, fulfillment cost, on-time rate, delay rate, cancellation rate, refund rate, repurchase rate, and complaint rate.

Default services:

- Portal: `http://127.0.0.1:3101`
- API: `http://127.0.0.1:3102`
- OpenAPI documentation: `http://127.0.0.1:3102/docs`

You can also start each service separately:

```bash
make api
make worker
make web
```

Demo credentials:

```text
Username: portal@bi-agent.local
Password: bi-agent-demo
```

After signing in, you can ask for net revenue by channel for last week, inspect the net revenue definition, investigate why net revenue changed, or generate a weekly net revenue brief. The portal also supports opening dashboards and reports, rerunning saved views, executing session-scoped robots, and inspecting structured results.

## Portal pages

The portal uses a top navigation bar, a light workspace, and dedicated routes:

1. **Dashboards** `/dashboards`: The default page, aggregating published dashboards, data products, robots, and analysis reports.
2. **My Data** `/data`: Saved analytical views that revalidate permissions and execute semantic queries when opened.
3. **Analysis Workspace** `/analysis`: Data questions, metric definitions, AI charts, attribution analysis, report generation, and saving results.
4. **Metric Center** `/metrics`: Metric definitions, expressions, base metrics, owners, units, and published versions.
5. **Custom Dashboards** `/custom-dashboards`: Personal dashboard publishing with components filtered by the viewer's data permissions.
6. **Catalog** `/catalog`: Sources, table fields, semantic models, dimensions, and end-to-end lineage.

The root route `/` redirects to Dashboards. Complex capabilities use dedicated pages instead of anchor sections on a single long page.

Ports, authentication, storage paths, and worker polling can be configured through `.env`. `var/control.db` and `var/analytics.duckdb` are persistent files. Users, sessions, metric versions, views, reports, products, and robot run records remain available after restart.

## Authentication

The portal signs in through `POST /api/v1/auth/login` and restores a session through `GET /api/v1/auth/me`. Passwords use salted PBKDF2-SHA256 hashes. Bearer tokens use HMAC-SHA256 signatures and include expiration times.

For local testing, unauthenticated development mode accepts the `X-User-Id`, `X-Role`, and `X-Tenant-Id` trust headers. Production and shared environments should enable strict authentication:

```bash
export BI_REQUIRE_AUTH=true
export BI_AUTH_SECRET='replace-with-a-long-random-secret'
export BI_PLATFORM_SECRET='replace-with-a-separate-platform-encryption-secret'
export BI_DEMO_PASSWORD='replace-the-demo-password'
uv run bi-agent-api
```

In strict mode, every API endpoint except `/health`, login, and the OpenAPI pages requires a valid Bearer token.

## LLM planner

The deterministic planner is enabled by default. When an OpenAI-compatible endpoint is configured, the model receives only semantic models and the published metric catalog and returns a `QuerySpec` or `ComparisonRequest` validated by Pydantic, the semantic catalog, and the compiler. Model output never contains executable SQL. Invalid JSON, failed calls, or unknown metric references fall back to the deterministic planner.

```bash
export BI_LLM_BASE_URL='https://model.example.com/v1'
export BI_LLM_API_KEY='...'
export BI_LLM_MODEL='your-model'
export BI_LLM_TIMEOUT_SECONDS=30
uv run bi-agent-api
```

Platform administrators can also configure the endpoint, model, timeout, and API key under **Model and Platform Settings** in the portal. Platform configuration takes precedence over these environment variables. API keys are encrypted before they are written to the control plane, and read APIs return only whether a key is configured and its final characters.

## Background worker

The worker shares the API composition root and executes due robots according to `interval_minutes`:

```bash
uv run bi-agent-worker --once
uv run bi-agent-worker --poll-seconds 60
```

An administrator token can also trigger the same scheduling logic through `POST /api/v1/robots/run-due`.

## Development checks

```bash
uv run ruff format .
uv run ruff check .
uv run pytest -q
uv run mypy .

cd apps/web
npm run lint
npm run build
```

## Repository layout

- `packages/bi-contracts`: Shared DTOs, authentication sessions, `QuerySpec`, message blocks, governance, and analysis contracts.
- `packages/bi-platform`: Local users, password hashing, token login, and identity context.
- `packages/bi-catalog`: Data sources, catalog snapshots, transformation models, and warehouse materialization.
- `packages/bi-semantic`: Semantic models, metric versions, and the SQLGlot compiler.
- `packages/bi-query`: SQL guards, DuckDB execution, auditing, and result storage.
- `packages/bi-governance`: Resource ACLs, row policies, and masking.
- `packages/bi-lineage`: Asset lineage nodes, edges, and neighborhood queries.
- `packages/bi-knowledge`: Knowledge documents, hybrid retrieval, and citations.
- `packages/bi-analysis`: Period comparisons, contribution analysis, and reports.
- `packages/bi-visual`: `ChartSpec`, saved views, and dashboards.
- `packages/bi-agent`: Chat, SSE, planning, and robot execution adapters.
- `packages/bi-products`: Data product and robot lifecycle management.
- `apps/api`: FastAPI composition root.
- `apps/worker`: Background task entry point.
- `apps/web`: Next.js analytics portal.

## Documentation and contributing

- [Documentation](docs/README.md): Public documentation index.
- [Overall design](docs/design/overall-design.md): Product scope, architecture boundaries, query protocols, module responsibilities, and roadmap.
- [Contributing guide](CONTRIBUTING.md): Development setup, quality checks, documentation requirements, and submission guidance.
- [Security policy](SECURITY.md): Vulnerability reporting and security scope.

Issues and pull requests are welcome. Run `make check` and the frontend checks before submitting code. Changes to public behavior, contracts, or architecture boundaries must update the relevant design documentation and tests.

## License

This project is licensed under the [MIT License](LICENSE).
