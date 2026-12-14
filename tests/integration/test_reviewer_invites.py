"""PostgreSQL integration tests for hosted reviewer invitations, isolation & shared budgets."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import update

from scout.api.app import create_app
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import ReviewerInviteRow, RunRow, WorkerHeartbeatRow
from scout.storage.repositories import create_profile_direct, create_session
from scout.worker.runner import ScoutWorker

_REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DB_URL = os.environ.get("SCOUT_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not TEST_DB_URL,
    reason="Set SCOUT_TEST_DATABASE_URL to run PostgreSQL reviewer integration tests.",
)


@pytest.fixture(scope="module")
def migrated_hosted_schema() -> None:
    alembic_cfg = Config(str(_REPO_ROOT / "alembic.ini"))
    os.environ["SCOUT_DATABASE_URL"] = TEST_DB_URL
    command.upgrade(alembic_cfg, "head")


@pytest_asyncio.fixture
async def hosted_db_env(
    migrated_hosted_schema: None,
) -> AsyncIterator[tuple[Settings, DatabaseManager]]:
    samples_dir = _REPO_ROOT / "samples"
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        scout_env="test",
        scout_database_url=TEST_DB_URL,
        scout_public_base_url="https://scout.example.com",
        scout_allowed_hosts=["scout.example.com", "127.0.0.1", "localhost", "testserver"],
        scout_cookie_secure=True,
        scout_reviewer_invites_enabled=True,
        scout_allow_live_research=True,
        scout_samples_dir=samples_dir,
        scout_static_dir=Path("/nonexistent-static-for-api-test"),
    )

    db = DatabaseManager(settings=settings)
    await db.start_langgraph_backends()
    async with db.engine.begin() as conn:
        await conn.exec_driver_sql(
            "TRUNCATE TABLE audit_events, deletion_tombstones, usage_ledger, human_corrections, "
            "brief_revisions, search_attempts, posting_extractions, source_observations, "
            "job_queue, run_events, run_commands, runs, sessions, setup_codes, "
            "reviewer_invites, profiles, worker_heartbeats RESTART IDENTITY CASCADE"
        )
    # Seed a worker heartbeat advertising ready live credentials (without giving API secrets!)
    async with db.session() as sess:
        sess.add(
            WorkerHeartbeatRow(
                worker_id="worker-test-1",
                status="healthy",
                active_jobs=0,
                last_heartbeat_at=datetime.now(UTC),
                metadata_json={
                    "live_credentials_configured": True,
                    "live_llm_credentials_configured": True,
                    "live_provider_readiness": {"adzuna": True, "headcount_labs": True},
                    "live_default_provider": "adzuna",
                    "live_llm_provider": "gemini",
                    "live_model_id": "gemini-2.5-flash",
                },
            )
        )
        await sess.commit()
    try:
        yield settings, db
    finally:
        await db.close()


async def _drain_worker(worker: ScoutWorker, max_jobs: int = 10) -> int:
    count = 0
    for _ in range(max_jobs):
        did = await worker.process_one_job()
        if not did:
            break
        count += 1
    return count


@pytest.mark.asyncio
async def test_reviewer_entry_isolation_refresh_budget_revocation_and_hosted_security(
    hosted_db_env: tuple[Settings, DatabaseManager],
) -> None:
    settings, db = hosted_db_env
    app = create_app(settings=settings, db=db)
    transport = httpx.ASGITransport(app=app)

    # Create local owner profile & session
    async with db.session() as sess:
        owner = await create_profile_direct(
            sess, username="owner", password="OwnerSecretPassword!2026", is_owner=True
        )
        owner_sess, owner_tok = await create_session(sess, owner.id)
        await sess.commit()

    owner_headers = {
        "X-Scout-CSRF": owner_sess.csrf_token,
        "Origin": "https://scout.example.com",
    }

    async with httpx.AsyncClient(
        transport=transport,
        base_url="https://scout.example.com",
        cookies={"scout_session": owner_tok},
    ) as owner_client:
        # 1. Hosted Host/Origin/HSTS checks
        bad_host = await owner_client.get(
            "/api/v1/auth/status", headers={"Host": "evil.example.com"}
        )
        assert bad_host.status_code == 400
        assert bad_host.json()["error_code"] == "invalid_host"

        bad_origin = await owner_client.post(
            "/api/v1/owner/invites",
            json={"label": "Blocked"},
            headers={"X-Scout-CSRF": owner_sess.csrf_token, "Origin": "https://evil.example.com"},
        )
        assert bad_origin.status_code == 403
        assert bad_origin.json()["error_code"] == "cross_origin_forbidden"

        # Owner creates an owner-scoped offline run so we can verify reviewers cannot see it
        r_owner_run = await owner_client.post(
            "/api/v1/runs",
            json={"request_text": "Data Analyst, Bangalore", "mode": "offline_demo"},
            headers=owner_headers,
        )
        assert r_owner_run.status_code == 202
        owner_run_id = r_owner_run.json()["run_id"]

        # Owner creates a reviewer invitation with shared cap of 2 live runs
        r_inv = await owner_client.post(
            "/api/v1/owner/invites",
            json={"label": "Joveo Recruiting Team", "max_live_runs": 2, "ttl_hours": 48},
            headers=owner_headers,
        )
        assert r_inv.status_code == 201
        assert "Strict-Transport-Security" in r_inv.headers
        inv_payload = r_inv.json()
        invite_id = inv_payload["invite"]["invite_id"]
        invite_url: str = inv_payload["invite_url"]
        assert invite_url.startswith("https://scout.example.com/r/")
        invite_path = invite_url.removeprefix("https://scout.example.com")
        raw_invite_token = invite_path.removeprefix("/r/")

        # 2. Authorized one-click reviewer entry (Recruiter A): strips token via 303 -> /
        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://scout.example.com",
            follow_redirects=False,
        ) as rec_a:
            r_enter_a = await rec_a.get(invite_path)
            assert r_enter_a.status_code == 303
            assert r_enter_a.headers["location"] == "/"
            assert raw_invite_token not in r_enter_a.headers["location"]
            assert "no-store" in r_enter_a.headers.get("cache-control", "")
            assert r_enter_a.headers.get("referrer-policy") == "no-referrer"
            set_cookie_hdr = r_enter_a.headers.get("set-cookie", "").lower()
            assert "httponly" in set_cookie_hdr
            assert "secure" in set_cookie_hdr

            # Auth status identifies scoped reviewer with full budget
            st_a = (await rec_a.get("/api/v1/auth/status")).json()
            assert st_a["authenticated"] is True
            assert st_a["role"] == "reviewer"
            assert st_a["is_owner"] is False
            assert st_a["reviewer_invite"]["invite_id"] == invite_id
            assert st_a["reviewer_invite"]["remaining_live_runs"] == 2
            csrf_a = st_a["csrf_token"]
            hdrs_a = {"X-Scout-CSRF": csrf_a, "Origin": "https://scout.example.com"}

            # Reviewer can inspect supplied live samples + integrity + PDF export immediately
            samples_list = await rec_a.get("/api/v1/samples/live")
            assert samples_list.status_code == 200
            assert {s["sample_id"] for s in samples_list.json()} >= {"clear", "ambiguous"}

            sample_pdf = await rec_a.get("/api/v1/samples/live/ambiguous/export?format=pdf")
            assert sample_pdf.status_code == 200
            assert sample_pdf.content.startswith(b"%PDF")

            # Reviewer is blocked from owner diagnostics, owner invites, and owner's runs
            assert (await rec_a.get("/api/v1/diagnostics")).status_code == 403
            assert (await rec_a.get("/api/v1/diagnostics/bundle")).status_code == 403
            assert (await rec_a.get("/api/v1/owner/invites")).status_code == 403
            assert (
                await rec_a.post(f"/api/v1/owner/invites/{invite_id}/revoke", headers=hdrs_a)
            ).status_code == 403
            assert (await rec_a.get(f"/api/v1/runs/{owner_run_id}")).status_code == 404

            # Reviewer starts ambiguous run -> clarification pause -> survives refresh & re-click
            r_pause_create = await rec_a.post(
                "/api/v1/runs",
                json={"request_text": "Engineer, Texas", "mode": "offline_demo"},
                headers=hdrs_a,
            )
            assert r_pause_create.status_code == 202
            rec_a_run_id = r_pause_create.json()["run_id"]

            worker = ScoutWorker(settings=settings, db=db)
            assert await _drain_worker(worker) >= 1

            # Simulate browser refresh while paused on clarification
            refreshed = await rec_a.get(f"/api/v1/runs/{rec_a_run_id}")
            assert refreshed.status_code == 200
            ref_data = refreshed.json()
            assert ref_data["status"] == "awaiting_answers"
            assert ref_data["pending_interrupt_kind"] == "clarification"
            assert len(ref_data["pending_questions"]) >= 1

            # Re-clicking the invite link in the same browser preserves session (no orphaned run)
            r_reenter_a = await rec_a.get(invite_path)
            assert r_reenter_a.status_code == 303
            st_a_again = (await rec_a.get("/api/v1/auth/status")).json()
            assert st_a_again["profile_id"] == st_a["profile_id"]

            # Resume same thread to completion
            r_resume = await rec_a.post(
                f"/api/v1/runs/{rec_a_run_id}/resume",
                json={
                    "expected_version": ref_data["version"],
                    "interrupt_id": ref_data["pending_interrupt_id"],
                    "answers": {
                        "role_discipline": "Software engineering",
                        "location_scope": "Austin",
                    },
                },
                headers=hdrs_a,
            )
            assert r_resume.status_code == 202
            assert await _drain_worker(worker) >= 1
            done_a = (await rec_a.get(f"/api/v1/runs/{rec_a_run_id}")).json()
            assert done_a["status"] == "completed"
            assert done_a["latest_brief"]["scope"]["effective_role"] == "Software Engineer"

            # 3. Shared live-run budget enforcement across retries AND separate recruiter session
            # Recruiter A starts live run #1 -> consumes 1/2
            r_live_1 = await rec_a.post(
                "/api/v1/runs",
                json={
                    "request_text": "Data Analyst, Bangalore",
                    "mode": "live_research",
                    "live_provider": "adzuna",
                    "live_disclosure_acknowledged": True,
                },
                headers=hdrs_a,
            )
            assert r_live_1.status_code == 202
            live_run_id = r_live_1.json()["run_id"]
            st_after_1 = (await rec_a.get("/api/v1/auth/status")).json()
            assert st_after_1["reviewer_invite"]["live_runs_used"] == 1
            assert st_after_1["reviewer_invite"]["remaining_live_runs"] == 1

            # Simulate retryable failure on live run #1, then retry -> consumes 2/2 (cannot bypass!)
            async with db.session() as sess:
                await sess.execute(
                    update(RunRow)
                    .where(RunRow.id == live_run_id)
                    .values(status="retryable_error", version=2)
                )
                await sess.commit()

            r_retry_1 = await rec_a.post(
                f"/api/v1/runs/{live_run_id}/retry",
                json={"expected_version": 2, "acknowledge_additional_cost": True},
                headers=hdrs_a,
            )
            assert r_retry_1.status_code == 202
            st_after_2 = (await rec_a.get("/api/v1/auth/status")).json()
            assert st_after_2["reviewer_invite"]["live_runs_used"] == 2
            assert st_after_2["reviewer_invite"]["remaining_live_runs"] == 0

            # Another retry MUST fail with 429 reviewer_budget_exceeded!
            async with db.session() as sess:
                await sess.execute(
                    update(RunRow)
                    .where(RunRow.id == live_run_id)
                    .values(status="retryable_error", version=4)
                )
                await sess.commit()
            r_retry_blocked = await rec_a.post(
                f"/api/v1/runs/{live_run_id}/retry",
                json={"expected_version": 4, "acknowledge_additional_cost": True},
                headers=hdrs_a,
            )
            assert r_retry_blocked.status_code == 429
            assert r_retry_blocked.json()["error_code"] == "reviewer_budget_exceeded"

            # 4. Second recruiter (Recruiter B) opens the SAME invite link: isolated profile,
            #    shares the exact same exhausted live budget!
            async with httpx.AsyncClient(
                transport=transport,
                base_url="https://scout.example.com",
                follow_redirects=False,
            ) as rec_b:
                r_enter_b = await rec_b.get(invite_path)
                assert r_enter_b.status_code == 303
                st_b = (await rec_b.get("/api/v1/auth/status")).json()
                assert st_b["authenticated"] is True
                assert st_b["profile_id"] != st_a["profile_id"]
                assert st_b["reviewer_invite"]["remaining_live_runs"] == 0
                hdrs_b = {"X-Scout-CSRF": st_b["csrf_token"], "Origin": "https://scout.example.com"}

                # Profile isolation: Recruiter B cannot see Recruiter A's or Owner's runs
                assert (await rec_b.get(f"/api/v1/runs/{rec_a_run_id}")).status_code == 404
                assert (await rec_b.get(f"/api/v1/runs/{live_run_id}")).status_code == 404
                assert (await rec_b.get(f"/api/v1/runs/{owner_run_id}")).status_code == 404
                assert (await rec_b.get("/api/v1/runs")).json()["total_matching"] == 0

                # Separate session CANNOT reset shared invitation budget
                r_b_live = await rec_b.post(
                    "/api/v1/runs",
                    json={
                        "request_text": "Engineer, Texas",
                        "mode": "live_research",
                        "live_provider": "headcount_labs",
                        "live_disclosure_acknowledged": True,
                    },
                    headers=hdrs_b,
                )
                assert r_b_live.status_code == 429
                assert r_b_live.json()["error_code"] == "reviewer_budget_exceeded"

                # Offline demo + supplied live samples remain accessible
                assert (await rec_b.get("/api/v1/samples/live")).status_code == 200
                r_b_off = await rec_b.post(
                    "/api/v1/runs",
                    json={"request_text": "Data Analyst, Bangalore", "mode": "offline_demo"},
                    headers=hdrs_b,
                )
                assert r_b_off.status_code == 202
                rec_b_run_id = r_b_off.json()["run_id"]
                assert (await rec_a.get(f"/api/v1/runs/{rec_b_run_id}")).status_code == 404
                assert (await owner_client.get(f"/api/v1/runs/{rec_b_run_id}")).status_code == 404

                # 5. Owner revokes invite -> BOTH active reviewer sessions die immediately (401)
                r_rev = await owner_client.post(
                    f"/api/v1/owner/invites/{invite_id}/revoke", headers=owner_headers
                )
                assert r_rev.status_code == 200
                assert r_rev.json()["status"] == "revoked"

                assert (await rec_a.get("/api/v1/runs")).status_code == 401
                assert (await rec_b.get("/api/v1/runs")).status_code == 401

                # Fresh open of revoked invite is rejected with 410
                r_enter_revoked = await rec_b.get(invite_path)
                assert r_enter_revoked.status_code == 410
                assert r_enter_revoked.json()["error_code"] == "invite_revoked"

        # 6. Expiry enforcement: expired invite invalidates active session immediately & blocks entry
        r_inv2 = await owner_client.post(
            "/api/v1/owner/invites",
            json={"label": "Expiring link", "max_live_runs": 3, "ttl_hours": 1},
            headers=owner_headers,
        )
        inv2_id = r_inv2.json()["invite"]["invite_id"]
        inv2_path = r_inv2.json()["invite_url"].removeprefix("https://scout.example.com")

        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://scout.example.com",
            follow_redirects=False,
        ) as rec_c:
            assert (await rec_c.get(inv2_path)).status_code == 303
            assert (await rec_c.get("/api/v1/runs")).status_code == 200

            # Force invite expiration in DB
            async with db.session() as sess:
                await sess.execute(
                    update(ReviewerInviteRow)
                    .where(ReviewerInviteRow.id == inv2_id)
                    .values(expires_at=datetime.now(UTC) - timedelta(minutes=5))
                )
                await sess.commit()

            assert (await rec_c.get("/api/v1/runs")).status_code == 401
            r_exp_open = await rec_c.get(inv2_path)
            assert r_exp_open.status_code == 410
            assert r_exp_open.json()["error_code"] == "invite_expired"

    # 7. When reviewer invites are disabled (local default), entry is blocked with 403
    local_settings = settings.model_copy(update={"scout_reviewer_invites_enabled": False})
    local_app = create_app(settings=local_settings, db=db)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=local_app),
        base_url="http://127.0.0.1:8000",
        follow_redirects=False,
    ) as local_client:
        r_dis = await local_client.get(inv2_path)
        assert r_dis.status_code == 403
        assert r_dis.json()["error_code"] == "reviewer_invites_disabled"


@pytest.mark.asyncio
async def test_structured_role_location_filters_duplicate_and_sample_compare(
    hosted_db_env: tuple[Settings, DatabaseManager],
) -> None:
    """Verify structured Role/Location, local filters, duplicate preservation, and sample comparison."""
    settings, db = hosted_db_env
    app = create_app(settings=settings, db=db)
    transport = httpx.ASGITransport(app=app)

    async with db.session() as sess:
        owner = await create_profile_direct(
            sess, username="owner2", password="OwnerSecretPassword!2026", is_owner=True
        )
        owner_sess, owner_tok = await create_session(sess, owner.id)
        await sess.commit()

    owner_headers = {
        "X-Scout-CSRF": owner_sess.csrf_token,
        "Origin": "https://scout.example.com",
    }

    async with httpx.AsyncClient(
        transport=transport,
        base_url="https://scout.example.com",
        cookies={"scout_session": owner_tok},
    ) as owner_client:
        # Create structured run with custom lookback + local keyword filters
        r_create = await owner_client.post(
            "/api/v1/runs",
            json={
                "role": "Data Analyst",
                "location": "Bangalore, India",
                "market_country": "in",
                "lookback_days": 21,
                "include_keywords": ["SQL"],
                "exclude_keywords": ["Intern"],
                "mode": "offline_demo",
            },
            headers=owner_headers,
        )
        assert r_create.status_code == 202
        created = r_create.json()
        run_id = created["run_id"]
        assert created["constraints"]["role"] == "Data Analyst"
        assert created["constraints"]["location"] == "Bangalore, India"
        assert created["constraints"]["market_country"] == "in"
        assert created["constraints"]["include_keywords"] == ["SQL"]
        assert created["constraints"]["exclude_keywords"] == ["Intern"]

        worker = ScoutWorker(settings=settings, db=db)
        assert await _drain_worker(worker) >= 1

        done = (await owner_client.get(f"/api/v1/runs/{run_id}")).json()
        assert done["status"] in {"completed", "partial"}
        scope = done["latest_brief"]["scope"]
        assert scope["market_country_hint"] == "in"
        assert scope["include_keywords"] == ["SQL"]
        assert scope["exclude_keywords"] == ["Intern"]

        # Duplicate preserves structured role, location, market_country, and keyword filters
        r_dup = await owner_client.post(
            f"/api/v1/runs/{run_id}/duplicate",
            json={"mode": "offline_demo"},
            headers=owner_headers,
        )
        assert r_dup.status_code == 202
        dup_data = r_dup.json()
        assert dup_data["constraints"]["role"] == "Data Analyst"
        assert dup_data["constraints"]["location"] == "Bangalore, India"
        assert dup_data["constraints"]["market_country"] == "in"
        assert dup_data["constraints"]["include_keywords"] == ["SQL"]
        assert dup_data["constraints"]["exclude_keywords"] == ["Intern"]

        # Create a fresh reviewer invite and verify supplied-sample comparison works with 0 private runs
        r_inv = await owner_client.post(
            "/api/v1/owner/invites",
            json={"label": "Compare reviewer", "max_live_runs": 2, "ttl_hours": 24},
            headers=owner_headers,
        )
        assert r_inv.status_code == 201
        invite_path = r_inv.json()["invite_url"].removeprefix("https://scout.example.com")

        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://scout.example.com",
            follow_redirects=False,
        ) as reviewer_client:
            assert (await reviewer_client.get(invite_path)).status_code == 303

            # Reviewer with 0 private runs can compare the two supplied live samples directly
            r_cmp_samples = await reviewer_client.get(
                "/api/v1/compare?left_run_id=sample:clear&left_rev=1&right_run_id=sample:ambiguous&right_rev=1"
            )
            assert r_cmp_samples.status_code == 200
            cmp_data = r_cmp_samples.json()
            assert cmp_data["left_summary"]["currency"] == "INR"
            assert cmp_data["right_summary"]["currency"] == "USD"
            assert any("currenc" in w.lower() for w in cmp_data["compatibility_warnings"])

            # Profile isolation still prevents comparing against owner's private run_id!
            r_cmp_isolated = await reviewer_client.get(
                f"/api/v1/compare?left_run_id={run_id}&left_rev=1&right_run_id=sample:clear&right_rev=1"
            )
            assert r_cmp_isolated.status_code == 404

        # Owner can compare their own INR run against the INR supplied sample (same currency!)
        r_cmp_mixed = await owner_client.get(
            f"/api/v1/compare?left_run_id={run_id}&left_rev=1&right_run_id=sample:clear&right_rev=1"
        )
        assert r_cmp_mixed.status_code == 200
        mixed = r_cmp_mixed.json()
        assert mixed["left_summary"]["currency"] == "INR"
        assert mixed["right_summary"]["currency"] == "INR"

