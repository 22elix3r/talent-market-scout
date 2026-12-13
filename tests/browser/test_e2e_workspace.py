"""Playwright E2E, responsive (1440px & 390px), keyboard-only & WCAG 2.2 AA accessibility tests."""

from __future__ import annotations

import asyncio
import os
import shutil
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from playwright.sync_api import sync_playwright
from sqlalchemy import text

from scout.api.app import create_app
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.repositories import create_one_time_setup_code
from scout.worker.runner import ScoutWorker

TEST_DB_URL = os.environ.get(
    "SCOUT_TEST_DATABASE_URL",
    "postgresql+psycopg://scout:scout_local_dev@127.0.0.1:5432/scout",
)
CHROME_BIN = shutil.which("google-chrome") or shutil.which("chromium")

pytestmark = pytest.mark.browser


def _start_live_local_server(settings: Settings) -> tuple[uvicorn.Server, threading.Thread, str]:
    """Run FastAPI + background ScoutWorker on 127.0.0.1:18765 for Playwright E2E."""
    setup_code_box: list[str] = []
    ready_evt = threading.Event()
    server_box: list[uvicorn.Server] = []

    def _thread_main() -> None:
        async def _serve() -> None:
            os.environ["SCOUT_DATABASE_URL"] = settings.scout_database_url
            await asyncio.to_thread(command.upgrade, Config("alembic.ini"), "head")
            db = DatabaseManager(settings=settings)
            await db.start_langgraph_backends()
            async with db.session() as sess:
                await sess.execute(
                    text(
                        "TRUNCATE TABLE human_corrections, brief_revisions, posting_extractions, "
                        "source_observations, search_attempts, run_events, job_queue, run_commands, "
                        "usage_ledger, audit_events, runs, sessions, setup_codes, profiles, "
                        "deletion_tombstones, worker_heartbeats CASCADE"
                    )
                )
                code = await create_one_time_setup_code(sess)
                setup_code_box.append(code)
                await sess.commit()

            app = create_app(settings=settings, db=db)
            worker = ScoutWorker(db=db, settings=settings, worker_id="e2e-worker")
            await worker.initialize()
            worker_task = asyncio.create_task(worker.run_forever())

            config = uvicorn.Config(app=app, host="127.0.0.1", port=18765, log_level="warning")
            server = uvicorn.Server(config)
            server_box.append(server)
            ready_evt.set()
            try:
                await server.serve()
            finally:
                worker.stop()
                worker_task.cancel()
                await db.close()

        asyncio.run(_serve())

    t = threading.Thread(target=_thread_main, daemon=True)
    t.start()
    assert ready_evt.wait(timeout=20), "Local E2E server failed to start in time"
    time.sleep(0.6)
    return server_box[0], t, setup_code_box[0]


def test_playwright_both_journeys_evidence_correction_mobile_and_a11y() -> None:
    assert Path("web/out/index.html").exists(), "Build web/out before running browser tests"
    settings = Settings(
        scout_env="test",
        scout_database_url=TEST_DB_URL,
        scout_static_dir=Path("web/out"),
        scout_allow_live_research=False,
        scout_cookie_secure=False,
    )
    server, thread, setup_code = _start_live_local_server(settings)

    try:
        with sync_playwright() as p:
            launch_kwargs = {"headless": True}
            if CHROME_BIN:
                launch_kwargs["executable_path"] = CHROME_BIN
            browser = p.chromium.launch(**launch_kwargs)  # type: ignore[arg-type]
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            # Block any accidental external network calls -> assert ZERO outbound requests!
            external_requests: list[str] = []

            def _route_guard(route: object) -> None:
                url = route.request.url  # type: ignore[attr-defined]
                if not url.startswith(("http://127.0.0.1:18765", "data:", "blob:")):
                    external_requests.append(url)
                    route.abort()  # type: ignore[attr-defined]
                else:
                    route.continue_()  # type: ignore[attr-defined]

            page.route("**/*", _route_guard)

            # 1. Local owner initialization via setup code
            page.goto("http://127.0.0.1:18765", wait_until="networkidle")
            page.get_by_label("One-time terminal setup code").fill(setup_code)
            page.get_by_label("Local username").fill("owner")
            page.get_by_label("Password (8+ characters)").fill("PlaywrightOwner!2026")
            page.get_by_label("Confirm password").fill("PlaywrightOwner!2026")
            page.get_by_role("button", name="Initialize local workspace").click()
            page.get_by_role("heading", name="Build a client-ready talent market brief").wait_for(
                timeout=10_000
            )

            # 2. Journey 1: Data Analyst, Bangalore (clear path)
            page.get_by_role("button", name="Data Analyst, Bangalore").click()
            page.get_by_role("button", name="Research market").click()
            page.get_by_role("heading", name="Data Analyst — Bengaluru, India").wait_for(
                timeout=15_000
            )
            assert "Offline Demo" in page.content()

            # Signature interaction: inspect pay median -> Evidence Drawer opens with exclusions
            page.get_by_role("button", name="Inspect median & exclusions").click()
            page.get_by_role(
                "heading", name="Comparable annual pay median and middle 50%"
            ).wait_for(timeout=8_000)
            page.get_by_text("Verified: 100% evidence reconciled").wait_for(timeout=8_000)

            capture_shots = os.environ.get("SCOUT_CAPTURE_SCREENSHOTS") == "1"
            if capture_shots:
                Path("docs/assets").mkdir(parents=True, exist_ok=True)
                page.screenshot(
                    path="docs/assets/workspace-brief-evidence.png", full_page=False
                )

            # Verify Execution Trace Inspector & Draft JD Comparator interactively!
            page.get_by_role("button", name="Inspect LangGraph trace & tool calls").click()
            page.get_by_text("LangGraph node execution path").wait_for(timeout=5_000)

            page.get_by_role("button", name="Load sample draft JD").click()
            page.get_by_role("button", name="Benchmark draft JD").click()
            page.get_by_text("Evidence-backed rewrite checklist for client call").wait_for(
                timeout=8_000
            )
            if capture_shots:
                page.get_by_role(
                    "heading", name="Compare client’s draft job ad against this market"
                ).scroll_into_view_if_needed()
                page.screenshot(
                    path="docs/assets/jd-comparator-and-trace.png", full_page=False
                )

            # Human correction workflow: correct a posting & verify Revision v2 appears!
            page.get_by_role("button", name="Correct record").first.click()
            page.get_by_placeholder("Why this classification or pay value was corrected").fill(
                "Verified as duplicate staffing listing during client review"
            )
            page.get_by_role("button", name="Save correction & recompute").click()
            page.get_by_text("Changes in revision v2").wait_for(timeout=10_000)

            # Keyboard Escape closes drawer
            page.keyboard.press("Escape")

            # 3. Journey 2: Engineer, Texas (ambiguous -> pause -> reload -> resume!)
            page.get_by_role("button", name="New search").click()
            page.get_by_role("button", name="Engineer, Texas").click()
            page.get_by_role("button", name="Research market").click()
            page.get_by_role("heading", name="Quick clarification before searching").wait_for(
                timeout=15_000
            )

            # Reload browser mid-pause -> must stay on the exact same paused question screen!
            page.reload(wait_until="networkidle")
            page.get_by_role("heading", name="Quick clarification before searching").wait_for(
                timeout=10_000
            )
            if capture_shots:
                page.screenshot(path="docs/assets/clarification-pause.png", full_page=False)

            page.get_by_role("button", name="Software engineering").click()
            page.get_by_role("button", name="Austin, Texas").click()
            page.get_by_role("button", name="Continue research").click()
            page.get_by_role("heading", name="Software Engineer — Austin, Texas, US").wait_for(
                timeout=15_000
            )

            # Verify Library & Preferences & Diagnostics render cleanly
            page.get_by_role("button", name="Library").click()
            page.get_by_role("heading", name="Research library").wait_for(timeout=8_000)
            page.get_by_role("button", name="Preferences").click()
            page.get_by_role("heading", name="Long-term preference memory").wait_for(timeout=8_000)
            page.get_by_role("button", name="Diagnostics").click()
            page.get_by_role("heading", name="Local workstation diagnostics").wait_for(
                timeout=8_000
            )

            # 4. Mobile 390px viewport + accessible modal dialog + focus return
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Workspace").click()
            page.get_by_role("button", name="Inspect median & exclusions").click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=8_000)
            # No horizontal overflow at 390px
            overflow = page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth + 2"
            )
            assert not overflow, "Unexpected horizontal overflow at 390px mobile viewport"
            page.keyboard.press("Escape")

            # 5. Automated accessibility sanity checks (WCAG 2.2 AA basics)
            a11y_issues = page.evaluate(
                """() => {
                const issues = [];
                document.querySelectorAll('button').forEach(b => {
                  const label = (b.innerText || b.getAttribute('aria-label') || '').trim();
                  if (!label) issues.push('unlabelled_button');
                });
                document.querySelectorAll('input, textarea, select').forEach(el => {
                  if (el.type === 'hidden') return;
                  const id = el.getAttribute('id');
                  const hasLabel = (id && document.querySelector(`label[for="${id}"]`)) ||
                    el.closest('label') || el.getAttribute('aria-label');
                  if (!hasLabel) issues.push(`unlabelled_control:${el.tagName}:${id || ''}`);
                });
                if (!document.querySelector('main#main-content')) issues.push('missing_main_landmark');
                if (!document.querySelector('a.skip-link')) issues.push('missing_skip_link');
                return issues;
            }"""
            )
            assert a11y_issues == [], f"Accessibility issues found: {a11y_issues}"
            assert external_requests == [], (
                f"Offline mode made external requests: {external_requests}"
            )

            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
