#!/usr/bin/env bash
set -euo pipefail

# Load .env safely if present
if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

BACKUP_DIR="${SCOUT_BACKUP_DIR:-backups}"
RETENTION_COUNT="${SCOUT_BACKUP_RETENTION_COUNT:-7}"
PASSPHRASE="${SCOUT_BACKUP_PASSPHRASE:-}"
PG_USER="${SCOUT_POSTGRES_USER:-scout}"
PG_DB="${SCOUT_POSTGRES_DB:-scout}"

if [[ -z "$PASSPHRASE" ]]; then
  echo "ERROR: SCOUT_BACKUP_PASSPHRASE must be set (keep backup keys separate from backups/)." >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BASE_NAME="scout-backup-${STAMP}"
RAW_DUMP="${BACKUP_DIR}/${BASE_NAME}.sql"
ENC_DUMP="${BACKUP_DIR}/${BASE_NAME}.sql.enc"
MANIFEST="${BACKUP_DIR}/${BASE_NAME}.manifest.json"
CHECKSUM_FILE="${BACKUP_DIR}/${BASE_NAME}.sha256"

echo "==> Creating logical PostgreSQL dump (excluding transient sessions)..."
docker compose exec -T postgres pg_dump -U "$PG_USER" -d "$PG_DB" \
  --exclude-table-data=sessions \
  --no-owner --no-acl > "$RAW_DUMP"

echo "==> Encrypting snapshot with AES-256-CBC + PBKDF2..."
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
  -in "$RAW_DUMP" -out "$ENC_DUMP" -pass env:SCOUT_BACKUP_PASSPHRASE
rm -f "$RAW_DUMP"
chmod 600 "$ENC_DUMP"

SHA256="$(sha256sum "$ENC_DUMP" | awk '{print $1}')"
echo "${SHA256}  $(basename "$ENC_DUMP")" > "$CHECKSUM_FILE"

ALEMBIC_HEAD="$(docker compose exec -T postgres psql -U "$PG_USER" -d "$PG_DB" -tAc 'SELECT version_num FROM alembic_version LIMIT 1' 2>/dev/null || echo 'unknown')"
cat > "$MANIFEST" <<EOF
{
  "created_at_utc": "${STAMP}",
  "database": "${PG_DB}",
  "alembic_version": "${ALEMBIC_HEAD}",
  "cipher": "aes-256-cbc-pbkdf2-200000",
  "encrypted_file": "$(basename "$ENC_DUMP")",
  "sha256": "${SHA256}",
  "excluded_tables": ["sessions"]
}
EOF
chmod 600 "$MANIFEST" "$CHECKSUM_FILE"

# Expire old backup generations beyond RETENTION_COUNT
ls -1t "${BACKUP_DIR}"/scout-backup-*.sql.enc 2>/dev/null | tail -n +"$((RETENTION_COUNT + 1))" | while read -r old; do
  prefix="${old%.sql.enc}"
  rm -f "${prefix}.sql.enc" "${prefix}.manifest.json" "${prefix}.sha256"
done

echo "==> Encrypted backup created: ${ENC_DUMP} (sha256=${SHA256:0:16}...)"
