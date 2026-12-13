#!/usr/bin/env bash
set -euo pipefail

echo "==> Talent Market Scout · Local Workstation Setup"

for cmd in docker uv pnpm openssl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: Required tool '$cmd' is not installed or not on PATH." >&2
    exit 1
  fi
done

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker daemon is not running." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  echo "==> Generating private .env with unique local secrets (mode 0600)..."
  DB_PASS="$(openssl rand -hex 20)"
  SECRET_KEY="$(openssl rand -hex 32)"
  BACKUP_KEY="$(openssl rand -hex 24)"
  sed \
    -e "s|CHANGE_ME_LOCAL_DB_PASSWORD|${DB_PASS}|g" \
    -e "s|CHANGE_ME_GENERATE_32_BYTE_HEX|${SECRET_KEY}|g" \
    -e "s|CHANGE_ME_GENERATE_BACKUP_PASSPHRASE|${BACKUP_KEY}|g" \
    .env.example > .env
  chmod 600 .env
  echo "    Created .env (Offline Demo enabled by default; no API keys required)."
else
  echo "==> Using existing .env (keeping your local configuration untouched)."
fi

echo "==> Building Talent Market Scout image (Next.js static export + Python 3.12 runtime)..."
docker compose build

echo "==> Starting PostgreSQL and applying Alembic migrations..."
docker compose up -d postgres
docker compose run --rm migrate

echo "==> Starting local API and LangGraph worker..."
docker compose up -d api worker

echo "==> Generating one-time local owner setup code..."
docker compose exec -T api uv run --no-sync scout owner init || true

echo ""
echo "Setup complete! Open http://127.0.0.1:${SCOUT_PORT:-8000} in your browser."
