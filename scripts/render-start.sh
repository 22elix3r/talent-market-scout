#!/bin/bash
set -euo pipefail
export PATH="/app/.venv/bin:$PATH"
export SCOUT_ALLOWED_HOSTS="127.0.0.1,localhost,${RENDER_EXTERNAL_HOSTNAME:?}"

alembic upgrade head
python -m scout.worker.main &
worker=$!
unset GEMINI_API_KEY GOOGLE_API_KEY ANTHROPIC_API_KEY OPENAI_API_KEY GROQ_API_KEY
unset ADZUNA_APP_ID ADZUNA_APP_KEY HEADCOUNT_LABS_API_KEY
uvicorn scout.api.app:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log &
api=$!

stop_services() {
    kill -TERM "$worker" "$api" 2>/dev/null || true
    wait
}
trap stop_services EXIT
trap 'exit 0' TERM INT
# If either process dies, let Render restart the complete service.
wait -n
exit 1
