#!/usr/bin/env bash
set -euo pipefail

echo "==> Talent Market Scout · Local Doctor (no secrets printed, zero paid calls)"

if command -v docker >/dev/null 2>&1 && docker compose ps --status running 2>/dev/null | grep -q "api"; then
  echo "==> Docker Compose services:"
  docker compose ps
  echo ""
  echo "==> API /healthz:"
  curl -fsS http://127.0.0.1:${SCOUT_PORT:-8000}/healthz && echo ""
  echo "==> API /readyz:"
  curl -fsS http://127.0.0.1:${SCOUT_PORT:-8000}/readyz && echo ""
  echo "==> Published ports check (loopback only):"
  docker compose port api 8000 || true
else
  echo "==> Docker stack not currently running; running local CLI doctor:"
  uv run scout doctor
fi
