# Contributing

Thank you for your interest in `bi-agent`. Bug reports, documentation improvements, additional tests, and feature implementations all help the project improve.

## Before you start

Read the [README](README.md) for product capabilities, local setup, and configuration before contributing. Architecture and cross-module behavior are documented in:

- [Overall design](docs/design/overall-design.md)
- [Natural-language retrieval and multi-agent design](docs/design/natural-language-retrieval-and-multi-agent-design.md)

For substantial changes to product design, public contracts, or cross-module dependencies, open an issue describing the use case, proposed approach, and impact before implementing the change.

## Development environment

The project requires Python 3.10+, [uv](https://docs.astral.sh/uv/), and Node.js 20.9+. Set up a local environment with:

```bash
uv sync
npm --prefix apps/web install
cp .env.example .env
make dev
```

The local portal runs at `http://127.0.0.1:3101`, and the API runs at `http://127.0.0.1:3102`. Runtime data is written to `var/`, which is excluded from version control.

## Quality checks

Run the backend and frontend checks before submitting a change:

```bash
make check
npm --prefix apps/web run lint
npm --prefix apps/web run build
```

`make check` runs Ruff formatting and lint checks, pytest, and mypy. You can run targeted tests while developing a single module, but the complete checks must pass before merging.

## Code and documentation requirements

- Put new capabilities in the owning `packages/bi_*`, `apps/api`, `apps/worker`, or `apps/web` module. Do not access another module's internal implementation or data tables directly.
- Route all data access through `QuerySpec -> semantic resolution -> policy evaluation -> SQL compilation -> execution -> ResultSet`.
- Add contract tests for public contract changes and update the corresponding design documentation.
- Implement security filtering, authorization, numeric calculations, version records, and execution limits in deterministic code rather than prompts.
- Explain how user-visible behavior was verified, and do not include real credentials or business data in examples or logs.

## Pull requests

Keep each pull request focused and describe:

1. The problem and context for the change.
2. The implementation and any impact on public interfaces, data structures, or architecture boundaries.
3. The checks and tests that were run.
4. Screenshots or API examples when useful.

Avoid mixing unrelated formatting or refactoring into a pull request so reviewers can understand and verify the change.

## Reporting issues

Include clear reproduction steps, expected behavior, actual behavior, environment details, and a minimal example when opening an issue. Report security vulnerabilities privately according to the [security policy](SECURITY.md) rather than through a public issue.
