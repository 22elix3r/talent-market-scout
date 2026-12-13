"""Local performance benchmark: 1,000 saved run summaries + 3 active fixture runs."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from scout import GRAPH_VERSION
from scout.api.app import create_app
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import RunRow
from scout.storage.repositories import create_profile_direct, create_session
from scout.worker.runner import ScoutWorker

TEST_DB_URL = os.environ.get(
    "SCOUT_TEST_DATABASE_URL",
    "postgresql+psycopg://scout:scout_local_dev@127.0.0.1:5432/scout",
)

pytestmark = pytest.mark.perf


def _percentile(values: list[float], q: float) -> float:
    s = sorted(values)
    idx = min(len(s) - 1, int((len(s) - 1) * q))
    return round(s[idx], 2)


@pytest.mark.asyncio
async def test_local_performance_1000_runs_and_3_active_runs() -> None:
    """Section 9 target: p95 < 300ms for status reads and p95 < 1000ms for first library page over 100 requests."""
    settings = Settings(scout_env="test", scout_database_url=TEST_DB_URL)
    os.environ["SCOUT_DATABASE_URL"] = TEST_DB_URL
    await asyncio.to_thread(command.upgrade, Config("alembic.ini"), "head")

    db = DatabaseManager(settings=settings)
    await db.start_langgraph_backends()
    try:
        async with db.session() as sess:
            await sess.execute(
                text(
                    "TRUNCATE TABLE human_corrections, brief_revisions, posting_extractions, "
                    "source_observations, search_attempts, run_events, job_queue, run_commands, "
                    "usage_ledger, audit_events, runs, sessions, setup_codes, profiles CASCADE"
                )
            )
            prof = await create_profile_direct(
                sess, "perf_owner", "PerfPassword!2026", is_owner=True
            )
            sess_row, raw_tok = await create_session(sess, prof.id)
            now = datetime.now(UTC)

            # Seed 1,000 realistic saved run summaries
            bulk_rows = [
                RunRow(
                    id=f"run_perf_{i:04d}",
                    profile_id=prof.id,
                    thread_id=f"thr_perf_{uuid.uuid4().hex[:16]}",
                    graph_version=GRAPH_VERSION,
                    title=f"Data Analyst Bengaluru #{i}"
                    if i % 2 == 0
                    else f"Software Engineer Austin #{i}",
                    request_text="Data Analyst, Bangalore"
                    if i % 2 == 0
                    else "Software Engineer, Austin",
                    constraints_json={},
                    mode="offline_demo",
                    status="completed",
                    pinned=(i < 5),
                    version=2,
                    current_stage="completed",
                    effective_role="Data Analyst" if i % 2 == 0 else "Software Engineer",
                    normalized_location="Bengaluru, India" if i % 2 == 0 else "Austin, Texas, US",
                    country_code="in" if i % 2 == 0 else "us",
                    latest_revision_number=1,
                    relevant_count=44,
                    hiring_outlook="Hard to fill",
                    created_at=now - timedelta(minutes=i),
                    updated_at=now - timedelta(minutes=i),
                )
                for i in range(1000)
            ]
            sess.add_all(bulk_rows)
            await sess.commit()

        app = create_app(settings=settings, db=db)
        headers = {"X-Scout-CSRF": sess_row.csrf_token}
        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8000",
            cookies={"scout_session": raw_tok},
        ) as client:
            # Enqueue 3 active fixture runs and execute concurrently with measurements
            active_ids = []
            for k in range(3):
                r = await client.post(
                    "/api/v1/runs",
                    headers=headers,
                    json={"request_text": "Data Analyst, Bangalore", "title": f"Active Perf {k}"},
                )
                assert r.status_code == 202
                active_ids.append(r.json()["run_id"])

            worker = ScoutWorker(db=db, settings=settings, worker_id="perf-worker")
            await worker.initialize()

            async def _drain_active() -> None:
                for _ in range(3):
                    await worker.process_one_job()

            worker_task = asyncio.create_task(_drain_active())

            status_latencies_ms: list[float] = []
            library_latencies_ms: list[float] = []

            for i in range(100):
                t0 = time.perf_counter()
                r_st = await client.get(f"/api/v1/runs/{active_ids[i % 3]}")
                assert r_st.status_code == 200
                status_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

                t1 = time.perf_counter()
                r_lib = await client.get("/api/v1/runs?limit=25")
                assert r_lib.status_code == 200
                assert len(r_lib.json()["items"]) == 25
                library_latencies_ms.append((time.perf_counter() - t1) * 1000.0)

            await worker_task

        status_p50 = _percentile(status_latencies_ms, 0.50)
        status_p95 = _percentile(status_latencies_ms, 0.95)
        lib_p50 = _percentile(library_latencies_ms, 0.50)
        lib_p95 = _percentile(library_latencies_ms, 0.95)

        perf_report = {
            "recorded_at_utc": datetime.now(UTC).isoformat(),
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "saved_run_summaries": 1000,
            "active_fixture_runs": 3,
            "requests_per_endpoint": 100,
            "status_read_p50_ms": status_p50,
            "status_read_p95_ms": status_p95,
            "library_first_page_p50_ms": lib_p50,
            "library_first_page_p95_ms": lib_p95,
            "targets": {"status_read_p95_ms": 300.0, "library_first_page_p95_ms": 1000.0},
            "passed": status_p95 < 300.0 and lib_p95 < 1000.0,
        }
        out_path = Path("evals/results/local_perf_latest.json")
        await asyncio.to_thread(out_path.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(
            out_path.write_text, json.dumps(perf_report, indent=2) + "\n", encoding="utf-8"
        )

        assert status_p95 < 300.0, f"Status read p95={status_p95}ms exceeded 300ms"
        assert lib_p95 < 1000.0, f"Library page p95={lib_p95}ms exceeded 1000ms"
    finally:
        await db.close()
