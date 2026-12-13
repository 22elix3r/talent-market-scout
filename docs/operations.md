# Talent Market Scout — Local Operator Guide & Runbooks

## 1. Quick Start (Local Workstation, Zero API Keys Required)

Prerequisites: Docker (with Compose v2), Python 3.12 (`uv`), Node 24 (`pnpm`), and OpenSSL.

```bash
# 1. Generate private .env (0600), build static UI + Python image, run migrations,
#    start Postgres/API/Worker on 127.0.0.1:8000, and print a one-time setup code:
make setup

# 2. Open the local workspace:
#    http://127.0.0.1:8000
```

### Equivalent Docker Compose Commands

```bash
docker compose build
docker compose up -d postgres
docker compose run --rm migrate
docker compose up -d api worker
docker compose exec -T api uv run --no-sync scout owner init
```

### Command Reference

| Command | Purpose |
|---|---|
| `make setup` | Check prerequisites, generate `.env` with unique local secrets, build image, migrate DB, start stack, print one-time owner setup code. |
| `make up` / `make down` | Start or stop the local Compose services without deleting the `scout_pgdata` volume. |
| `make doctor` | Check `/healthz`, `/readyz`, migrations, disk space, worker heartbeat, loopback port binding (no secrets printed, zero paid calls). |
| `make verify` | Run Ruff, Mypy, Next.js typecheck + static build, unit tests, deterministic offline evaluation suite (and DB/Playwright tests with `RUN_INTEGRATION=1`). |
| `make eval-live` | Display outbound provider disclosure & budget cap before running an opt-in budgeted live evaluation. |
| `make backup` | Create an AES-256-CBC (PBKDF2) encrypted PostgreSQL logical dump with SHA-256 checksum & schema manifest under `backups/`. |
| `make restore-check` | Verify checksum, decrypt, restore into a temporary isolated database, apply post-restore hygiene, verify zero queued jobs/active sessions, and drop temp DB. |

## 2. Enabling Live Research (Optional)

By default Scout starts in **Offline Demo** mode (`SCOUT_ALLOW_LIVE_RESEARCH=false`). To enable **Live Research**:

1. Edit `.env` (never commit `.env`!) and set either Google Gemini (free tier supported) or Anthropic Claude alongside your Adzuna credentials:
   ```dotenv
   SCOUT_ALLOW_LIVE_RESEARCH=true
   SCOUT_LLM_PROVIDER=gemini
   GEMINI_API_KEY=AIza...
   SCOUT_GEMINI_MODEL=gemini-2.5-flash
   # Or use Claude:
   # SCOUT_LLM_PROVIDER=anthropic
   # ANTHROPIC_API_KEY=sk-ant-...
   ADZUNA_APP_ID=...
   ADZUNA_APP_KEY=...
   ```
2. Restart the stack: `make down && make up`.
3. Note that credentials are mounted into the **worker** service only (`compose.yaml`). The UI requires explicit per-run acknowledgement of the outbound disclosure before dispatching a live run.

## 3. Data Retention, Privacy & Deletion

- **Default Retention:** Source snippets expire after **7 days** (`SCOUT_SNIPPET_RETENTION_DAYS=7`); runs and revisions expire after **30 days** (`SCOUT_RUN_RETENTION_DAYS=30`); unanswered pauses expire after **72 hours** (`SCOUT_PAUSE_EXPIRY_HOURS=72`).
- **Automated Purge:** The worker periodically executes `purge_expired_data()`, nulling expired snippet text, marking affected revisions `evidence_expired=true` & `replayable=false`, and removing expired runs + LangGraph checkpoints. Run manually anytime via `uv run scout purge-expired`.
- **Host Security:** Bind strictly to `127.0.0.1`. Keep `.env`, `.scout_setup_code`, `backups/`, and `SCOUT_BACKUP_PASSPHRASE` on an encrypted workstation disk (LUKS / FileVault).

## 4. Recovery Runbooks

### Forgotten Local Owner Password
```bash
docker compose exec api uv run --no-sync scout owner recover
```
Updates the Argon2id password hash and immediately revokes all active server-side sessions.

### Stalled Jobs After Laptop Sleep or Worker Crash
1. Verify worker liveness via `make doctor` or the **Diagnostics** tab.
2. Restart worker: `docker compose restart worker`.
3. The worker automatically reclaims expired leases (`reclaim_expired_leases`), reads the latest PostgreSQL LangGraph checkpoint, skips already-recorded search attempts, and resumes safely. Jobs exceeding `SCOUT_WORKER_MAX_RETRIES` are quarantined with a user-visible recovery notice.

### Expired or Invalid Live Provider Keys
- Invalid Adzuna or Claude credentials fail immediately without repeated retries (`provider_auth_failed`).
- Offline Demo mode, saved briefs, evidence inspection, comparisons, and exports remain completely usable.
- Update `.env`, restart with `make down && make up`, and click **Retry from checkpoint** (confirming potential additional cost).

### Failed Migration or Damaged Backup
1. Before upgrading schemas, run `make backup && make restore-check`.
2. If an Alembic upgrade fails, inspect `docker compose logs migrate`, roll back the migration (`alembic downgrade -1`), or restore your last verified encrypted snapshot into a fresh isolated database first before swapping over.
3. Always run `scout post-restore-hygiene` after any manual restore so restored sessions are revoked and queued billable commands cannot auto-replay.
