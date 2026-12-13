# Talent Market Scout

**A production-quality local human-in-the-loop LangGraph agent that turns a hiring request into an evidence-backed talent market brief for customer success managers.**

> **Quick links:** [One-Page Write-Up](docs/write-up.md) · [System Architecture](docs/architecture.md) · [Analytical Methodology](docs/methodology.md) · [Local Operator Guide](docs/operations.md) · [Offline Evaluation Report](evals/results/offline_eval_latest.md) · [Clear Sample](samples/clear/brief.md) · [Ambiguous Sample](samples/ambiguous/brief.md)

---

## What It Does

Every recruiting campaign begins with the same client questions: *What title should we use? What is the market paying? Which skills must the job description lead with? How hard will this role be to fill?*

**Talent Market Scout** executes a typed Python **LangGraph `StateGraph`** backed by **FastAPI**, **PostgreSQL 16** (durable checkpoints, LangGraph `AsyncPostgresStore` preference memory, and a `SKIP LOCKED` job queue), and a static-exported **Next.js + TypeScript** research workspace served locally on `127.0.0.1:8000`:

- **Human-in-the-loop clarifications & plan review:** Clear requests (`Data Analyst, Bangalore` → `Bengaluru, India`, `INR`) run straight through; ambiguous requests (`Engineer, Texas`) pause via LangGraph `interrupt()` with 1–3 targeted questions before making any jobs call and resume on the exact same checkpointed `thread_id` via `Command(resume=...)`—even across browser refreshes and process restarts. An optional second interrupt lets users inspect, edit, or cancel the bounded search plan before fetching.
- **Model-bound jobs tool with server guardrails:** Exposes `search_jobs(country, query, location, max_days_old, page, page_size)` as a LangChain `@tool` bound via `ChatAnthropic.bind_tools`. The server validates every argument against the approved plan, deduplicates fingerprints, caps expansions at **2** (title synonym, then extending 30d → 60d), and runs relevance extraction **before** the sufficiency check.
- **Click any number to inspect evidence (Signature Interaction):** Every metric, pay median, skill bar, and employer count links directly to its exact formula, normalization method, supporting postings, and explicit exclusions (such as provider-predicted salaries). Analysts can correct individual records with a source reference and reason to recompute a new immutable revision (`v2`) with an automatic diff while preserving `v1` and invalidating stale approvals.
- **One validated brief → UI, JSON, Markdown, and print-ready PDF:** All outputs render deterministically from one strictly validated Pydantic v2 `MarketBrief` (`extra="forbid"`), with audience-specific projections (`Full Assessment Brief` vs approval-gated, redacted `Client Handoff`).

---

## Two Explicit Modes (Zero Silent Fallback)

| Mode | Default | Keys Required | Outbound Network | Behavior |
|---|---|---|---|---|
| **Offline Demo** | Yes | None | Zero | Runs the complete LangGraph workflow, PostgreSQL checkpoints/store, worker queue, pause/resume protocol, calculators, evidence drawer, and exports using deterministic synthetic fixtures. |
| **Live Research** | Opt-in per run | `GEMINI_API_KEY` (or `ANTHROPIC_API_KEY`), `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Adzuna + Google Gemini or Anthropic Claude | Requires `SCOUT_ALLOW_LIVE_RESEARCH=true` and explicit per-run UI disclosure acknowledgement. Credentials are mounted in the worker container only. A live failure **never** silently switches to fixtures. |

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
    P --> Q["render_outputs (JSON + Markdown + PDF)"]
```

Configured live models: `gemini-2.5-flash` (`SCOUT_GEMINI_MODEL`, free-tier friendly) and `claude-sonnet-4-20250514` (`SCOUT_CLAUDE_MODEL`).

---

## Quick Start (Clean Workstation, Zero API Keys)

### Prerequisites
- Docker + Docker Compose v2 (for the full local stack)
- Python 3.12 + `uv`, Node 24 + `pnpm` (for local development & test commands)

### 1. Run with Docker Compose (`make setup`)

```bash
git clone https://github.com/22elix3r/talent-market-scout.git
cd talent-market-scout
make setup
```

`make setup` generates a private `0600` `.env` with unique local credentials, builds the single multi-stage image (Next.js static export + Python 3.12 runtime), runs Alembic migrations, starts PostgreSQL, FastAPI (`127.0.0.1:8000` loopback only), and the LangGraph worker, and prints a one-time setup code. Open **http://127.0.0.1:8000** to set your local owner password and try both guided examples (`Data Analyst, Bangalore` and `Engineer, Texas`).

### 2. Run Interactively via CLI (No Docker Needed for Offline Demo)

```bash
uv sync --python 3.12
uv run scout run "Data Analyst, Bangalore"
uv run scout run "Engineer, Texas"
uv run scout run "Data Analyst, Bangalore" --review --output-dir ./local-out
```

### 3. Local Operational Commands

| Command | What it does |
|---|---|
| `make setup` | Generate private `.env`, build image, run migrations, start services, print one-time owner code. |
| `make up` / `make down` | Start or stop services without deleting PostgreSQL data (`scout_pgdata`). |
| `make doctor` | Check `/healthz`, `/readyz`, migrations, worker heartbeat, disk space, loopback binding (zero secrets/paid calls). |
| `make verify` | Run Ruff, Mypy, Next.js typecheck + static build, pytest unit tests, and deterministic offline evals (`RUN_INTEGRATION=1 make verify` adds real PostgreSQL + Playwright tests). |
| `make eval-live` | Show outbound disclosure & spend ceiling before an explicitly authorized live evaluation. |
| `make backup` | Create an AES-256-CBC PBKDF2 encrypted PostgreSQL dump + SHA-256 checksum + manifest in `backups/`. |
| `make restore-check` | Verify checksum, decrypt, restore into an isolated temporary DB, apply post-restore hygiene (revoking sessions & cancelling queued jobs), and verify invariants. |

---

## Supported Markets, Attribution & Cost Controls

- **Qualified Markets:** **India** (`in`, default `INR`, handles `Bangalore → Bengaluru`, `Bombay → Mumbai`, `Gurgaon → Gurugram`, `LPA`/`crore`/`monthly` units) and **United States** (`us`, default `USD`, handles city/state disambiguation such as `Texas` and `Portland`, hourly `× 2,080` annualization). Unsupported countries (e.g., UK, Canada, Germany) are surfaced cleanly before any search.
- **Provider Attribution:** Live postings are fetched via [The Adzuna API](https://www.adzuna.co.uk/) (`GET /v1/api/jobs/{country}/search/{page}`) without scraping linked employer pages. Attribution is displayed in the workspace and all JSON, Markdown, and PDF exports.
- **Budgets & Cost Controls:** Configurable live ceilings default to `SCOUT_MAX_ROWS_PER_RUN=300`, `SCOUT_MAX_MODEL_CALLS_PER_RUN=30`, `SCOUT_MAX_RUN_COST_USD=1.50`, `SCOUT_MAX_DAILY_COST_USD=10.00`, with per-stage token/cost accounting using versioned pricing (`PRICING_VERSION=2026-12-01`).

---

## Measured Verification Results (Offline Demo & Local PostgreSQL)

All checks below were executed locally against this exact repository state:

| Verification Suite | Result |
|---|---|
| **Python Lint (`ruff`) & Typing (`mypy`)** | 0 errors across 56 backend modules + tests/evals/scripts |
| **Frontend (`tsc --noEmit` + `next build` static export)** | 0 errors, 28.3 kB route / 131 kB first-load JS, bundled local fonts (0 external requests) |
| **Unit Suite (`pytest tests/unit`)** | **20 / 20 passed** (worked 8-ad pay math, 0/1/4/5/201/250 scale & `Send` vs sequential parity, 0/1/2 expansions, 50-raw/6-relevant low-yield broadening, vague follow-up, plan review edits/cancel, invalid tool call recovery, prompt-injection defense, Adzuna 401/429/5xx/circuit-breaker/quarantine) |
| **PostgreSQL Integration Suite (`tests/integration`)** | **2 / 2 passed** (full pause → worker restart → resume on same thread, LangGraph `AsyncPostgresStore` preferences + explicit override, 2 concurrent workers race, expired lease recovery, cross-profile 404 isolation, CSRF/Origin 403 guards, human correction → v2 + approval invalidation + PDF export, 7d snippet retention purge, post-restore hygiene) |
| **Playwright Browser & A11y (`tests/browser`)** | **Passed** at `1440px` and `390px` (owner setup, both journeys, mid-pause reload, evidence drawer + inline correction → v2, mobile accessible modal + Escape close, zero horizontal overflow, WCAG 2.2 AA DOM checks, zero outbound network calls) |
| **Local Performance (`tests/perf`, 1,000 saved runs + 3 active, 100 reqs)** | Status read `p50 = 7.3 ms`, **`p95 = 16.5 ms`** (target `< 300 ms`); Library page `p50 = 5.2 ms`, **`p95 = 13.1 ms`** (target `< 1,000 ms`) |
| **Deterministic Offline Evals (`evals/runner.py`)** | Intent routing **108/108 (100%, 0 premature fetches)**; Relevance **P=100% / R=100%** (n=320, 160 IN + 160 US); Skill **F1=100%**; Compensation **15/15 (100%, 0 predicted accepted)**; Brief traceability **30/30 (0 fabricated claims)** |

---

## Repository Structure

```text
backend/scout/
  api/, cli/, settings.py, security.py  # FastAPI REST, Argon2id auth, CSRF/CSP, CLI
  contracts/                            # Strict Pydantic v2 brief, graph & API schemas
  graph/                                # LangGraph StateGraph, ScoutState, routing, Send batches, prompts
  providers/                            # Adzuna live adapter, India/US profiles, fixtures, @tool, Claude/Scripted LLM
  analysis/, briefs/, exports/          # Normalization, pay math, skills, metrics, revisions, JSON/MD/PDF
  storage/, worker/                     # SQLAlchemy + Alembic, AsyncPostgresSaver/Store, SKIP LOCKED worker
web/                                    # Next.js 15 + React 19 + TypeScript static export workspace
evals/                                  # 108 intent, 320 posting & 15 compensation frozen eval datasets + runner
samples/{clear,ambiguous}/              # Reproducible sample briefs (request, qa, brief.json, brief.md)
tests/{unit,integration,browser,perf}/  # Complete automated verification suites
scripts/                                # setup, doctor, verify, eval_live, encrypted backup & restore-check
docs/                                   # write-up.md, architecture.md, methodology.md, operations.md, openapi.json
```

---

## Known Limitations & Design Trade-offs

- **Sample runs in `samples/`:** Generated in `offline_demo` mode using deterministic synthetic fixtures because live Adzuna/Anthropic API keys are intentionally kept out of the repository and CI environment; regenerate against live APIs anytime with `uv run scout samples --mode live_research` after configuring `.env`.
- **Snippet-only skills:** Adzuna search returns truncated snippets rather than full job descriptions, so skill counts are a conservative lower bound and capped at `Medium` confidence.
- **Demand vs. candidate supply:** Job postings measure observable employer hiring activity, not candidate availability or time-to-fill; hiring outlook labels are explicitly anchored to trailing 30-day employer competition.
- **Single-workstation trust model:** Designed for local loopback operation (`127.0.0.1:8000`) with single-owner authentication; enterprise SSO, multi-node scheduling, and public internet ingress are intentionally out of scope.
