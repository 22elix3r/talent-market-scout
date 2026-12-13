#!/usr/bin/env bash
set -euo pipefail

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

BACKUP_DIR="${SCOUT_BACKUP_DIR:-backups}"
PG_USER="${SCOUT_POSTGRES_USER:-scout}"
PASSPHRASE="${SCOUT_BACKUP_PASSPHRASE:-}"
LATEST_ENC="$(ls -1t "${BACKUP_DIR}"/scout-backup-*.sql.enc 2>/dev/null | head -n 1 || true)"

if [[ -z "$LATEST_ENC" ]]; then
  echo "ERROR: No encrypted backup found in ${BACKUP_DIR}/ — run 'make backup' first." >&2
  exit 1
fi
if [[ -z "$PASSPHRASE" ]]; then
  echo "ERROR: SCOUT_BACKUP_PASSPHRASE must be set to verify restore." >&2
  exit 1
fi

PREFIX="${LATEST_ENC%.sql.enc}"
CHECKSUM_FILE="${PREFIX}.sha256"

echo "==> Verifying backup checksum..."
(cd "$BACKUP_DIR" && sha256sum -c "$(basename "$CHECKSUM_FILE")")

TEMP_DB="scout_restore_check_$(date +%s)"
TEMP_SQL="$(mktemp)"
trap 'rm -f "$TEMP_SQL"; docker compose exec -T postgres psql -U "$PG_USER" -d postgres -c "DROP DATABASE IF EXISTS ${TEMP_DB};" >/dev/null 2>&1 || true' EXIT

echo "==> Decrypting snapshot into temporary stream..."
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -in "$LATEST_ENC" -out "$TEMP_SQL" -pass env:SCOUT_BACKUP_PASSPHRASE

echo "==> Restoring into isolated temporary database '${TEMP_DB}' (working DB untouched)..."
docker compose exec -T postgres psql -U "$PG_USER" -d postgres -c "CREATE DATABASE ${TEMP_DB};"
docker compose exec -T postgres psql -U "$PG_USER" -d "$TEMP_DB" -v ON_ERROR_STOP=1 < "$TEMP_SQL" >/dev/null

echo "==> Applying post-restore hygiene (revoking sessions, cancelling queued billable jobs, enforcing expiry)..."
RESTORE_URL="postgresql+psycopg://${PG_USER}:${SCOUT_POSTGRES_PASSWORD:-scout_local_dev}@postgres:5432/${TEMP_DB}"
docker compose exec -T -e SCOUT_DATABASE_URL="$RESTORE_URL" api uv run --no-sync scout post-restore-hygiene

RUN_COUNT="$(docker compose exec -T postgres psql -U "$PG_USER" -d "$TEMP_DB" -tAc 'SELECT count(*) FROM runs')"
ACTIVE_QUEUED="$(docker compose exec -T postgres psql -U "$PG_USER" -d "$TEMP_DB" -tAc "SELECT count(*) FROM job_queue WHERE status IN ('queued','claimed')")"
ACTIVE_SESS="$(docker compose exec -T postgres psql -U "$PG_USER" -d "$TEMP_DB" -tAc 'SELECT count(*) FROM sessions WHERE revoked_at IS NULL')"

echo "==> Isolated restore check PASSED!"
echo "    Restored runs=${RUN_COUNT}, active_queued_jobs=${ACTIVE_QUEUED} (must be 0), active_sessions=${ACTIVE_SESS} (must be 0)"
if [[ "$ACTIVE_QUEUED" != "0" || "$ACTIVE_SESS" != "0" ]]; then
  echo "ERROR: Post-restore hygiene invariant violated!" >&2
  exit 1
fi
