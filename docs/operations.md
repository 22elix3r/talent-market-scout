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

## 3. Hosting with a One-Click Reviewer Link (Optional)

By default, Scout runs strictly on `127.0.0.1:8000` with `SCOUT_REVIEWER_INVITES_ENABLED=false` and `SCOUT_COOKIE_SECURE=false` so the local workstation workflow is completely preserved. To expose a hosted submission for a recruiting team behind HTTPS:

### 3.1 Configure HTTPS Hostname & Cookies

1. Keep `api` bound to `127.0.0.1:8000` in `compose.yaml` and terminate TLS at a reverse proxy (Caddy, Nginx, Cloudflare Tunnel, Fly, Render, etc.) that forwards the public `Host` header to `127.0.0.1:8000`.
   Example minimal Caddyfile:
   ```caddy
   scout.example.com {
       reverse_proxy 127.0.0.1:8000
   }
   ```
2. Update `.env` on the host (never commit `.env`):
   ```dotenv
   SCOUT_PUBLIC_BASE_URL=https://scout.example.com
   SCOUT_ALLOWED_HOSTS=scout.example.com,127.0.0.1,localhost
   SCOUT_COOKIE_SECURE=true
   SCOUT_REVIEWER_INVITES_ENABLED=true
   SCOUT_REVIEWER_DEFAULT_MAX_LIVE_RUNS=8
   SCOUT_REVIEWER_DEFAULT_TTL_HOURS=168
   SCOUT_REVIEWER_DEFAULT_MAX_SESSIONS=25
   SCOUT_REVIEWER_SESSION_TTL_HOURS=12
   ```
   - `SCOUT_ALLOWED_HOSTS` accepts either a comma-separated list or JSON array, and the hostname of `SCOUT_PUBLIC_BASE_URL` is automatically permitted by the Host/Origin middleware.
   - When `SCOUT_COOKIE_SECURE=true`, session cookies include the `Secure` attribute and FastAPI sends `Strict-Transport-Security: max-age=31536000; includeSubDomains`.
   - Live LLM and jobs API credentials remain strictly mounted in the `worker` container (`compose.yaml`); the `api` container never receives provider secrets.
3. Run migrations and restart the stack:
   ```bash
   docker compose build
   docker compose run --rm migrate
   docker compose up -d api worker
   ```

### 3.2 Generate, Monitor, and Revoke Reviewer Invitations

**Via CLI (works even before opening the browser UI):**
```bash
# Create an expiring, budget-capped link (plaintext URL is printed ONCE; only SHA-256 hash is stored)
docker compose exec -T api uv run --no-sync scout reviewer create \
  --label "Recruiting team review" \
  --max-live-runs 8 \
  --ttl-hours 168 \
  --max-sessions 25

# Inspect shared live-run budget usage and session count
docker compose exec -T api uv run --no-sync scout reviewer list

# Revoke immediately (invalidates all active reviewer sessions + writes a restore tombstone)
docker compose exec -T api uv run --no-sync scout reviewer revoke inv_<id>
```

**Via Owner Web UI:** Sign in as the workspace owner, open the **Diagnostics** tab, and use the **Hosted reviewer invitations** panel to create, copy, monitor, or revoke links.

### 3.3 Security & Budget Guarantees

- **Clean redirect without token leakage:** `GET /r/{token}` verifies the invite server-side, sets an HTTP-only `SameSite=Lax` (`Secure` under HTTPS) reviewer cookie with `Cache-Control: no-store` and `Referrer-Policy: no-referrer`, and redirects `303 See Other` to `/`.
- **Multi-recruiter isolation:** Each distinct browser opening the link gets a separate reviewer profile (`profiles.invite_id = <invite_id>`, `is_owner = false`). Recruiter A cannot read Recruiter B's runs (`404`) and no reviewer can read owner runs (`404`), owner diagnostics (`403`), or invite administration routes (`403`).
- **Shared atomic budget:** Live run creation, live run duplication, and live run retries atomically consume 1 credit from `reviewer_invites.live_runs_used` inside the PostgreSQL transaction (`429 reviewer_budget_exceeded` once exhausted). Retries and separate sessions cannot reset or exceed the invitation cap; resuming an already-admitted paused run does not double-charge.
- **Immediate revocation & expiry:** Revoking an invite or passing `expires_at` immediately invalidates every active reviewer session on its next API call (`401`). Setting `SCOUT_REVIEWER_INVITES_ENABLED=false` disables all reviewer access globally without deleting owner data.

## 4. Data Retention, Privacy & Deletion

- **Default Retention:** Source snippets expire after **7 days** (`SCOUT_SNIPPET_RETENTION_DAYS=7`); runs and revisions expire after **30 days** (`SCOUT_RUN_RETENTION_DAYS=30`); unanswered pauses expire after **72 hours** (`SCOUT_PAUSE_EXPIRY_HOURS=72`).
- **Automated Purge:** The worker periodically executes `purge_expired_data()`, nulling expired snippet text, marking affected revisions `evidence_expired=true` & `replayable=false`, and removing expired runs + LangGraph checkpoints. Run manually anytime via `uv run scout purge-expired`.
- **Host Security:** Bind strictly to `127.0.0.1`. Keep `.env`, `.scout_setup_code`, `backups/`, and `SCOUT_BACKUP_PASSPHRASE` on an encrypted workstation disk (LUKS / FileVault).

## 5. Recovery Runbooks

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
