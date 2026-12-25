.PHONY: dev local api web worker fmt fmt-check test check

dev: local

local:
	uv run bi-agent-local

api:
	uv run bi-agent-api

web:
	npm --prefix apps/web run dev

worker:
	uv run bi-agent-worker --poll-seconds 60

fmt:
	uv run ruff format .
	uv run ruff check --fix .

fmt-check:
	uv run ruff format --check .
	uv run ruff check .

test:
	uv run pytest

check: fmt-check test
	uv run mypy .
