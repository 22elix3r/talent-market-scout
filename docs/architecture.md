# Talent Market Scout — System Architecture

## 1. Local Operating Boundary & Dual Modes

Talent Market Scout runs completely on one local workstation with zero hosted cloud dependencies:

- **Offline Demo (`offline_demo`, default):** Runs the exact same LangGraph `StateGraph`, FastAPI REST layer, durable PostgreSQL worker, pause/resume checkpoints, deterministic calculators, validators, and Next.js static UI against synthetic fixtures (`FixtureJobsProvider` + `ScriptedScoutModel`). Requires zero API keys and makes zero outbound network requests.
- **Live Research (`live_research`, opt-in per run):** Explicitly enabled via `SCOUT_ALLOW_LIVE_RESEARCH=true` and worker-only API keys (`ANTHROPIC_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`). Sends approved search queries to Adzuna Search API and PII-minimized text to Claude (`langchain-anthropic`) after user disclosure confirmation. A live run **never** silently falls back to offline fixtures.

```mermaid
flowchart LR
    subgraph Host[Local workstation]
        U[Browser] -->|Loopback 127.0.0.1:8000| A[FastAPI + Static Next.js]
        C[Local CLI] -->|Same Graph / DB| DB[(PostgreSQL 16)]
        A -->|Transactional Runs & Commands| DB
        W[LangGraph Worker] <-->|SKIP LOCKED Queue + Checkpoints + Store| DB
        A -->|Authorized JSON / MD / PDF Export| U
        B[Encrypted Backup Script] --> DB
    end
    W -. Live mode only .-> J[Adzuna Search API]
    W -. Live mode only .-> L[Anthropic Claude]
```

## 2. LangGraph StateGraph & Routing

The entire agent workflow lives in `backend/scout/graph/`:

```mermaid
flowchart TD
    A([Start]) --> B[interpret_request]
    B --> C{Clear enough?}
    C -->|Yes| D[draft_plan]
    C -->|No| E[clarify_interrupt]
    E -->|Command resume=answers| B
    C -->|Blocked / still ambiguous| X[blocked_return]
    D --> F{Review plan enabled?}
    F -->|Yes| G[review_interrupt]
    G -->|Approved / edited| H[select_search]
    G -->|Cancelled| Z[finalize_non_brief]
    F -->|No| H
    H --> I[execute_search]
    I -->|Empty page| L[merge_analyses]
    I -->|Rows returned| J[normalize_dedupe]
    J -->|Send fan-out <=25/batch| K[analyze_batch]
    J -->|Sequential mode| K2[analyze_sequential]
    K --> L
    K2 --> L
    L --> M{Enough relevant ads?}
    M -->|No, next page allowed| H
    M -->|No pages left, expansions < 2| N[broaden_scope]
    N --> H
    M -->|Target met or exhausted| O[compute_metrics]
    O --> P[compose_brief]
    P --> Q[render_outputs]
    Q --> R([End])
    X --> R
    Z --> R
```

### Key Architectural Invariants

1. **Relevance Before Sufficiency Check:** A page of 50 raw keyword hits may contain only 6 relevant roles. `normalize_dedupe` and `analyze_batch` run on newly seen candidate IDs first so `route_after_merge` routes on the cumulative confirmed relevant count rather than noisy raw volume.
2. **Real Model Tool Calling with Server-Owned Boundaries:** `search_jobs` is exposed as a LangChain `@tool` with a strict Pydantic `SearchToolArgs` schema bound via `ChatAnthropic.bind_tools`. The server validates every model-emitted tool call against the approved `SearchPlan` (country, location, allowed title variants, lookback window, page cap, duplicate fingerprint, provider budget). Invalid calls receive one corrective turn before failing safely.
3. **Pure Serializable Checkpoints:** `ScoutState` stores only JSON-serializable structures. Non-serializable providers, LLM clients, semaphores, and DB callbacks are injected per invocation via `config["configurable"]["deps"]` (`GraphRuntimeDeps`).
4. **Two Dedicated `interrupt()` Nodes:** Both `clarify_interrupt` and `review_interrupt` keep all side effects and question generation outside the interrupt node. Pending questions and `pending_interrupt_id` are persisted prior to pausing, and resumed via `Command(resume=...)` on the exact same `thread_id`.
5. **Parallel Batching with Deterministic Parity:** New postings are packed into batches of at most 25 rows (splitting earlier under a token budget with output headroom) and dispatched via LangGraph `Send("analyze_batch", ...)` with bounded concurrency (`SCOUT_BATCH_CONCURRENCY=3`) and a keyed reducer (`merge_analyses_reducer`) that ignores identical replays and rejects conflicting duplicates. A sequential path (`SCOUT_SEQUENTIAL_ANALYSIS=true`) produces bit-for-bit identical statistics.

## 3. PostgreSQL Persistence, Locking & Crash Recovery

- **Durable Queue (`job_queue`):** API writes `runs`, `run_commands`, `job_queue`, and `run_events` in one ACID transaction with unique idempotency keys per `(profile_id, command_type, idempotency_key)`.
- **Safe Claiming & Thread Serialization:** Workers claim jobs via `FOR UPDATE SKIP LOCKED` in short transactions (never holding SQL transactions across provider/LLM calls) and acquire a per-thread PostgreSQL advisory lock (`pg_try_advisory_lock`) on a dedicated connection before invoking LangGraph.
- **Lease Fencing:** Every claim increments a monotonic `claim_token`. Lease renewal, run status transitions, and brief publication are fenced by `claim_token` and `cancel_requested` so a stalled worker can never overwrite newer state.
- **Idempotent Search Cache (`search_attempts`):** Every successful provider page is keyed by `(run_id, fingerprint)` so crash/sleep recovery never reissues billable live search calls.
- **Long-Term Preference Memory:** Profile-scoped preferences (currency, lookback window, plan review default) are stored in PostgreSQL via LangGraph's `AsyncPostgresStore` under namespace `("profiles", profile_id)`. Free-form prompts are never saved as preferences.

## 4. Security & Data Governance

- **Local Access Control:** Terminal one-time setup code (`scout owner init`), OWASP Argon2id password hashing (`m=19MiB, t=2, p=1`), server-side expiring sessions, HTTP-only `SameSite=Lax` cookies, CSRF header validation (`X-Scout-CSRF`), Host header allowlist, same-origin write guard, restrictive CSP, and URL scheme validation.
- **Prompt Injection Defense:** All untrusted third-party job ad text is stripped of HTML/control characters, minimized of contact PII, wrapped inside `<UNTRUSTED_JOB_AD>` delimiters, and processed without tool bindings during extraction.
- **Immutable Revisions & Client Handoff:** Every human correction creates a new immutable revision (`v2`, `v3`, …), invalidates prior approvals, computes a deterministic diff, and keeps analyst notes distinct from provider facts. Client exports require explicit approval on the exact revision and redact private Q&A, raw snippets, and internal diagnostics.
