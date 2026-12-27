# bi-agent

`bi-agent` is an open-source, AI-native business intelligence platform built with Python, Next.js, SQLite, and DuckDB. It provides catalogs, warehouse materialization, semantic models, metric management, data products, lineage, authentication, and governance, together with a web analytics portal and a unified chat interface for data questions, business knowledge, AI-generated tables and charts, attribution analysis, reports, and digital agents.

The current release includes shared contracts, an end-to-end query workflow, knowledge retrieval, analysis reports, dashboards, data products, digital agents, warehouse modeling, lineage, and a background worker.

## Implemented capabilities

- **Data catalog:** DuckDB source registration, `information_schema` synchronization, and versioned catalog snapshots.
- **Warehouse models:** SQL transformation models, DuckDB table materialization, and materialization run records.
- **Semantic models and metrics:** Versioned semantic models, metric drafts, revision conflict detection, immutable published versions, pinned dependencies for derived metrics, and SQLGlot compilation.
- **Unified query pipeline:** `QuerySpec -> semantic resolution -> policy evaluation -> SQL guard -> read-only execution -> ResultSet`. Every execution records metric versions, SQL, policies, and timing.
- **Governance:** Resource ACLs, row-level filters, column-level masks, and development and strict authentication modes.
- **Intelligent analysis:** Structured chat and SSE, multi-turn `QuerySpec` revisions, and an OpenAI-compatible LLM planner. The analysis workspace requires a configured and enabled LLM.
- **Knowledge retrieval:** Document chunking, hybrid retrieval, metric-definition answers, and traceable citations.
- **Analysis reports:** Period comparisons, dimensional contribution analysis, finding classification, evidence run IDs, and persisted reports.
- **Visualization:** Controlled `ChartSpec` objects, bar, line, and metric-card charts, saved views, dashboard drafts, and immutable published versions.
- **Data products and digital agents:** Product resource aggregation and publishing, agent definitions, manual runs, scheduled run records, and worker execution.
- **Lineage:** Nodes and edges for sources, tables, models, metrics, transformations, views, dashboards, products, robots, and reports.

## Local development

The project requires Python 3.10+, and dependencies and workspaces are managed with `uv`. The local control plane uses SQLite, while analytical data and materialized results use DuckDB. No additional database service is required.

```bash
uv sync
cp .env.example .env
make dev
```

`make dev` runs `bi-agent-local`, which starts the API, worker, and web portal in one terminal, checks frontend dependencies, waits for service health, and cleans up all child processes when interrupted. On first run it creates `var/control.db` and `var/analytics.duckdb` and loads demo catalog, semantic model, metric, governance, knowledge, dashboard, data product, and robot data.

The demo analytical database contains deterministic synthetic O2O fresh-retail data from 2026-01-01 through 2026-12-27. Its eight domain and dimension tables include 23,639 sales detail rows for 8,714 orders, 3,000 customers, 120 SKUs, 63 fulfillment warehouses, 13,288 marketing rows, 8,714 delivery rows, and 29,484 supply-chain inventory snapshots. The data covers 7 regions, 21 cities, 4 sales channels, 10 primary categories, 40 secondary categories, 720 riders, membership tier, household structure, acquisition channel, campaign, coupon, payment method, delivery slot, weather, holiday, fulfillment status, rider employment type, vehicle, shift, supplier, and sourcing mode. Four semantic models publish 92 metrics across sales, marketing, logistics, and supply chain, including GMV, collected revenue, net revenue, gross profit, gross margin, average order value, campaign ROI, conversion, active warehouses and riders, fulfillment time, on-time rate, purchase price, sale price, inventory, waste, stockout, lead time, and turnover days.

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
Administrator: portal@bi-agent.local
Business users: ops-east@bi-agent.local, marketing@bi-agent.local,
                logistics@bi-agent.local, supply@bi-agent.local,
                regional-viewer@bi-agent.local
Shared password: bi-agent-demo
```

The demo also seeds five permission groups: 华东经营组、营销增长组、履约运营组、商品供应链组、区域经营观察组. They include memberships, metric, dimension, and semantic-model grants, direct user grants, an explicit deny example, and an expiring grant. The administrator grant form selects a business domain first and can authorize the whole domain, a specific metric, or a specific dimension. Whole-domain grants explicitly inherit to child resources, while child-level deny rules take precedence. Administrators can revoke any individual grant from the active-rules list, and the change applies on the next authorization check. Open **用户与数据权限** as the administrator to inspect and modify them.

After signing in, you can ask for net revenue by channel for last week, inspect the net revenue definition, investigate why net revenue changed, or generate a weekly net revenue brief. The portal also supports opening dashboards and reports, rerunning saved views, executing session-scoped robots, and inspecting structured results.

## Portal pages

The portal uses a top navigation bar, a light workspace, and dedicated routes:

1. **Dashboards** `/dashboards`: The signed-in user's personal dashboard. Its settings choose which viewable dashboards and enabled digital agents appear, and selections are saved by user. It does not list standalone data products or one-off analysis reports.
2. **Custom Dashboards** `/custom-dashboards`: Creating, editing, and publishing reusable dashboards. Each component retains a fixed `QuerySpec` and `ChartSpec`, and permissions are revalidated for every viewer.
3. **Data Agent** `/analysis`: Data questions, metric definitions, AI charts, attribution analysis, report generation, and publishing a completed analysis as a fixed-query dashboard.
4. **Metric Center** `/metrics`: Metric definitions, expressions, base metrics, owners, units, and published versions.
5. **Catalog** `/catalog`: Sources, table fields, semantic models, dimensions, and end-to-end lineage.

The root route `/` redirects to Dashboards. Complex capabilities use dedicated pages instead of anchor sections on a single long page. A published analysis is stored as a dashboard with pinned metric versions and executes its fixed query without calling the LLM or NL2SQL planner.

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

The analysis workspace requires an OpenAI-compatible endpoint to be configured and enabled. The model receives only semantic models and the published metric catalog and returns a `QuerySpec` or `ComparisonRequest` validated by Pydantic, the semantic catalog, and the compiler. Model output never contains executable SQL. Invalid JSON, failed calls, or unknown metric references return a stable planning error. Without an LLM, the workspace reports itself unavailable and does not run chat turns. The deterministic question planner is retained only for reproducible demo seeding and tests.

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

## Contributing and security

- [Contributing guide](CONTRIBUTING.md): Development setup, quality checks, documentation requirements, and submission guidance.
- [Security policy](SECURITY.md): Vulnerability reporting and security scope.

Issues and pull requests are welcome. Run `make check` and the frontend checks before submitting code. Changes to public behavior, contracts, or architecture boundaries must update the relevant design documentation and tests.

## License

This project is licensed under the [MIT License](LICENSE).
