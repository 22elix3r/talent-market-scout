# Talent Market Scout

[![CI](https://github.com/22elix3r/talent-market-scout/actions/workflows/ci.yml/badge.svg)](https://github.com/22elix3r/talent-market-scout/actions/workflows/ci.yml)

**A production-quality local human-in-the-loop LangGraph agent that turns a hiring request into an evidence-backed talent market brief for customer success managers.**

> **Quick links:** [One-Page Write-Up](docs/write-up.md) · [System Architecture](docs/architecture.md) · [Analytical Methodology](docs/methodology.md) · [Operator & Hosted Reviewer Guide](docs/operations.md) · [Offline Evaluation Report](evals/results/offline_eval_latest.md) · **[Live Sample — Clear (Adzuna)](samples/live/clear/brief.md)** · **[Live Sample — Ambiguous Pause/Resume (Headcount Labs)](samples/live/ambiguous/brief.md)** · [Offline Demo Samples](samples/clear/brief.md)

---

## Product Tour (Real Application Screenshots)

### 1. Evidence-Backed Market Brief & Side-by-Side Evidence Inspector
Every metric, pay quartile, skill bar, and employer count opens its exact formula, normalization rule, supporting postings, explicit exclusions (e.g., provider-predicted pay), and inline human correction controls (`v1 → v2`).

![Talent Market Scout brief and side-by-side Evidence Inspector](docs/assets/workspace-brief-evidence.png)

### 2. Human-in-the-Loop Clarification Pause (`LangGraph interrupt()`)
Ambiguous requests like `Engineer, Texas` pause before making any jobs API call, persist checkpoint state to PostgreSQL (`AsyncPostgresSaver`), survive page reloads and worker restarts, and resume on the exact same `thread_id` via `Command(resume=...)`.

![Clarification pause for Engineer, Texas before any jobs search](docs/assets/clarification-pause.png)

### 3. Client Draft Job Ad Comparator & Independent Integrity Verification
Paste a client's draft job title, pay budget, and description to audit title searchability (including jargon/grade-code detection), pay positioning vs. observed `P25–P75`, missing high-frequency canonical skills, and a copyable client-call rewrite checklist—deterministically with zero extra LLM calls.

![Client Draft Job Ad Comparator alongside live market evidence](docs/assets/jd-comparator-and-trace.png)

---

## What It Does

Every recruiting campaign begins with the same client questions: *What title should we use? What is the market paying? Which skills must the job description lead with? How hard will this role be to fill—and how does our client's draft JD stack up?*

**Talent Market Scout** executes a typed Python **LangGraph `StateGraph`** backed by **FastAPI**, **PostgreSQL 16** (durable checkpoints, LangGraph `AsyncPostgresStore` preference memory, and a `SKIP LOCKED` job queue), and a static-exported **Next.js 15 + TypeScript** research workspace served locally on `127.0.0.1:8000`:

- **Human-in-the-loop clarifications & plan review:** Clear requests (`Data Analyst, Bangalore` → `Bengaluru, India`, `INR`) run straight through; ambiguous requests (`Engineer, Texas`) pause via LangGraph `interrupt()` with 1–3 targeted questions before making any jobs call and resume on the exact same checkpointed `thread_id` via `Command(resume=...)`—even across browser refreshes and process restarts. An optional second interrupt lets users inspect, edit, or cancel the bounded search plan before fetching.
- **Model-bound jobs tool with server guardrails & fallback model:** Exposes `search_jobs(country, query, location, max_days_old, page, page_size)` as a LangChain `@tool` bound via `bind_tools`. The server validates every argument against the approved plan, deduplicates fingerprints, caps expansions at **2** (title synonym, then extending `30d → 60d`), and runs relevance extraction **before** the sufficiency check. Structured LLM stages automatically run **primary → 1 schema-repair turn → automatic fallback model** (`SCOUT_FALLBACK_MODEL` or second configured provider key) before failing cleanly.
- **Click any number to inspect evidence (Signature Interaction):** Every metric, pay median, skill bar, and employer count links directly to its exact formula, normalization method, supporting postings, and explicit exclusions. Analysts can correct individual records with a source reference and reason to recompute a new immutable revision (`v2`) with an automatic diff while preserving `v1` and invalidating stale approvals.
- **Pre-export independent evidence integrity gate (`verify_brief_integrity`):** Before any JSON, Markdown, or PDF export is generated (and live in the **Execution Trace & Integrity Inspector**), pure Python independently re-derives `N`, `D`, `P`, `P25`/`Median`/`P75`, canonical skill counts, sample reconciliation, and fact-ID links directly from `brief.evidence.postings`, blocking export with HTTP `409` if any discrepancy is found.
- **Client Draft Job Ad Comparator:** Benchmark any client's draft JD against the completed brief (`POST /api/v1/runs/{id}/revisions/{rev}/compare-draft-jd`) for title alignment, pay competitiveness, canonical skill gaps, and an evidence-cited rewrite checklist.
- **One validated brief → UI, JSON, Markdown, and print-ready PDF:** All outputs render deterministically from one strictly validated Pydantic v2 `MarketBrief` (`extra="forbid"`), with audience-specific projections (`Full Assessment Brief` vs. approval-gated, redacted `Client Handoff`).

---

## Genuine Live Sample Runs (Real LLM + Real Jobs APIs)

Two sanitized, independently integrity-verified live sample runs are committed under `samples/live/` alongside the deterministic Offline Demo fixtures (`samples/clear/`, `samples/ambiguous/`). Credentials, raw HTTP payloads, and employer-owned raw job description excerpts are excluded while preserving every computed metric, pay/skill breakdown, Q&A transcript, attribution, and listing URL.

| Sample | Request & Workflow | Live Provider & Date | Observed Outcome | Artifacts |
|---|---|---|---|---|
| **Clear Live Run** | `Data Analyst, Bangalore` → `Bengaluru, India` (`INR`, zero clarification pause) | **Adzuna Jobs API** + `gemini-3.5-flash-lite` (`2026-12-13 UTC`) | 41 relevant ads across 35 employers; 5 explicit pay disclosures (4 comparable annual INR — band withheld honestly below the `<5` threshold); 12 skills; 5/5 integrity checks passed | [`brief.md`](samples/live/clear/brief.md) · [`brief.json`](samples/live/clear/brief.json) · [`request.json`](samples/live/clear/request.json) · [`qa.json`](samples/live/clear/qa.json) |
| **Ambiguous Live Run (HITL Pause/Resume)** | `Engineer, Texas` → LangGraph `interrupt()` clarification (`Software engineering`, `Austin`) → same-thread resume → `Software Engineer — Austin, Texas, US` (`USD`) | **Headcount Labs Jobs API** (ODbL 1.0) + `gemini-3.5-flash-lite` (`2026-12-13 UTC`) | 45 relevant ads across 19 employers (Apple concentration flagged); 18 explicit pay disclosures, 17 comparable annual USD (`P25 $150,800 · Median $202,482 · P75 $241,750`); 12 skills; 5/5 integrity checks passed | [`brief.md`](samples/live/ambiguous/brief.md) · [`brief.json`](samples/live/ambiguous/brief.json) · [`request.json`](samples/live/ambiguous/request.json) · [`qa.json`](samples/live/ambiguous/qa.json) |

Verify either live sample independently at any time:

```bash
uv run scout verify samples/live/clear/brief.json
uv run scout verify samples/live/ambiguous/brief.json
```

---

## Hosted One-Click Reviewer Link (Optional)

When hosting Talent Market Scout behind a TLS-terminating reverse proxy for recruiting-team review, the workspace owner can issue an **expiring, revocable, budget-capped reviewer invitation** while keeping the local owner password flow and worker-side API key boundary completely intact:

1. **Enable hosted HTTPS settings in `.env` (API container receives zero provider API keys):**
   ```dotenv
   SCOUT_PUBLIC_BASE_URL=https://scout.example.com
   SCOUT_ALLOWED_HOSTS=scout.example.com,127.0.0.1,localhost
   SCOUT_COOKIE_SECURE=true
   SCOUT_REVIEWER_INVITES_ENABLED=true
   SCOUT_REVIEWER_DEFAULT_MAX_LIVE_RUNS=8
   SCOUT_REVIEWER_DEFAULT_TTL_HOURS=168
   ```
   Terminate TLS in front of `127.0.0.1:8000` (e.g., Caddy, Nginx, Fly, Render) and restart with `docker compose up -d --build api worker`.
2. **Generate or revoke an invitation link** via the owner **Diagnostics** tab or CLI:
   ```bash
   docker compose exec -T api uv run --no-sync scout reviewer create \
     --label "Recruiting team review" --max-live-runs 8 --ttl-hours 168
   docker compose exec -T api uv run --no-sync scout reviewer list
   docker compose exec -T api uv run --no-sync scout reviewer revoke inv_<id>
   ```
3. **What recruiters experience:** Opening `https://scout.example.com/r/<token>` exchanges the token server-side for an isolated, HTTP-only `Secure` reviewer session cookie and redirects (`303 See Other`) to `/` so the invite token never stays in browser URLs or history. Reviewers land directly in a scoped Live Research workspace with immediate access to the completed live briefs, a featured **"Engineer, Texas"** live clarification demo, and custom role/location searches—with server-enforced profile isolation, shared live-run budget caps across retries and separate sessions, and zero access to owner runs, diagnostics, or invite administration.

See [Operator & Hosted Reviewer Guide](docs/operations.md) for reverse-proxy details and revocation runbooks.

---

## Two Explicit Modes (Zero Silent Fallback)

| Mode | Default | Keys Required | Outbound Network | Behavior |
|---|---|---|---|---|
| **Offline Demo** | Yes | None | Zero | Runs the complete LangGraph workflow, PostgreSQL checkpoints/store, worker queue, pause/resume protocol, calculators, evidence drawer, integrity gate, JD comparator, and exports using deterministic synthetic fixtures. |
| **Live Research** | Opt-in per run | One LLM key (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `GROQ_API_KEY`) + either `ADZUNA_APP_ID`/`ADZUNA_APP_KEY` **or** `HEADCOUNT_LABS_API_KEY` | Chosen live jobs provider (Adzuna or Headcount Labs) + configured LLM provider | Requires `SCOUT_ALLOW_LIVE_RESEARCH=true`, explicit per-run live provider selection, and UI disclosure acknowledgement. Credentials are mounted in the worker container only. A live failure or quota exhaustion **never** silently switches providers or falls back to fixtures. |

### Free-Account Setup for Headcount Labs (No Paid Usage Required)

Headcount Labs offers a free API tier (**100,000 returned records/UTC month**, **1,000 requests/UTC day**, **1 request/second**) without enabling paid usage or entering a credit card:

1. Create a free API key in the Headcount Labs dashboard (do not enable paid usage).
2. Add these worker-only settings to your local `.env`:
   ```dotenv
   SCOUT_ALLOW_LIVE_RESEARCH=true
   SCOUT_DEFAULT_LIVE_PROVIDER=headcount_labs   # optional; legacy default stays adzuna
   HEADCOUNT_LABS_API_KEY=jc_live_...
   SCOUT_HEADCOUNT_LABS_BASE_URL=https://api.headcountlabs.com
   SCOUT_HEADCOUNT_LABS_MIN_INTERVAL_SEC=1.05
   # Plus one LLM key (e.g. GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY, or GROQ_API_KEY)
   ```
3. Rebuild and restart the local stack (`docker compose up -d --build api worker`), then select **Live Research → Headcount Labs Jobs API** in the UI (or pass `--mode live_research --provider headcount_labs` to `uv run scout run`).
4. Structured job metadata is attributed under ODbL 1.0 (`https://headcountlabs.com/license/`); employer-owned raw job description text is omitted from `client_handoff` exports.

Supported live LLM providers (`SCOUT_LLM_PROVIDER=auto|gemini|anthropic|openai|groq`):
- **Google Gemini:** `gemini-2.5-flash` (`SCOUT_GEMINI_MODEL`, free-tier friendly)
- **Anthropic Claude:** `claude-sonnet-4-20250514` (`SCOUT_CLAUDE_MODEL`)
- **OpenAI:** `gpt-4.1-mini` (`SCOUT_OPENAI_MODEL`)
- **Groq:** `llama-3.3-70b-versatile` (`SCOUT_GROQ_MODEL`)
- **Automatic Fallback:** Set `SCOUT_FALLBACK_MODEL` (or supply a second provider API key) for automatic recovery if structured output fails primary + repair validation.

---

## Architecture Overview

```mermaid
flowchart TD
    A([Hiring Request]) --> B[interpret_request]
    B -->|Clear| D[draft_plan]
    B -->|Ambiguous| E["clarify_interrupt (LangGraph interrupt)"]
    E -->|Command resume=answers| B
    B -->|Unsupported / still vague| X[blocked_return]
    D -->|Review on| G["review_interrupt (LangGraph interrupt)"]
    G -->|Approved / edited| H[select_search]
    D -->|Review off| H
    H --> I["execute_search (@tool search_jobs)"]
    I --> J[normalize_dedupe]
    J -->|LangGraph Send <=25/batch| K[analyze_batch]
    K --> L[merge_analyses]
    L -->|More pages| H
    L -->|Exhausted & expansions < 2| N[broaden_scope]
    N --> H
    L -->|Target met or max expansions| O[compute_metrics]
    O --> P[compose_brief]
    P --> Q["render_outputs (Integrity Gate -> JSON + Markdown + PDF)"]
```

### Typed `ScoutState` Schema (Field-by-Field Reference)

Every field in [`backend/scout/graph/state.py`](backend/scout/graph/state.py) is strictly JSON-serializable so PostgreSQL checkpoints (`AsyncPostgresSaver`) survive worker restarts cleanly. Runtime clients (HTTP/LLM/DB callbacks) live exclusively in `config["configurable"]["deps"]`.

| State Channel | Type / Reducer | Purpose |
|---|---|---|
| `run_id`, `profile_id`, `mode`, `graph_version` | `str` | Immutable run identity, profile isolation key, mode boundary (`offline_demo` / `live_research`), and graph version. |
| `request`, `as_of` | `dict`, ISO `str` | Original hiring text, explicit constraints, saved `AsyncPostgresStore` preferences, review flag, and deterministic timestamp anchor. |
| `intent` | `dict \| None` | Structured `IntentDecision` (`clear`, `needs_clarification`, `blocked_unsupported`, `still_ambiguous`) with normalized role & `LocationHierarchy`. |
| `questions`, `pending_interrupt_id`, `pending_interrupt_kind` | `list[dict]`, `str \| None` | Pending clarification questions or plan-review payload persisted *before* `interrupt()` so UI reloads stay in sync. |
| `clarification_round`, `qa` | `int`, `list[dict]` | Bounded clarification round counter (max 1 follow-up) and chronological answered `QARecord` log. |
| `plan`, `allowed_variants`, `effective_lookback_days`, `lookback_days_requested` | `dict`, `list[str]`, `int` | Approved `SearchPlan`, currently unlocked query variants, and requested vs. broadened date window. |
| `expansions`, `expansions_performed`, `search_exhausted` | `int`, `list[str]`, `bool` | Enforces the hard cap of `<= 2` bounded expansions and records exact reasons for each expansion. |
| `pending_tool_call`, `search_log`, `attempted_fingerprints` | `dict \| None`, `list` | Validated `search_jobs` tool call, complete query-attempt audit log, and SHA-256 query fingerprints preventing duplicate calls. |
| `pages_fetched`, `failed_pages`, `raw_rows_fetched`, `invalid_rows_dropped`, `duplicate_rows_collapsed`, `truncated_retrieval`, `last_page_has_more`, `last_search_error` | `int` / `bool` / `dict` | Complete accounting ledger for sample reconciliation (`raw == invalid + dup + unique`) and partial-failure vs. empty-market differentiation. |
| `postings`, `duplicate_records`, `new_ids`, `pending_batches` | `dict`, `list` | Deduplicated `NormalizedPosting` map, collapsed duplicate records, newly fetched candidate IDs, and token-budgeted batches (`<= 25`). |
| `analyses` | `Annotated[dict, merge_analyses_reducer]` | Keyed merge reducer for parallel LangGraph `Send` batch workers: idempotent on replay, raises on conflicting duplicates. |
| `relevant_count` | `int` | Reconciled cumulative count of confirmed-relevant postings computed *after* extraction, before deciding pagination/broadening. |
| `assumptions`, `warnings`, `node_trace` | `Annotated[list[str], dedupe_str_list_reducer / operator.add]` | Deduplicated assumptions & quality warnings plus the exact ordered node execution path shown in the Trace Inspector. |
| `usage` | `Annotated[dict, merge_usage_reducer]` | Additive token, latency, retry, schema-failure, and versioned USD cost ledger across all nodes and parallel batches. |
| `computed_analysis`, `brief`, `rendered_json`, `rendered_markdown` | `dict \| None`, `str \| None` | Pure-Python deterministic statistics, validated `MarketBrief`, and pre-rendered full JSON/Markdown artifacts. |
| `outcome`, `outcome_detail`, `last_applied_command_id` | `str`, `str \| None` | Terminal or paused lifecycle status and idempotent command tracking. |

### Graph Node Responsibilities

| Node | Role | LLM / Tool |
|---|---|---|
| `interpret_request` | Normalizes role & location aliases, enforces currency precedence (`explicit > saved > market`), detects ambiguity or unsupported markets. | Structured LLM |
| `clarify_interrupt` | Side-effect-free `interrupt()` pause; appends validated user answers to `qa` on `Command(resume=...)`. | None (HITL) |
| `blocked_return` | Terminates cleanly on unsupported markets or persistently vague input with zero provider calls. | None |
| `draft_plan` | Drafts bounded `SearchPlan` (variants, lookback window, target postings, call budget). | Structured LLM |
| `review_interrupt` | Optional second `interrupt()` pause for inline plan edits/approval/cancellation; resets dependent queries if location changes. | None (HITL) |
| `select_search` | Model selects next `search_jobs` `@tool` call; server validates policy & allows 1 corrective turn before failing cleanly. | Tool-bound LLM |
| `execute_search` | Checks idempotent `search_attempts` cache, executes Adzuna/fixture search with retry/circuit breaker, distinguishes errors from empty results. | Provider API |
| `normalize_dedupe` | Sanitizes HTML/PII, collapses cross-page duplicates, applies hard date/location filters, packs token-budgeted `<= 25` batches. | Pure Python |
| `analyze_batch` / `analyze_sequential` | Parallel LangGraph `Send` fan-out (concurrency capped at 3) extracting relevance + verbatim skill/pay spans with 1 missing-ID retry. | Structured LLM |
| `merge_analyses` | Reconciles cumulative `relevant_count` after extraction so low-yield pages trigger broadening properly. | Pure Python |
| `broaden_scope` | Strictly bounded (`<= 2` expansions): #1 title synonym, #2 extend default `30d → 60d` unless locked. | Pure Python |
| `compute_metrics` | Pure-Python demand, pay normalization (`P25`/`Median`/`P75`), canonical skills, confidence caps, trailing-30d outlook, and evidence facts. | Pure Python |
| `compose_brief` | Optional LLM narrative referencing server fact IDs (validated & substituted server-side with deterministic fallback). | Optional LLM |
| `render_outputs` | Deterministically renders full JSON & Markdown from the validated `MarketBrief`. | Pure Python |

---

## Quick Start (Clean Workstation, Zero API Keys)

### Prerequisites
- Docker + Docker Compose v2 (for the full local stack)
- Python 3.12 + `uv`, Node 22+ + `pnpm` (for local CLI, LangGraph Studio & test commands)

### 1. Run with Docker Compose (`make setup`)

```bash
git clone https://github.com/22elix3r/talent-market-scout.git
cd talent-market-scout
make setup
```

`make setup` generates a private `0600` `.env` with unique local credentials, builds the single multi-stage image (Next.js static export + Python 3.12 runtime), runs Alembic migrations, starts PostgreSQL, FastAPI (`127.0.0.1:8000` loopback only), and the LangGraph worker, and prints a one-time setup code. Open **http://127.0.0.1:8000** to set your local owner password and try both guided examples (`Data Analyst, Bangalore` and `Engineer, Texas`) plus UK/Canada/Australia presets.

### 2. Run Interactively via CLI or LangGraph Studio (Zero Docker Needed)

```bash
uv sync --python 3.12
uv run scout run "Data Analyst, Bangalore"
uv run scout run "Engineer, Texas"
uv run scout run "Software Engineer, London, UK" --review --output-dir ./local-out
uv run scout verify samples/clear/brief.json
```

**LangGraph Studio:** `langgraph.json` at the repo root exports `talent_market_scout` (`backend/scout/graph/studio.py:graph`) so you can visualize and step through every node, conditional edge, `interrupt()`, and `Send` fan-out directly in LangGraph Studio (`langgraph dev`).

### 3. Local Operational Commands

| Command | What it does |
|---|---|
| `make setup` | Generate private `.env`, build image, run migrations, start services, print one-time owner code. |
| `make up` / `make down` | Start or stop services without deleting PostgreSQL data (`scout_pgdata`). |
| `make doctor` | Check `/healthz`, `/readyz`, migrations, worker heartbeat, disk space, loopback binding (zero secrets/paid calls). |
| `make verify` | Run Ruff, Mypy, Next.js typecheck + static build, pytest unit tests, and deterministic offline evals (`RUN_INTEGRATION=1 make verify` adds real PostgreSQL + Playwright tests). |
| `uv run scout verify <brief.json>` | Independently verify that every headline statistic in a brief JSON reconciles 100% with its evidence store. |
| `make eval-live` | Show outbound disclosure & spend ceiling before an explicitly authorized live evaluation. |
| `make backup` | Create an AES-256-CBC PBKDF2 encrypted PostgreSQL dump + SHA-256 checksum + manifest in `backups/`. |
| `make restore-check` | Verify checksum, decrypt, restore into an isolated temporary DB, apply post-restore hygiene (revoking sessions & cancelling queued jobs), and verify invariants. |

---

## Supported Global Markets, Attribution & Cost Controls

- **5 Qualified Markets (Adzuna & Headcount Labs):**
  - **India (`in`, default `INR` ₹):** `Bangalore → Bengaluru`, `Bombay → Mumbai`, `Gurgaon → Gurugram`, `LPA`/`crore`/`monthly` pay parsing.
  - **United States (`us`, default `USD` $):** city/state disambiguation (`Texas`, `Portland`, `Springfield`), hourly `× 2,080` full-time annualization.
  - **United Kingdom (`gb`, default `GBP` £):** London, Manchester, Edinburgh, Bristol, Cambridge, Oxford, remote UK; annual GBP parsing.
  - **Canada (`ca`, default `CAD` C$):** Toronto, Vancouver, Montreal, Ottawa, Calgary, Waterloo, remote Canada; annual CAD parsing.
  - **Australia (`au`, default `AUD` A$):** Sydney, Melbourne, Brisbane, Perth, Adelaide, remote Australia; annual AUD parsing.
  - Unqualified markets (e.g., Germany, France, Singapore, UAE, Japan, Switzerland) are blocked cleanly before any search.
- **Provider Attribution & Licensing:**
  - **Adzuna:** Live postings fetched via [The Adzuna API](https://www.adzuna.co.uk/) (`GET /v1/api/jobs/{country}/search/{page}`) without scraping linked employer pages.
  - **Headcount Labs:** Live postings fetched via [Headcount Labs API](https://headcountlabs.com/docs/openapi-reference/) (`GET /v1/jobs`, cursor-paginated, never calling detail/history endpoints). Attribution follows [ODbL 1.0 terms](https://headcountlabs.com/license/) (`Job data: Headcount Labs (https://headcountlabs.com), ODbL 1.0. Job descriptions belong to their employers. Location data © OpenStreetMap contributors and Overture Maps.`), and employer-owned raw job description text is excluded from `client_handoff` exports.
- **Budgets & Cost Controls:** Configurable live ceilings default to `SCOUT_MAX_ROWS_PER_RUN=300`, `SCOUT_MAX_MODEL_CALLS_PER_RUN=30`, `SCOUT_MAX_RUN_COST_USD=1.50`, `SCOUT_MAX_DAILY_COST_USD=10.00`, with per-stage token/cost accounting using versioned pricing (`PRICING_VERSION=2026-12-01`).

---

## Measured Verification Results (Offline Demo & Local PostgreSQL)

All checks below were executed locally against this exact repository state:

| Verification Suite | Result |
|---|---|
| **Python Lint (`ruff`) & Typing (`mypy`)** | **0 errors** across 59 backend source modules + tests/evals/scripts |
| **Frontend (`tsc --noEmit` + `next build` static export)** | **0 errors**, `32.5 kB` route / `136 kB` first-load JS, bundled local fonts (0 external requests) |
| **Unit Suite (`pytest tests/unit`)** | **26 / 26 passed** (worked 8-ad pay math, 0/1/4/5/201/250 scale & `Send` vs. sequential parity, 5 global markets, 0/1/2 expansions, 50-raw/6-relevant low-yield broadening, vague follow-up, plan review edits/cancel, invalid tool call recovery, fallback-model structured recovery, pre-export integrity tamper detection, Client Draft JD Comparator, outlook discrimination & insight support-label consistency, prompt-injection defense, Adzuna 401/429/5xx/circuit-breaker/quarantine) |
| **PostgreSQL Integration Suite (`tests/integration`)** | **2 / 2 passed** (full pause → worker restart → resume on same thread, integrity & Draft JD Comparator APIs, LangGraph `AsyncPostgresStore` preferences + explicit override, 2 concurrent workers race, expired lease recovery, cross-profile 404 isolation, CSRF/Origin 403 guards, human correction → v2 + approval invalidation + PDF export, 7d snippet retention purge, post-restore hygiene) |
| **Playwright Browser & A11y (`tests/browser`)** | **Passed** at `1440px` and `390px` (owner setup, both journeys, mid-pause reload, evidence drawer + inline correction → v2, verified integrity badge, Execution Trace Inspector, Draft JD Comparator, mobile accessible modal + Escape close, zero horizontal overflow, WCAG 2.2 AA DOM checks, zero outbound network calls) |
| **Local Performance (`tests/perf`, 1,000 saved runs + 3 active, 100 reqs)** | Status read `p50 = 7.4 ms`, **`p95 = 15.1 ms`** (target `< 300 ms`); Library page `p50 = 5.2 ms`, **`p95 = 14.0 ms`** (target `< 1,000 ms`) |
| **Deterministic Offline Evals (`evals/runner.py`)** | Intent routing **120/120 (100.0%, 0 premature fetches across IN/US/GB/CA/AU + unsupported)**; Relevance **P=100% / R=100%** (`n=320`); Skill **F1=100%**; Compensation **18/18 (100%, 0 predicted accepted)**; Brief traceability & independent integrity audit **30/30 (0 fabricated claims)** |

---

## Repository Structure

```text
langgraph.json                          # LangGraph Studio graph export
.github/workflows/ci.yml                # Automated lint, strict mypy, unit, evals & Next.js build CI
backend/scout/
  api/, cli/, settings.py, security.py  # FastAPI REST, Argon2id auth, CSRF/CSP, CLI (incl. scout verify)
  contracts/                            # Strict Pydantic v2 brief, graph & API schemas
  graph/                                # LangGraph StateGraph, ScoutState, routing, Send batches, studio.py
  providers/                            # Adzuna live adapter, 5 market profiles, fixtures, @tool, 4 LLM providers + fallback
  analysis/, briefs/, exports/          # Pay math, skills, metrics, integrity verifier, JD comparator, revisions, JSON/MD/PDF
  storage/, worker/                     # SQLAlchemy + Alembic, AsyncPostgresSaver/Store, SKIP LOCKED worker
web/                                    # Next.js 15 + React 19 + TypeScript static export workspace
evals/                                  # 120 intent, 320 posting & 18 compensation frozen eval datasets + runner
samples/{clear,ambiguous}/              # Deterministic Offline Demo sample briefs
samples/live/{clear,ambiguous}/         # Genuine live API sample briefs (Adzuna & Headcount Labs)
tests/{unit,integration,browser,perf}/  # Complete automated verification suites
scripts/                                # setup, doctor, verify, eval_live, encrypted backup & restore-check
docs/                                   # write-up.md, architecture.md, methodology.md, operations.md, openapi.json, assets/
```

---

## Known Limitations & Design Trade-offs

- **Public sample redaction:** Both live samples in `samples/live/` are generated from real Gemini + real Adzuna / Headcount Labs API calls, with employer-owned raw description excerpts (`snippet_excerpt`) and credential-bearing query params omitted for public-repository hygiene; deterministic fixture samples remain under `samples/clear/` and `samples/ambiguous/`.
- **Snippet-only skills:** Adzuna search returns truncated snippets rather than full job descriptions, so skill counts are a conservative lower bound and capped at `Medium` confidence.
- **Demand vs. candidate supply:** Job postings measure observable employer hiring activity, not candidate availability or time-to-fill; hiring outlook labels are explicitly anchored to trailing 30-day employer hiring demand and competition.
- **Workstation + optional hosted reviewer trust model:** Defaults to local loopback operation (`127.0.0.1:8000`) with single-owner Argon2id authentication; optional hosted reviewer links (`SCOUT_REVIEWER_INVITES_ENABLED=true`) add expiring, revocable, budget-capped recruiter sessions behind a TLS reverse proxy without introducing multi-tenant enterprise SSO or multi-node scheduling.
