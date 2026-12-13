# Talent Market Scout — Architecture & Engineering Write-Up

*One-page technical summary of the human-in-the-loop LangGraph agent built for Joveo.*

## 1. Architecture: Graph, State, and Division of Responsibility

Talent Market Scout separates **language reasoning** from **statistical truth**. The LLM interprets hiring intent, selects bounded search tool calls, extracts verbatim skill/pay spans, and proposes narrative phrasing referencing fact IDs; pure Python computes every count, pay normalization, quartile, confidence tag, and hiring outlook, audits the finished brief via an independent pre-export integrity gate (`verify_brief_integrity`), benchmarks client draft job ads (`compare_draft_jd_to_brief`), and renders the UI, JSON, Markdown, and PDF from one strictly validated `MarketBrief` (`extra="forbid"`, cross-field traceability validators).

The LangGraph `StateGraph` (`backend/scout/graph/builder.py`) owns all routing inside three explicit conditional edges over a JSON-serializable `ScoutState` (`TypedDict`):

1. **`interpret_request` → `draft_plan` | `clarify_interrupt` | `blocked_return`:** Resolves ordinary location aliases automatically (`Bangalore → Bengaluru, India`, defaulting to `INR`) and proceeds directly when clear. When discipline or geography is ambiguous (`Engineer, Texas`), it persists 1–3 structured questions before pausing so zero jobs calls occur prematurely. Unsupported markets and persistently vague answers after a narrower follow-up return an editable draft rather than guessing.
2. **`draft_plan` → `review_interrupt` | `select_search`:** Supports an optional second pause where the CSM inspects and edits title variants, geography, lookback window, target postings, and call budget. Changing location invalidates dependent queries automatically.
3. **`select_search` → `execute_search` → `normalize_dedupe` → `Send("analyze_batch")` → `merge_analyses` → paginate | `broaden_scope` | `compute_metrics`:** The model invokes a LangChain `@tool` (`search_jobs`) bound via `bind_tools` across 5 qualified Adzuna markets (`IN, US, GB, CA, AU`) and 4 configurable LLM providers (`Gemini, Claude, OpenAI, Groq`) with automatic schema-repair + fallback-model recovery, while the server enforces scope, duplicate fingerprints, and budgets (allowing one corrective turn on invalid calls). **Crucially, batched relevance analysis runs before the sufficiency check**: a 50-row keyword page with only 6 relevant ads still triggers bounded broadening (at most 2 expansions: equivalent title synonym, then extending the default 30-day window to 60 days unless locked). Batches of ≤25 postings (split earlier under a token budget) execute in parallel via LangGraph `Send` with concurrency capped at 3 and a keyed reducer (`merge_analyses_reducer`) that ignores replays and rejects conflicting duplicates; sequential mode produces bit-for-bit identical metrics.

All runtime dependencies (provider adapters, LLM clients, DB callbacks) are passed via `config["configurable"]["deps"]` rather than state so PostgreSQL checkpoints remain clean, compact, and portable across restarts.

## 2. Human-in-the-Loop, Persistence & Long-Term Memory

Both pauses use dedicated, side-effect-free nodes (`clarify_interrupt`, `review_interrupt`) calling LangGraph `interrupt(payload)` and resuming on the exact same `configurable.thread_id` via `Command(resume=...)` backed by `AsyncPostgresSaver`. Pending questions and an opaque `pending_interrupt_id` are persisted before pausing; API submissions enforce optimistic concurrency (`expected_version`), interrupt matching, and idempotency keys, returning `409 Conflict` on double-clicks or stale resumes.

A separate durable worker (`backend/scout/worker/runner.py`) claims jobs from PostgreSQL using `FOR UPDATE SKIP LOCKED`, serializes per-thread execution via `pg_try_advisory_lock`, fences publication with monotonic `claim_token` leases, and caches executed search fingerprints in `search_attempts` so crash recovery never reissues live calls. Long-term profile preferences (currency, lookback window, plan review default) live in PostgreSQL via LangGraph's `AsyncPostgresStore` under `("profiles", profile_id)` with strict precedence: `explicit request > saved preference > market default`.

## 3. Concrete Failure Modes Caught & Inherent Limitations

Testing against real PostgreSQL, frozen 120/320/18/30 evaluation datasets, and Playwright surfaced five concrete bugs that we fixed—and several honest boundaries that remain:

- **Regex boundary bug on sentence-ending skills & substring remote-country match (caught by evals):** Our initial skill lookahead rejected `.` after tokens, dropping `Excel.`, `SQL.`, and `AWS.` (`81.1%` recall; fixed to distinguish trailing periods from `.js` extensions → `100.0%` F1). Expanding to Australia revealed `"us" in "remote, australia"` matching US before Australia (fixed with regex word boundaries `\b` → `120/120` intent accuracy).
- **Parallel `Send` event-sequence race (caught by PostgreSQL integration tests):** Concurrent `analyze_batch` workers writing to `run_events` collided on `uq_run_events_run_seq`. Adding `pg_advisory_xact_lock(hashtext('run_events:' || run_id))` serialized per-run sequence assignment cleanly across parallel workers.
- **ORM flush ordering & duplicate responsive DOM IDs:** SQLAlchemy 2.1 flushed `job_queue` before `runs` without explicit parent flushes (fixed with ordered flushes in one transaction), and rendering both desktop/mobile evidence drawers created duplicate input IDs caught by Playwright strict mode (fixed via `matchMedia` conditional mounting).
- **Honest data & provider boundaries:** Adzuna returns search snippets rather than full job descriptions (so skill shares are a conservative lower bound, capped at `Medium` confidence), carries no structured pay-period field (requiring strict predicted-pay exclusion and never inferring period from magnitude), and job postings measure employer demand only—never available candidate supply. Offline evaluation validates graph, math, and contract invariants deterministically; live Adzuna + Claude accuracy must be calibrated separately once live keys are funded.

## 4. What I Would Build Next

The single highest-value next investment is **live provider calibration and multi-source evidence triangulation**: running a budgeted, human-labelled holdout across live India and US Adzuna feeds to calibrate confidence thresholds and outlook rules per job family (especially sparse-pay segments), alongside qualifying a second licensed jobs source behind the `ProviderContract` boundary to reduce single-board sampling bias.
