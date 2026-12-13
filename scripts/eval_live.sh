#!/usr/bin/env bash
set -euo pipefail

echo "================================================================="
echo " Talent Market Scout — Opt-In Live Provider Evaluation Disclosure"
echo "================================================================="
echo " Providers contacted : Adzuna Search API + Google Gemini / Anthropic Claude"
echo " Outbound data       : Approved role/location search queries and"
echo "                       minimized job titles/snippets (PII redacted)"
echo " Configured ceiling  : Max \$${SCOUT_MAX_RUN_COST_USD:-1.50}/run"
echo "================================================================="

if [[ ( -z "${GEMINI_API_KEY:-}" && -z "${GOOGLE_API_KEY:-}" && -z "${ANTHROPIC_API_KEY:-}" ) || -z "${ADZUNA_APP_ID:-}" || -z "${ADZUNA_APP_KEY:-}" ]]; then
  echo "Live credentials are not exported in your environment."
  echo "Configure GEMINI_API_KEY (or ANTHROPIC_API_KEY), ADZUNA_APP_ID, ADZUNA_APP_KEY and SCOUT_ALLOW_LIVE_RESEARCH=true first."
  exit 1
fi

read -r -p "Proceed with budgeted live evaluation? [y/N] " confirm
if [[ "${confirm,,}" != "y" ]]; then
  echo "Cancelled. Zero outbound calls made."
  exit 0
fi

uv run python evals/runner.py --mode live --budget-usd "${SCOUT_MAX_RUN_COST_USD:-1.50}"
