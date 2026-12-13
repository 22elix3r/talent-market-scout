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


def _start_live_local_server(
    settings: Settings, port: int = 18765
) -> tuple[uvicorn.Server, threading.Thread, str]:
    """Run FastAPI + background ScoutWorker on 127.0.0.1:<port> for Playwright E2E."""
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

            config = uvicorn.Config(app=app, host="127.0.0.1", port=port, log_level="warning")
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

            # 2. Verify Live Research provider selector & chosen destination disclosure (zero network calls)
            page.get_by_role("radio", name="Live Research").click()
            page.locator("button[data-live-provider='adzuna']").wait_for(timeout=5_000)
            page.locator("button[data-live-provider='headcount_labs']").click()
            page.get_by_text("Live Research outbound disclosure · Headcount Labs Jobs API").wait_for(
                timeout=5_000
            )
            page.get_by_text("https://api.headcountlabs.com/v1/jobs").wait_for(timeout=5_000)
            page.get_by_text("100,000 returned records/UTC month").wait_for(timeout=5_000)
            page.get_by_role("radio", name="Offline Demo").click()

            # 3. Journey 1: Data Analyst, Bangalore (clear path)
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
                page.screenshot(path="docs/assets/workspace-brief-evidence.png", full_page=False)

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
                page.screenshot(path="docs/assets/jd-comparator-and-trace.png", full_page=False)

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


def test_playwright_ui_audit_regressions() -> None:
    """Focused Playwright regression suite covering UI-01 through UI-07 from ui-audit-2026-12-13."""
    assert Path("web/out/index.html").exists(), "Build web/out before running browser tests"
    port = 18766
    base_url = f"http://127.0.0.1:{port}"
    settings = Settings(
        scout_env="test",
        scout_database_url=TEST_DB_URL,
        scout_static_dir=Path("web/out"),
        scout_allow_live_research=False,
        scout_cookie_secure=False,
    )
    server, thread, setup_code = _start_live_local_server(settings, port=port)

    try:
        with sync_playwright() as p:
            launch_kwargs = {"headless": True}
            if CHROME_BIN:
                launch_kwargs["executable_path"] = CHROME_BIN
            browser = p.chromium.launch(**launch_kwargs)  # type: ignore[arg-type]
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            external_requests: list[str] = []

            def _route_guard(route: object) -> None:
                url = route.request.url  # type: ignore[attr-defined]
                if not url.startswith((base_url, "data:", "blob:")):
                    external_requests.append(url)
                    route.abort()  # type: ignore[attr-defined]
                else:
                    route.continue_()  # type: ignore[attr-defined]

            page.route("**/*", _route_guard)

            # UI-07: Owner setup screen has #main-content landmark reachable via skip link
            page.goto(base_url, wait_until="networkidle")
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement?.classList.contains('skip-link')")
            page.keyboard.press("Enter")
            assert page.evaluate("document.activeElement?.id") == "main-content"
            assert page.evaluate("Boolean(document.querySelector('main#main-content'))")

            # Complete owner setup
            page.get_by_label("One-time terminal setup code").fill(setup_code)
            page.get_by_label("Local username").fill("owner")
            page.get_by_label("Password (8+ characters)").fill("PlaywrightOwner!2026")
            page.get_by_label("Confirm password").fill("PlaywrightOwner!2026")
            page.get_by_role("button", name="Initialize local workspace").click()
            page.get_by_role("heading", name="Build a client-ready talent market brief").wait_for(
                timeout=10_000
            )

            # UI-07: Signed-out sign-in screen also has #main-content reachable via skip link
            page.get_by_role("button", name="Sign out").click()
            page.get_by_role("button", name="Sign in").wait_for(timeout=8_000)
            page.goto(base_url, wait_until="networkidle")
            page.get_by_role("button", name="Sign in").wait_for(timeout=8_000)
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement?.classList.contains('skip-link')")
            page.keyboard.press("Enter")
            assert page.evaluate("document.activeElement?.id") == "main-content"
            assert page.evaluate("Boolean(document.querySelector('main#main-content'))")
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement?.id") == "auth-username"

            # Sign back in
            page.get_by_label("Local username").fill("owner")
            page.get_by_label("Password (8+ characters)").fill("PlaywrightOwner!2026")
            page.get_by_role("button", name="Sign in").click()
            page.get_by_role("heading", name="Build a client-ready talent market brief").wait_for(
                timeout=10_000
            )

            # UI-01 (Toolbar approval) + UI-02 (Draft JD revision invalidation)
            page.get_by_role("button", name="Data Analyst, Bangalore").click()
            page.get_by_role("button", name="Research market").click()
            page.get_by_role("heading", name="Data Analyst — Bengaluru, India").wait_for(
                timeout=15_000
            )

            # Create v2 by updating first posting annual pay to 3,000,000 (median moves 15.2 -> 16.0)
            page.get_by_role("button", name="Inspect median & exclusions").click()
            page.get_by_role("button", name="Correct record").first.click()
            page.get_by_label("Annual pay (INR)").fill("3000000")
            page.get_by_placeholder("Why this classification or pay value was corrected").fill(
                "Updated verified annual base from recruiter call"
            )
            page.get_by_role("button", name="Save correction & recompute").click()
            page.get_by_text("Changes in revision v2").wait_for(timeout=10_000)
            page.get_by_text("₹16.0 LPA").first.wait_for(timeout=5_000)

            # UI-02: Run Draft JD benchmark on v2, capture payload, then switch to v1 -> draft stays, benchmark clears
            page.keyboard.press("Escape")  # desktop inspector closes cleanly
            # Verify desktop inspector is non-modal (aside, not dialog) and restores focus on Escape
            assert page.evaluate(
                "document.activeElement?.innerText?.includes('Inspect median & exclusions')"
            )
            page.get_by_role("button", name="Inspect median & exclusions").click()
            page.locator("aside[data-evidence-drawer='true']").wait_for(timeout=5_000)
            assert page.get_by_role("dialog").count() == 0
            page.keyboard.press("Escape")

            page.get_by_role("button", name="Load sample draft JD").click()
            with page.expect_response(
                lambda r: "/revisions/2/compare-draft-jd" in r.url and r.status == 200
            ) as jd_v2_resp_info:
                page.get_by_role("button", name="Benchmark draft JD").click()
            jd_v2_body = jd_v2_resp_info.value.body()
            page.get_by_text("Evidence-backed rewrite checklist for client call").wait_for(
                timeout=8_000
            )

            # UI-02 late-response guard: trigger a v2 benchmark, hold its response, switch to v1, then release v2 response
            held_jd_routes: list[object] = []

            def _hold_jd_v2(route: object) -> None:
                held_jd_routes.append(route)

            page.route("**/revisions/2/compare-draft-jd", _hold_jd_v2)
            page.get_by_role("button", name="Benchmark draft JD").click()
            page.wait_for_timeout(100)
            assert len(held_jd_routes) == 1

            # Switch to v1 while v2 benchmark request is still in flight
            rev_select = page.get_by_label("Select brief revision")
            rev_select.select_option("1")
            page.get_by_role("button", name="Approve v1").wait_for(timeout=8_000)
            # Release late v2 response now that v1 is displayed
            held_jd_routes[0].fulfill(  # type: ignore[attr-defined]
                status=200,
                content_type="application/json",
                body=jd_v2_body,
            )
            page.unroute("**/revisions/2/compare-draft-jd", _hold_jd_v2)
            page.wait_for_timeout(200)

            assert rev_select.input_value() == "1"
            assert page.get_by_label("Client draft job title").input_value() == (
                "Data Analyst Specialist Level IV"
            )
            assert (
                page.get_by_text("Evidence-backed rewrite checklist for client call").count() == 0
            )
            page.get_by_text("Revision changed to v1").wait_for(timeout=5_000)

            # UI-01: Approve v1 from toolbar -> selector, brief median, approval, and exports stay on v1
            page.get_by_role("button", name="Approve v1").click()
            page.get_by_text("Approved", exact=True).wait_for(timeout=8_000)
            assert rev_select.input_value() == "1"
            assert "₹15.2 LPA" in page.locator("article").inner_text()
            md_href = page.get_by_role("link", name="Markdown").get_attribute("href") or ""
            json_href = page.get_by_role("link", name="JSON").get_attribute("href") or ""
            assert "/revisions/1/export" in md_href
            assert "/revisions/1/export" in json_href

            # Open Export modal on approved v1 + check UI-05 focus trap and focus return
            handoff_btn = page.get_by_role("button", name="PDF & Client Handoff")
            handoff_btn.click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=8_000)
            assert "Revision v1" in dialog.inner_text()
            dialog.get_by_text("Ready to export · Revision v1 (approved)").wait_for(timeout=8_000)
            pdf_href = dialog.get_by_role("link", name="Download PDF").get_attribute("href") or ""
            assert "/revisions/1/export" in pdf_href

            # UI-05: Shift+Tab from Close export modal stays inside dialog (does not escape to Attribution)
            assert page.evaluate(
                "document.activeElement?.getAttribute('aria-label')"
            ) == "Close export modal"
            page.keyboard.press("Shift+Tab")
            assert page.evaluate(
                "Boolean(document.querySelector('[role=\"dialog\"]')?.contains(document.activeElement))"
            )
            page.keyboard.press("Tab")
            assert page.evaluate(
                "document.activeElement?.getAttribute('aria-label')"
            ) == "Close export modal"

            # UI-06: At 320x568, approved Client Handoff keeps close button and download links reachable
            page.set_viewport_size({"width": 320, "height": 568})
            page.wait_for_timeout(150)
            close_box = dialog.get_by_role("button", name="Close export modal").bounding_box()
            pdf_box = dialog.get_by_role("link", name="Download PDF").bounding_box()
            md_box = dialog.get_by_role("link", name="Markdown").bounding_box()
            json_box = dialog.get_by_role("link", name="JSON").bounding_box()
            assert close_box and close_box["y"] >= 0 and close_box["y"] + close_box["height"] <= 568
            assert pdf_box and pdf_box["y"] >= 0 and pdf_box["y"] + pdf_box["height"] <= 568
            assert md_box and md_box["y"] >= 0 and md_box["y"] + md_box["height"] <= 568
            assert json_box and json_box["y"] >= 0 and json_box["y"] + json_box["height"] <= 568
            assert page.evaluate("document.body.style.overflow") == "hidden"
            overflow_320 = page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth + 2"
            )
            assert overflow_320 is False, "Unexpected horizontal overflow at 320x568"
            # Verify scrolling over the modal scrolls only inside the modal, not the background page
            bg_scroll_before = page.evaluate("window.scrollY")
            scroll_metrics = page.evaluate(
                """() => {
                const el = document.querySelector('[data-export-scroll="true"]');
                if (!el) return null;
                el.scrollTop = el.scrollHeight;
                return { scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: el.clientHeight };
            }"""
            )
            assert scroll_metrics is not None
            assert scroll_metrics["scrollHeight"] >= scroll_metrics["clientHeight"]
            assert page.evaluate("window.scrollY") == bg_scroll_before

            # Escape closes export modal and restores focus to PDF & Client Handoff button
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(100)
            page.keyboard.press("Escape")
            dialog.wait_for(state="detached", timeout=5_000)
            assert page.evaluate(
                "document.activeElement?.innerText?.includes('PDF & Client Handoff')"
            )

            # UI-05: Mobile 390px Evidence Inspector traps Shift+Tab and restores focus on Escape
            page.get_by_role("button", name="Inspect median & exclusions").click()
            ev_dialog = page.get_by_role("dialog")
            ev_dialog.wait_for(timeout=8_000)
            assert page.evaluate(
                "document.activeElement?.getAttribute('aria-label')"
            ) == "Close evidence inspector"
            page.keyboard.press("Shift+Tab")
            assert page.evaluate(
                "Boolean(document.querySelector('[role=\"dialog\"]')?.contains(document.activeElement))"
            )
            page.keyboard.press("Escape")
            ev_dialog.wait_for(state="detached", timeout=5_000)
            assert page.evaluate(
                "document.activeElement?.innerText?.includes('Inspect median & exclusions')"
            )

            # Restore desktop viewport for remaining checks
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(100)

            # UI-01 (Export dialog approval path): second Bengaluru run, create v2, approve v1 from Export modal
            page.get_by_role("button", name="New search").click()
            page.get_by_role("button", name="Data Analyst, Bangalore").click()
            page.get_by_role("button", name="Research market").click()
            page.get_by_role("heading", name="Data Analyst — Bengaluru, India").wait_for(
                timeout=15_000
            )
            page.get_by_role("button", name="Inspect median & exclusions").click()
            page.get_by_role("button", name="Correct record").first.click()
            page.get_by_label("Annual pay (INR)").fill("3000000")
            page.get_by_placeholder("Why this classification or pay value was corrected").fill(
                "Verified higher base for export approval regression"
            )
            page.get_by_role("button", name="Save correction & recompute").click()
            page.get_by_text("Changes in revision v2").wait_for(timeout=10_000)
            page.keyboard.press("Escape")

            rev_select = page.get_by_label("Select brief revision")
            rev_select.select_option("1")
            page.get_by_role("button", name="Approve v1").wait_for(timeout=8_000)
            page.get_by_role("button", name="PDF & Client Handoff").click()
            exp_dialog = page.get_by_role("dialog")
            exp_dialog.wait_for(timeout=8_000)
            assert "Revision v1" in exp_dialog.inner_text()
            exp_dialog.get_by_role("button", name="Approve Revision v1 now").click()
            exp_dialog.get_by_text("Ready to export · Revision v1 (approved)").wait_for(
                timeout=8_000
            )
            assert "Revision v1" in exp_dialog.inner_text()
            exp_pdf = exp_dialog.get_by_role("link", name="Download PDF").get_attribute("href") or ""
            assert "/revisions/1/export" in exp_pdf
            page.keyboard.press("Escape")
            exp_dialog.wait_for(state="detached", timeout=5_000)
            assert rev_select.input_value() == "1"
            assert "₹15.2 LPA" in page.locator("article").inner_text()
            assert "/revisions/1/export" in (
                page.get_by_role("link", name="Markdown").get_attribute("href") or ""
            )

            # UI-03 & UI-04: Create locked 14-day Austin brief and 30-day Sydney brief, then test Compare
            page.get_by_role("button", name="New search").click()
            page.get_by_role("button", name="Engineer, Texas").click()
            page.get_by_label("Review search plan before searching").check()
            page.get_by_role("button", name="Research market").click()
            page.get_by_role("heading", name="Quick clarification before searching").wait_for(
                timeout=15_000
            )
            page.get_by_role("button", name="Software engineering").click()
            page.get_by_role("button", name="Austin, Texas").click()
            page.get_by_role("button", name="Continue research").click()
            page.get_by_role("heading", name="Review & approve search plan").wait_for(
                timeout=15_000
            )
            page.get_by_label("Lookback window (days)").fill("14")
            page.get_by_label("Lock date window").check()
            page.get_by_role("button", name="Save edits & start search").click()
            page.get_by_role("heading", name="Software Engineer — Austin, Texas, US").wait_for(
                timeout=15_000
            )

            # Also create 30-day Sydney run
            page.get_by_role("button", name="New search").click()
            page.get_by_role("button", name="DevOps Engineer, Sydney, Australia").click()
            page.get_by_role("button", name="Research market").click()
            page.get_by_role("heading", name="DevOps Engineer — Sydney, New South Wales, Australia").wait_for(
                timeout=15_000
            )

            # Open Compare tab and wait for saved runs dropdown to load
            with page.expect_response(
                lambda r: "/api/v1/runs" in r.url and r.status == 200
            ):
                page.get_by_role("button", name="Compare").click()
            page.get_by_role("heading", name="Compare saved briefs").wait_for(timeout=8_000)
            left_sel = page.locator("#cmp-left")
            right_sel = page.locator("#cmp-right")
            page.wait_for_function(
                "() => document.querySelectorAll('#cmp-left option').length >= 4",
                timeout=8_000,
            )
            options = left_sel.locator("option").evaluate_all(
                "els => els.map(e => ({ value: e.value, label: e.textContent || '' }))"
            )
            austin_opt = next(
                o["value"] for o in options if "Austin" in o["label"] or "Texas" in o["label"]
            )
            blr_opt = next(
                o["value"] for o in options if "Bengaluru" in o["label"] or "Bangalore" in o["label"]
            )
            sydney_opt = next(o["value"] for o in options if "Sydney" in o["label"])

            compare_submit = page.locator("#main-content").get_by_role(
                "button", name="Compare", exact=True
            )

            # UI-03 + Compare Context: Compare 14d Austin vs 30d Bengaluru -> context attached to columns, no duplicate cards, suppression reason at delta
            left_sel.select_option(austin_opt)
            right_sel.select_option(blr_opt)
            with page.expect_response(
                lambda r: "/api/v1/compare?" in r.url and r.status == 200
            ) as cmp_resp_info:
                compare_submit.click()
            austin_cmp_body = cmp_resp_info.value.body()
            page.get_by_text("Different effective date windows (14d vs 30d)").wait_for(
                timeout=8_000
            )
            left_col_text = page.locator("th[data-compare-col='left']").inner_text()
            right_col_text = page.locator("th[data-compare-col='right']").inner_text()
            assert "v1" in left_col_text and "14d" in left_col_text and "USD" in left_col_text and "N=" in left_col_text
            assert "v2" in right_col_text or "v1" in right_col_text
            assert "30d" in right_col_text and "INR" in right_col_text and "N=" in right_col_text
            # No duplicate summary cards above the table
            assert page.get_by_text("Left · v1").count() == 1
            rec30_tr = page.locator("tr", has_text="Trailing 30-day ads")
            rec30_text = rec30_tr.inner_text()
            assert "(14d window)" in rec30_text
            assert "Suppressed" in rec30_text
            assert "fewer than 30 days" in rec30_text
            assert "+18 ads" not in rec30_text

            # UI-04: Late response guard + immediate clear when switching Left from Austin to Sydney
            held_cmp_routes: list[object] = []

            def _hold_cmp(route: object) -> None:
                held_cmp_routes.append(route)

            page.route("**/api/v1/compare*", _hold_cmp)
            compare_submit.click()
            page.wait_for_timeout(100)
            assert len(held_cmp_routes) == 1

            # Switch Left selector from Austin to Sydney while Austin comparison is in flight
            left_sel.select_option(sydney_opt)
            assert page.locator("table").count() == 0
            page.get_by_text("Selection changed").wait_for(timeout=5_000)

            # Release superseded Austin response -> must NOT overwrite Sydney selection
            held_cmp_routes[0].fulfill(  # type: ignore[attr-defined]
                status=200,
                content_type="application/json",
                body=austin_cmp_body,
            )
            page.unroute("**/api/v1/compare*", _hold_cmp)
            page.wait_for_timeout(200)
            assert page.locator("table").count() == 0

            # Equivalent 30-day coverage (Sydney 30d vs Bengaluru 30d) still permits trailing-30d delta
            compare_submit.click()
            page.locator("table").wait_for(timeout=8_000)
            syd_rec30 = page.locator("tr", has_text="Trailing 30-day ads").inner_text()
            assert "ads" in syd_rec30 and "Suppressed" not in syd_rec30

            # Mobile 390px Compare keeps page width clean (table scrolls internally)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(100)
            assert not page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth + 2"
            )
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(100)

            # Workspace Context Bar + Brief Jump Navigation + Desktop Evidence Panel Clearance
            page.get_by_role("button", name="Workspace").click()
            ctx_bar = page.locator("[data-workspace-context-bar='true']")
            ctx_bar.wait_for(timeout=8_000)
            assert "DevOps Engineer" in ctx_bar.inner_text()
            assert "Sydney" in ctx_bar.inner_text()
            assert "Completed" in ctx_bar.inner_text()
            approval_group = ctx_bar.locator("[data-approval-export-group='true']")
            assert "Approve v1" in approval_group.inner_text()
            assert "PDF & Client Handoff" in approval_group.inner_text()

            # Compact section jump links keep target headings visible below sticky chrome
            brief_nav = page.get_by_role("navigation", name="Brief sections")
            for jump_label, target_id in [
                ("Evidence", "brief-evidence"),
                ("Draft JD", "brief-draft-jd"),
                ("Run notes", "brief-run-notes"),
            ]:
                brief_nav.get_by_role("link", name=jump_label).click()
                page.wait_for_timeout(150)
                clearance = page.evaluate(
                    """(tid) => {
                    const bar = document.querySelector('[data-workspace-context-bar="true"]');
                    const target = document.getElementById(tid);
                    if (!bar || !target) return null;
                    return {
                      barBottom: bar.getBoundingClientRect().bottom,
                      targetTop: target.getBoundingClientRect().top,
                    };
                }""",
                    target_id,
                )
                assert clearance is not None
                assert clearance["targetTop"] >= clearance["barBottom"] - 2, (
                    f"Jump target #{target_id} clipped behind sticky header: {clearance}"
                )

            # Desktop Evidence panel sits beside brief and clears sticky header
            page.get_by_role("button", name="Open inspector").click()
            aside = page.locator("aside[data-evidence-drawer='true']")
            aside.wait_for(timeout=8_000)
            aside_clearance = page.evaluate(
                """() => {
                const bar = document.querySelector('[data-workspace-context-bar="true"]');
                const el = document.querySelector('aside[data-evidence-drawer="true"]');
                if (!bar || !el) return null;
                return {
                  barBottom: bar.getBoundingClientRect().bottom,
                  asideTop: el.getBoundingClientRect().top,
                  asideLeft: el.getBoundingClientRect().left,
                };
            }"""
            )
            assert aside_clearance is not None
            assert aside_clearance["asideTop"] >= aside_clearance["barBottom"] - 2
            assert aside_clearance["asideLeft"] > 500
            page.keyboard.press("Escape")

            # Library Return-to-Work: create a paused clarification run, find it in Library, and resume cleanly
            page.get_by_role("button", name="New search").click()
            page.get_by_role("button", name="Engineer, Texas").click()
            page.get_by_role("button", name="Research market").click()
            page.get_by_role("heading", name="Quick clarification before searching").wait_for(
                timeout=15_000
            )

            # Paused context bar shows paused status & scope without stale Sydney/Bengaluru brief metadata
            paused_ctx = page.locator("[data-workspace-context-bar='true']")
            paused_ctx.wait_for(timeout=5_000)
            paused_ctx_text = paused_ctx.inner_text()
            assert "Needs clarification" in paused_ctx_text
            assert "DevOps Engineer" not in paused_ctx_text
            assert "PDF & Client Handoff" not in paused_ctx_text
            assert page.get_by_label("Select brief revision").count() == 0

            # Switch to Library: verify structured desktop columns, paused callout, Needs input view, and delete modal
            page.get_by_role("button", name="Library").click()
            page.get_by_role("heading", name="Research library").wait_for(timeout=8_000)
            page.locator("table").wait_for(timeout=8_000)
            headers = page.locator("table thead th").all_inner_texts()
            assert headers == ["Role", "Market", "Status", "Revision", "Last updated", "Actions"]
            paused_callout = page.locator("[data-paused-callout='true']")
            paused_callout.wait_for(timeout=8_000)
            assert "Answer questions" in paused_callout.inner_text()

            # UI-05: Library delete confirmation moves focus into modal, traps Tab, restores on Escape
            page.get_by_role("button", name="Delete run").first.click()
            del_dialog = page.get_by_role("dialog")
            del_dialog.wait_for(timeout=8_000)
            assert page.evaluate(
                "Boolean(document.querySelector('[role=\"dialog\"]')?.contains(document.activeElement))"
            )
            assert page.evaluate("document.activeElement?.innerText?.trim()") == "Cancel"
            page.keyboard.press("Tab")
            assert page.evaluate(
                "Boolean(document.querySelector('[role=\"dialog\"]')?.contains(document.activeElement))"
            )
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement?.innerText?.trim()") == "Cancel"
            page.keyboard.press("Escape")
            del_dialog.wait_for(state="detached", timeout=5_000)
            assert page.evaluate(
                "document.activeElement?.getAttribute('aria-label')"
            ) == "Delete run"

            # Mobile 390px stacked Library layout renders cleanly with zero overflow
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(100)
            assert not page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth + 2"
            )
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(100)

            # Filter to Needs input and click Answer questions to reopen paused thread directly
            page.get_by_role("button", name="Needs input (1)").click()
            page.locator("table tbody tr").get_by_role("button", name="Answer questions").click()
            page.get_by_role("heading", name="Quick clarification before searching").wait_for(
                timeout=10_000
            )
            reopened_ctx = page.locator("[data-workspace-context-bar='true']").inner_text()
            assert "Needs clarification" in reopened_ctx
            assert "PDF & Client Handoff" not in reopened_ctx

            assert external_requests == [], (
                f"Offline mode made external requests: {external_requests}"
            )
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
