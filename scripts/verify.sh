#!/usr/bin/env bash
set -euo pipefail

echo "==> [1/6] Python lint (ruff)"
uv run ruff check backend/ tests/ evals/ scripts/

echo "==> [2/6] Python static typing (mypy)"
uv run mypy backend/scout/

echo "==> [3/6] Frontend typecheck & production static build (Next.js)"
(cd web && pnpm typecheck && NEXT_TELEMETRY_DISABLED=1 pnpm build)

echo "==> [4/6] Python unit test suite (pytest)"
uv run pytest tests/unit -v

echo "==> [5/6] Deterministic offline evaluation suite (100+ intent, 300+ postings, compensation)"
uv run python evals/runner.py --mode offline

if [[ "${RUN_INTEGRATION:-0}" == "1" ]]; then
  echo "==> [6/6] PostgreSQL integration, operational & Playwright browser suites"
  uv run pytest tests/integration tests/browser -v
else
  echo "==> [6/6] Skipping DB/browser tests (set RUN_INTEGRATION=1 with local Postgres running to execute)"
fi

echo "==> Verification passed!"
