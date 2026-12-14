# Talent Market Scout

Turn a role and location into a hiring brief with salary ranges, in-demand skills, hiring activity and a suggested job title. Inspect the postings behind each finding, correct individual records and export the revised brief as Markdown, JSON or PDF.

[One-page write-up](docs/write-up.md) · [Methodology](docs/methodology.md) · [Operations](docs/operations.md) · [Dashboard screenshot](docs/assets/workspace-brief-evidence.png)

## Explore two live runs

These saved results use real jobs APIs and Gemini. Opening them requires no account or API calls.

| Role and location | What happened | Results |
|---|---|---|
| Data Analyst · Bangalore, India | Adzuna returned 41 relevant ads. Only four had comparable pay, so the brief withholds the salary band. | [Brief](samples/live/clear/brief.md) · [JSON](samples/live/clear/brief.json) |
| Engineer · Texas, US | The agent [asked for the discipline and city](samples/live/ambiguous/qa.json), then found 45 relevant software engineering ads in Austin through Headcount Labs. | [Brief](samples/live/ambiguous/brief.md) · [JSON](samples/live/ambiguous/brief.json) |

## Run locally

Install Docker with Compose v2, Make, OpenSSL, uv and pnpm. Start Docker, then run

```sh
git clone https://github.com/22elix3r/talent-market-scout.git
cd talent-market-scout
make setup
```

Open [127.0.0.1:8000](http://127.0.0.1:8000), enter the one-time code printed in the terminal and set an owner password. **Offline Demo** uses synthetic postings and needs no keys. Try **Engineer** and **Texas** to see clarification, or enable **Review search plan** under Filters to edit a search before fetching.

Use `make down` to stop the services and `make up` to restart them with saved runs intact.

## Run a live search

Edit the existing entries in the private `.env` created by setup. The live samples used this Gemini model. Choose one jobs provider per run.

```dotenv
SCOUT_ALLOW_LIVE_RESEARCH=true
SCOUT_LLM_PROVIDER=gemini
SCOUT_GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_API_KEY=<your Gemini key>
SCOUT_DEFAULT_LIVE_PROVIDER=headcount_labs
HEADCOUNT_LABS_API_KEY=<your Headcount Labs key>
```

For Adzuna, set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` and choose `adzuna` as the default. Both providers can be configured together. See [.env.example](.env.example) for other models and spending limits.

Run `docker compose up -d api worker`. Check **Diagnostics**, select **Live Research**, enter a role and location, review the data disclosure and start the search. Live failures never silently switch providers or use fixtures.

## How it works

FastAPI serves the Next.js dashboard. A worker runs a typed [LangGraph workflow](backend/scout/graph/state.py) with PostgreSQL checkpoints. Ambiguous requests pause with `interrupt()` and resume on the same thread with `Command(resume=...)`.

```mermaid
flowchart LR
    A[Request] --> B{Clear?}
    B -->|No| C[Clarify] --> B
    B -->|Yes| D[Plan and optional review]
    D --> E[Jobs API tool] --> F[Deduplicate and analyze batches]
    F -->|Too few ads, up to two expansions| E
    F --> G[Calculate metrics and validate brief]
```

The model selects a search through a bound LangChain tool. Python calculates metrics from the evidence and validates the Pydantic brief before export.

## Limits and verification

- Supported markets are India, the US, the UK, Canada and Australia. Ads measure employer demand. They cannot establish candidate availability or time to hire.
- Truncated listings can undercount skills. Salary bands require at least five comparable observations. Provider coverage, quotas and live results vary.
- Headcount Labs metadata is available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Public samples omit raw employer descriptions.

With Python 3.12 and Node.js 24, run `uv sync`, `(cd web && pnpm install --frozen-lockfile)`, then `make verify` for static checks, a production build, unit tests and the [offline evaluation](evals/results/offline_eval_latest.md).

For integration and browser tests, install Chromium with `uv run playwright install chromium` and run `RUN_INTEGRATION=1 SCOUT_TEST_DATABASE_URL='<disposable PostgreSQL URL>' make verify`. **These tests clear the test database.** Use a separate database with a `postgresql+psycopg://` URL.
