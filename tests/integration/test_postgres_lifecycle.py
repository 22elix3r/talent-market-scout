"""PostgreSQL integration tests: durable pause/restart/resume, Store prefs, locking, auth, retention & restore."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, update

from scout.api.app import create_app
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import BriefRevisionRow, JobQueueRow, RunRow, SourceObservationRow
from scout.storage.repositories import (
    create_one_time_setup_code,
    create_profile_direct,
    create_session,
    purge_expired_data,
    reapply_post_restore_hygiene,
    reclaim_expired_leases,
)
from scout.worker.runner import ScoutWorker

TEST_DB_URL = os.environ.get(
    "SCOUT_TEST_DATABASE_URL",
    "postgresql+psycopg://scout:scout_local_dev@127.0.0.1:5432/scout",
)

pytestmark = pytest.mark.integration


async def _run_until_settled(worker: ScoutWorker, max_steps: int = 10) -> int:
    processed = 0
    for _ in range(max_steps):
        did = await worker.process_one_job()
        if not did:
            break
        processed += 1
    return processed


@pytest.fixture
async def db_env() -> tuple[Settings, DatabaseManager]:
    settings = Settings(
        scout_env="test",
        scout_database_url=TEST_DB_URL,
        scout_allow_live_research=False,
        scout_cookie_secure=False,
    )
    os.environ["SCOUT_DATABASE_URL"] = TEST_DB_URL
    alembic_cfg = Config("alembic.ini")
    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    db = DatabaseManager(settings=settings)
    await db.start_langgraph_backends()

    # Clean application tables cleanly between integration tests
    async with db.session() as sess:
        from sqlalchemy import text

        await sess.execute(
            text(
                "TRUNCATE TABLE human_corrections, brief_revisions, posting_extractions, "
                "source_observations, search_attempts, run_events, job_queue, run_commands, "
                "usage_ledger, audit_events, runs, sessions, setup_codes, profiles, "
                "deletion_tombstones, worker_heartbeats CASCADE"
            )
        )
        await sess.commit()

    yield settings, db
    await db.close()


@pytest.mark.asyncio
async def test_full_api_worker_pause_restart_resume_preferences_and_corrections(
    db_env: tuple[Settings, DatabaseManager],
) -> None:
    settings, db = db_env
    app = create_app(settings=settings, db=db)

    # 1. Generate setup code & initialize owner via REST API
    async with db.session() as sess:
        setup_code = await create_one_time_setup_code(sess)
        await sess.commit()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        # Unauthenticated read must fail with 401
        r_unauth = await client.get("/api/v1/runs")
        assert r_unauth.status_code == 401

        r_setup = await client.post(
            "/api/v1/auth/setup",
            json={
                "setup_code": setup_code,
                "username": "owner",
                "password": "LocalOwnerPassword!2026",
            },
        )
        assert r_setup.status_code == 201
        csrf = r_setup.json()["csrf_token"]
        headers = {"X-Scout-CSRF": csrf}

        # CSRF missing on write -> 403
        r_nocsrf = await client.post(
            "/api/v1/runs", json={"request_text": "Data Analyst, Bangalore"}
        )
        assert r_nocsrf.status_code == 403

        # Cross-origin write -> 403
        r_xorig = await client.post(
            "/api/v1/runs",
            headers={**headers, "Origin": "https://evil.example.com"},
            json={"request_text": "Data Analyst, Bangalore"},
        )
        assert r_xorig.status_code == 403

        # 2. Create ambiguous run "Engineer, Texas" with idempotency key
        r_create = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={
                "request_text": "Engineer, Texas",
                "mode": "offline_demo",
                "idempotency_key": "idem-amb-1",
            },
        )
        assert r_create.status_code == 202
        run_id = r_create.json()["run_id"]

        # Replay identical idempotency key -> same run_id; changed body -> 409
        r_replay = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={
                "request_text": "Engineer, Texas",
                "mode": "offline_demo",
                "idempotency_key": "idem-amb-1",
            },
        )
        assert r_replay.json()["run_id"] == run_id
        r_conflict = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={
                "request_text": "Data Analyst, Bangalore",
                "mode": "offline_demo",
                "idempotency_key": "idem-amb-1",
            },
        )
        assert r_conflict.status_code == 409

        # Worker 1 runs until clarification interrupt, then simulates PROCESS RESTART!
        worker1 = ScoutWorker(db=db, settings=settings, worker_id="w-before-restart")
        assert await _run_until_settled(worker1) == 1

        r_paused = await client.get(f"/api/v1/runs/{run_id}")
        paused_data = r_paused.json()
        assert paused_data["status"] == "awaiting_answers"
        assert len(paused_data["pending_questions"]) == 2
        int_id = paused_data["pending_interrupt_id"]
        ver = paused_data["version"]

        # Simulate app/worker restart with fresh DatabaseManager & Worker 2!
        db_restarted = DatabaseManager(settings=settings)
        await db_restarted.start_langgraph_backends()
        worker2 = ScoutWorker(db=db_restarted, settings=settings, worker_id="w-after-restart")
        try:
            # Submit answers (double-click stale version rejected with 409!)
            r_resume = await client.post(
                f"/api/v1/runs/{run_id}/resume",
                headers=headers,
                json={
                    "expected_version": ver,
                    "interrupt_id": int_id,
                    "answers": {
                        "role_discipline": "Software engineering",
                        "location_scope": "Austin",
                    },
                },
            )
            assert r_resume.status_code == 202

            # Duplicate stale resume rejected with 409
            r_stale = await client.post(
                f"/api/v1/runs/{run_id}/resume",
                headers=headers,
                json={
                    "expected_version": ver,
                    "interrupt_id": int_id,
                    "answers": {
                        "role_discipline": "Software engineering",
                        "location_scope": "Austin",
                    },
                },
            )
            assert r_stale.status_code == 409

            assert await _run_until_settled(worker2) == 1
        finally:
            await db_restarted.close()

        r_done = await client.get(f"/api/v1/runs/{run_id}")
        done = r_done.json()
        assert done["status"] == "completed"
        assert done["latest_brief"]["scope"]["normalized_location"] == "Austin, Texas, US"
        assert len(done["latest_brief"]["run_notes"]["qa_history"]) == 2

        # 3. Evidence inspection + human correction -> rev v2 + approval + PDF/MD/JSON export
        r_ev = await client.get(
            f"/api/v1/runs/{run_id}/revisions/1/evidence?fact_id=compensation.median_and_band"
        )
        assert r_ev.status_code == 200
        ev_items = r_ev.json()["items"]
        assert len(ev_items) >= 20
        target_pid = ev_items[0]["posting_id"]

        # Pre-export integrity audit & Client Draft JD Comparator endpoints
        r_int = await client.get(f"/api/v1/runs/{run_id}/revisions/1/integrity")
        assert r_int.status_code == 200
        assert r_int.json()["passed"] is True
        assert len(r_int.json()["checks_run"]) == 5

        r_jd = await client.post(
            f"/api/v1/runs/{run_id}/revisions/1/compare-draft-jd",
            headers=headers,
            json={
                "draft_title": "Software Ninja Level IV",
                "draft_text": "Build web backends using Python and SQL.",
                "offered_pay_min": 80000,
                "offered_pay_max": 95000,
                "offered_currency": "USD",
                "offered_period": "annual",
            },
        )
        assert r_jd.status_code == 200
        jd_body = r_jd.json()
        assert jd_body["pay_assessment"]["position"] == "below_p25"
        assert len(jd_body["rewrite_checklist"]) >= 1

        # Approve v1 first, then create correction v2 -> v1 approval invalidated!
        r_app1 = await client.post(
            f"/api/v1/runs/{run_id}/revisions/1/approve", headers=headers, json={}
        )
        assert r_app1.status_code == 200
        assert r_app1.json()["approval_status"] == "approved"

        r_corr = await client.post(
            f"/api/v1/runs/{run_id}/revisions",
            headers=headers,
            json={
                "base_revision_number": 1,
                "corrections": [
                    {
                        "posting_id": target_pid,
                        "override_inclusion": "excluded",
                        "source_reference": "P001",
                        "reason": "Verified staffing duplicate on live client call.",
                    }
                ],
            },
        )
        assert r_corr.status_code == 201
        assert r_corr.json()["metadata"]["revision_number"] == 2

        # Stale v1 approval CANNOT authorize client handoff on v2 (or invalidated v1)
        r_exp_blocked = await client.get(
            f"/api/v1/runs/{run_id}/revisions/2/export?audience=client_handoff&format=pdf"
        )
        assert r_exp_blocked.status_code == 409

        # Approve v2 -> client handoff PDF succeeds!
        r_app2 = await client.post(
            f"/api/v1/runs/{run_id}/revisions/2/approve", headers=headers, json={}
        )
        assert r_app2.status_code == 200
        r_pdf = await client.get(
            f"/api/v1/runs/{run_id}/revisions/2/export?audience=client_handoff&format=pdf"
        )
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b"%PDF-")

        # 4. Preference Memory in PostgreSQL LangGraph Store: saved pref applied, explicit overrides!
        r_pref_put = await client.put(
            "/api/v1/preferences",
            headers=headers,
            json={
                "remember_currency": True,
                "default_currency": "USD",
                "remember_lookback_days": True,
                "default_lookback_days": 14,
                "remember_review_plan": False,
            },
        )
        assert r_pref_put.status_code == 200

        r_run_pref = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={"request_text": "Data Analyst, Bangalore", "mode": "offline_demo"},
        )
        pref_run_id = r_run_pref.json()["run_id"]
        assert await _run_until_settled(worker1) == 1
        pref_done = (await client.get(f"/api/v1/runs/{pref_run_id}")).json()
        assert pref_done["latest_brief"]["scope"]["currency"] == "USD"
        assert pref_done["latest_brief"]["scope"]["currency_source"] == "saved_preference"

        # Explicit currency INR overrides saved preference USD
        r_run_ovr = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={
                "request_text": "Data Analyst, Bangalore",
                "currency": "INR",
                "mode": "offline_demo",
            },
        )
        ovr_run_id = r_run_ovr.json()["run_id"]
        assert await _run_until_settled(worker1) == 1
        ovr_done = (await client.get(f"/api/v1/runs/{ovr_run_id}")).json()
        assert ovr_done["latest_brief"]["scope"]["currency"] == "INR"
        assert ovr_done["latest_brief"]["scope"]["currency_source"] == "explicit_request"

        # 5. Cross-profile isolation: second profile cannot read first profile's run!
        async with db.session() as sess:
            prof2 = await create_profile_direct(sess, "other_user", "OtherSecretPass!2026")
            _s2, tok2 = await create_session(sess, prof2.id)
            await sess.commit()

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8000",
            cookies={"scout_session": tok2},
        ) as other_client:
            r_iso = await other_client.get(f"/api/v1/runs/{run_id}")
            assert r_iso.status_code == 404

        # 6. Logout revokes session -> subsequent reads fail with 401
        r_out = await client.post("/api/v1/auth/logout", headers=headers)
        assert r_out.status_code == 200
        r_after_out = await client.get(f"/api/v1/runs/{run_id}")
        assert r_after_out.status_code == 401


@pytest.mark.asyncio
async def test_concurrent_workers_crash_recovery_retention_and_restore_hygiene(
    db_env: tuple[Settings, DatabaseManager],
) -> None:
    settings, db = db_env
    app = create_app(settings=settings, db=db)

    async with db.session() as sess:
        prof = await create_profile_direct(sess, "owner", "LocalOwnerPassword!2026", is_owner=True)
        sess_row, raw_tok = await create_session(sess, prof.id)
        await sess.commit()

    transport = httpx.ASGITransport(app=app)
    headers = {"X-Scout-CSRF": sess_row.csrf_token}
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://127.0.0.1:8000",
        cookies={"scout_session": raw_tok},
    ) as client:
        # Enqueue 3 runs and race 2 concurrent workers against one DB!
        run_ids = []
        for idx in range(3):
            r = await client.post(
                "/api/v1/runs",
                headers=headers,
                json={"request_text": "Data Analyst, Bangalore", "title": f"Race Run {idx}"},
            )
            assert r.status_code == 202
            run_ids.append(r.json()["run_id"])

        w1 = ScoutWorker(db=db, settings=settings, worker_id="race-w1")
        w2 = ScoutWorker(db=db, settings=settings, worker_id="race-w2")
        await asyncio.gather(_run_until_settled(w1), _run_until_settled(w2))

        # Every run completed cleanly with exactly 1 published revision
        async with db.session() as sess:
            for rid in run_ids:
                revs = list(
                    (
                        await sess.execute(
                            select(BriefRevisionRow).where(BriefRevisionRow.run_id == rid)
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(revs) == 1

        # Simulate expired worker lease after laptop sleep -> reclaim_expired_leases re-queues safely
        r_crash = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={"request_text": "Data Analyst, Bangalore", "title": "Crash Recovery Test"},
        )
        crash_run_id = r_crash.json()["run_id"]
        async with db.session() as sess:
            await sess.execute(
                update(JobQueueRow)
                .where(JobQueueRow.run_id == crash_run_id)
                .values(
                    status="claimed",
                    worker_id="dead-worker",
                    claim_token=1,
                    attempt_count=1,
                    leased_until=datetime.now(UTC) - timedelta(minutes=5),
                )
            )
            await sess.commit()
            reclaimed = await reclaim_expired_leases(sess)
            await sess.commit()
            assert reclaimed == 1

        assert await _run_until_settled(w1) == 1
        assert (await client.get(f"/api/v1/runs/{crash_run_id}")).json()["status"] == "completed"

        # Retention purge: expire snippets (>7d) -> snippets nulled, replayable=False, evidence_expired=True
        async with db.session() as sess:
            await sess.execute(
                update(RunRow)
                .where(RunRow.id == run_ids[0])
                .values(snippet_expires_at=datetime.now(UTC) - timedelta(hours=1))
            )
            await sess.commit()
            stats = await purge_expired_data(sess)
            await sess.commit()
            assert stats["snippets_purged"] > 0

            obs = list(
                (
                    await sess.execute(
                        select(SourceObservationRow).where(
                            SourceObservationRow.run_id == run_ids[0]
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert all(o.snippet_text is None for o in obs)

        # Post-restore hygiene: revokes sessions, cancels queued jobs, reapplies deletion tombstones!
        r_queued = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={"request_text": "Data Analyst, Bangalore", "title": "Queued Before Restore"},
        )
        assert r_queued.status_code == 202
        async with db.session() as sess:
            hygiene = await reapply_post_restore_hygiene(
                sess,
                external_tombstones=[{"entity_type": "run", "entity_id": run_ids[1]}],
            )
            await sess.commit()
            assert hygiene["sessions_revoked"] >= 1
            assert hygiene["queued_jobs_cancelled"] >= 1
            assert hygiene["tombstones_applied"] == 1
            assert await sess.get(RunRow, run_ids[1]) is None
