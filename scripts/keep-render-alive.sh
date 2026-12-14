#!/usr/bin/env bash
set -euo pipefail

URL="${RENDER_HEALTHCHECK_URL:-https://talent-market-scout-api-bmfs.onrender.com/healthz}"
LOG_FILE="${KEEPALIVE_LOG_FILE:-/home/elix3r/projects/joveo/.keepalive.log}"
TS="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

HTTP_CODE="$(curl -sS -o /dev/null -w "%{http_code}" --max-time 30 --retry 2 --retry-delay 5 "$URL" || echo "000")"
printf "%s status=%s url=%s\n" "$TS" "$HTTP_CODE" "$URL" >> "$LOG_FILE"

# Keep log bounded to the most recent 200 entries
if [ -f "$LOG_FILE" ] && [ "$(wc -l < "$LOG_FILE")" -gt 200 ]; then
  tail -n 200 "$LOG_FILE" > "${LOG_FILE}.tmp" && mv "${LOG_FILE}.tmp" "$LOG_FILE"
fi
