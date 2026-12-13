"""Focused tests for Headcount Labs provider, cursor pagination, pilot cases & quota behavior."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr

from scout.analysis.compare import compare_brief_revisions
from scout.analysis.integrity import verify_brief_integrity
from scout.briefs.projections import build_export_preview, project_brief_for_audience
from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import SearchToolArgs
from scout.exports.markdown_export import render_brief_markdown
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.state import GraphRuntimeDeps
from scout.providers.base import (
    ProviderAuthError,
    ProviderQuotaExceededError,
)
from scout.providers.headcount_labs import (
    HEADCOUNT_LABS_ATTRIBUTION,
    HEADCOUNT_LABS_ATTRIBUTION_URL,
    HeadcountLabsJobsProvider,
    build_headcount_labs_location_params,
)
from scout.providers.llm import ScriptedScoutModel
from scout.providers.tools import query_fingerprint
from scout.security import redact_secrets
from scout.settings import Settings
from scout.worker.runner import build_jobs_provider


def _make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "scout_env": "test",
        "scout_allow_live_research": True,
        "headcount_labs_api_key": SecretStr("jc_live_testkey123.secretpayload456789"),
        "scout_headcount_labs_base_url": "https://api.headcountlabs.com",
        "scout_headcount_labs_min_interval_sec": 0.0,
        "scout_http_max_transient_retries": 2,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _hcl_job(
    *,
    job_id: str,
    title: str,
    employer: str | None,
    city: str,
    region: str,
    country: str,
    description: str,
    source_posted_at: str | None,
    first_seen_at: str,
    updated_at: str,
    money: list[dict[str, object]] | None = None,
    legacy_pay: dict[str, object] | None = None,
    supplemental_pay: dict[str, object] | None = None,
    source_vendor: str = "greenhouse",
    posting_url: str | None = None,
    work_arrangement: str | None = None,
    attribution: dict[str, object] | None = None,
) -> dict[str, object]:
    posting: dict[str, object] = {
        "posting_id": f"post-{job_id}",
        "source": source_vendor,
        "source_posting_id": f"ext-{job_id}",
        "posting_status": "listed",
        "posting_url": (
            {"state": "known", "value": posting_url}
            if posting_url
            else {"state": "known", "value": f"https://boards.example.com/jobs/{job_id}"}
        ),
        "application_url": {"state": "source_omitted", "value": None},
        "location": {
            "state": "known",
            "value": {"city": city, "region": region, "country": country},
        },
        "money": money or [],
        "source_posted_at": source_posted_at,
        "first_seen_at": first_seen_at,
        "last_completed_fetch_at": updated_at,
    }
    if legacy_pay is not None:
        posting["pay"] = legacy_pay
    if supplemental_pay is not None:
        posting["supplemental_pay"] = supplemental_pay
    if attribution is not None:
        posting["attribution"] = attribution

    return {
        "job_id": job_id,
        "currentness": "current",
        "stale": False,
        "company_id": f"comp-{job_id}",
        "employer_name": (
            {"state": "known", "value": employer}
            if employer is not None
            else {"state": "source_omitted", "value": None}
        ),
        "title": {"state": "known", "value": title},
        "description": {"state": "known", "value": {"text": description}},
        "work_arrangement": (
            {"state": "known", "value": work_arrangement}
            if work_arrangement
            else {"state": "source_omitted", "value": None}
        ),
        "locations": [
            {"state": "known", "value": {"city": city, "region": region, "country": country}}
        ],
        "job_first_seen_at": first_seen_at,
        "job_updated_at": updated_at,
        "postings": [posting],
    }


def test_location_mapping_five_markets_and_bengaluru_bangalore() -> None:
    assert build_headcount_labs_location_params("in", "Bangalore") == {"city": "Bengaluru"}
    assert build_headcount_labs_location_params("in", "Bengaluru, Karnataka") == {
        "city": "Bengaluru"
    }
    assert build_headcount_labs_location_params("in", "Gurgaon") == {"city": "Gurugram"}
    assert build_headcount_labs_location_params("in", "Karnataka") == {"location": "Karnataka"}
    assert build_headcount_labs_location_params("in", "India") == {}

    assert build_headcount_labs_location_params("us", "Austin, Texas") == {
        "city": "Austin",
        "state": "TX",
    }
    assert build_headcount_labs_location_params("us", "Texas") == {"state": "TX"}
    assert build_headcount_labs_location_params("gb", "London") == {"city": "London"}
    assert build_headcount_labs_location_params("ca", "Toronto, Ontario") == {
        "city": "Toronto",
        "state": "ON",
    }
    assert build_headcount_labs_location_params("au", "Sydney, New South Wales") == {
        "city": "Sydney"
    }


def test_provider_scoped_fingerprints_and_secret_redaction() -> None:
    args = SearchToolArgs(
        country="us",
        query="Software Engineer",
        location="Austin",
        max_days_old=30,
        page=1,
        page_size=50,
    )
    fp_adzuna = query_fingerprint(args, provider_id="adzuna")
    fp_hcl = query_fingerprint(args, provider_id="headcount_labs")
    assert fp_adzuna != fp_hcl

    leaked = "Authorization failed for jc_live_abc123456.secret987654 and ar_live_legacy1234567"
    redacted = redact_secrets(leaked)
    assert "jc_live_" not in redacted
    assert "ar_live_" not in redacted
    assert "[REDACTED_HEADCOUNT_LABS_KEY]" in redacted


def test_settings_readiness_and_provider_dispatch_never_auto_switch() -> None:
    # Only Headcount Labs + Gemini configured -> Adzuna is NOT ready, Headcount Labs IS ready
    settings = _make_settings(
        gemini_api_key=SecretStr("AIzaSyFakeGeminiKeyForUnitTest1234567890"),
        adzuna_app_id=SecretStr(""),
        adzuna_app_key=SecretStr(""),
    )
    assert settings.llm_credentials_configured is True
    assert settings.adzuna_credentials_configured is False
    assert settings.headcount_labs_credentials_configured is True
    assert settings.live_provider_readiness() == {"adzuna": False, "headcount_labs": True}
    assert settings.live_research_ready_for("headcount_labs") is True
    assert settings.live_research_ready_for("adzuna") is False

    disclosure = settings.public_outbound_disclosure()
    live_disc = disclosure["live_research"]
    assert isinstance(live_disc, dict)
    assert live_disc["default_live_provider"] == "adzuna"  # legacy default preserved
    providers = live_disc["providers"]
    assert isinstance(providers, dict)
    assert providers["adzuna"]["ready"] is False
    assert providers["headcount_labs"]["ready"] is True
    assert "jc_live_" not in str(disclosure)

    # Dispatch preserves Adzuna default for legacy live runs and dispatches Headcount Labs cleanly
    legacy_prov = build_jobs_provider("live_research", settings)
    assert legacy_prov.contract.provider_id == "adzuna"
    hcl_prov = build_jobs_provider("live_research", settings, live_provider="headcount_labs")
    assert hcl_prov.contract.provider_id == "headcount_labs"
    offline_prov = build_jobs_provider("offline_demo", settings, live_provider="headcount_labs")
    assert offline_prov.contract.provider_id == "offline_fixture"


@pytest.mark.asyncio
async def test_headcount_labs_normalization_dates_pay_and_cursor_pagination() -> None:
    seen_requests: list[httpx.Request] = []
    as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        assert request.url.path == "/v1/jobs"
        assert request.headers["Authorization"] == "Bearer jc_live_testkey123.secretpayload456789"
        cursor = request.url.params.get("cursor")
        if cursor is None:
            return httpx.Response(
                200,
                headers={
                    "RateLimit-Remaining": "58",
                    "RateLimit-Reset": "45",
                    "X-Data-Records-Charged": "3",
                    "X-Data-Records-Window": "month",
                    "X-Data-Records-Used": "120",
                    "X-Data-Records-Limit": "100000",
                    "X-Data-Records-Remaining": "99880",
                    "X-Data-Requests-Used": "4",
                    "X-Data-Requests-Limit": "1000",
                    "X-Data-Requests-Remaining": "996",
                },
                json={
                    "data": [
                        _hcl_job(
                            job_id="hcl-job-1",
                            title="Senior Software Engineer",
                            employer="Acme Cloud",
                            city="Austin",
                            region="TX",
                            country="US",
                            description="Build Python, TypeScript, AWS systems.",
                            source_posted_at="2026-12-08T10:00:00Z",
                            first_seen_at="2026-12-09T01:00:00Z",
                            updated_at="2026-12-12T05:00:00Z",
                            work_arrangement="hybrid",
                            money=[
                                {
                                    "kind": "range",
                                    "min_cents": 15000000,
                                    "max_cents": 18000000,
                                    "currency": "USD",
                                    "period": "year",
                                    "source_path": "postings[0].pay",
                                    "amount_status": {"min": "ok", "max": "ok"},
                                }
                            ],
                            supplemental_pay={
                                "state": "known",
                                "value": {"bonus": "$25,000 signing bonus"},
                            },
                            attribution={
                                "required": True,
                                "text": "Original listing via Greenhouse",
                                "link": "https://greenhouse.io/acme",
                            },
                        ),
                        # Missing original source_posted_at -> created_at MUST stay None (never first_seen_at!)
                        _hcl_job(
                            job_id="hcl-job-2",
                            title="Software Engineer",
                            employer="Beta Systems",
                            city="Austin",
                            region="TX",
                            country="US",
                            description="Develop Go and Kubernetes services.",
                            source_posted_at=None,
                            first_seen_at="2026-12-10T02:00:00Z",
                            updated_at="2026-12-11T04:00:00Z",
                            money=[],
                            # Legacy pay fallback with invalid supplemental_pay ignored
                            legacy_pay={
                                "state": "known",
                                "value": {
                                    "minimum": 65,
                                    "maximum": 75,
                                    "currency": "USD",
                                    "period": "hour",
                                },
                            },
                        ),
                        # Invalid amount_status must NOT produce pay bounds
                        _hcl_job(
                            job_id="hcl-job-3",
                            title="Platform Engineer",
                            employer=None,
                            city="Austin",
                            region="TX",
                            country="US",
                            description="Terraform and AWS reliability.",
                            source_posted_at="2026-12-05T08:00:00Z",
                            first_seen_at="2026-12-06T08:00:00Z",
                            updated_at="2026-12-07T08:00:00Z",
                            money=[
                                {
                                    "kind": "range",
                                    "min_cents": 999999,
                                    "max_cents": 1000000,
                                    "currency": "USD",
                                    "period": "year",
                                    "amount_status": {"min": "invalid", "max": "unknown_unit"},
                                }
                            ],
                        ),
                    ],
                    "next_cursor": "cursor_page_2_sig",
                    "snapshot_watermark": "2026-12-13T12:00:00Z",
                    "total": 4,
                },
            )
        assert cursor == "cursor_page_2_sig"
        return httpx.Response(
            200,
            headers={"X-Data-Records-Remaining": "99879", "X-Data-Requests-Remaining": "995"},
            json={
                "data": [
                    _hcl_job(
                        job_id="hcl-job-4",
                        title="Backend Software Engineer",
                        employer="Gamma Labs",
                        city="Austin",
                        region="TX",
                        country="US",
                        description="Python, FastAPI, PostgreSQL.",
                        source_posted_at="2026-12-11T15:00:00Z",
                        first_seen_at="2026-12-11T16:00:00Z",
                        updated_at="2026-12-12T10:00:00Z",
                        money=[
                            {
                                "kind": "average",
                                "amount_cents": 14500000,
                                "currency": "USD",
                                "period": "year",
                                "amount_status": {"amount": "ok"},
                            }
                        ],
                    )
                ],
                "next_cursor": None,
                "snapshot_watermark": "2026-12-13T12:00:00Z",
                "total": 4,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = HeadcountLabsJobsProvider(settings=_make_settings(), client=client)

        p1 = await provider.search_page(
            country="us",
            query="Software Engineer",
            location="Austin, Texas",
            max_days_old=30,
            page=1,
            page_size=50,
            query_fingerprint="fp-p1",
            as_of=as_of,
        )
        assert len(p1.raw_postings) == 3
        assert p1.has_more_pages is True
        assert p1.next_cursor == "cursor_page_2_sig"
        assert p1.snapshot_watermark == "2026-12-13T12:00:00Z"
        assert p1.quota_telemetry["records_remaining"] == 99880
        assert p1.quota_telemetry["requests_remaining"] == 996
        assert seen_requests[0].url.params["country"] == "US"
        assert seen_requests[0].url.params["city"] == "Austin"
        assert seen_requests[0].url.params["state"] == "TX"
        assert seen_requests[0].url.params["title"] == "Software Engineer"
        assert seen_requests[0].url.params["posted_since"] == "2026-11-13"
        assert seen_requests[0].url.params["currentness"] == "current"

        # Job 1: original publication date, separate first_seen/updated, PublicMoney annual range, attribution
        r1 = p1.raw_postings[0]
        assert r1.provider == "headcount_labs"
        assert r1.provider_id == "hcl-job-1"
        assert r1.created_at == datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)
        assert r1.first_seen_at == datetime(2026, 12, 9, 1, 0, 0, tzinfo=UTC)
        assert r1.updated_at == datetime(2026, 12, 12, 5, 0, 0, tzinfo=UTC)
        assert r1.salary_min == 150000.0
        assert r1.salary_max == 180000.0
        assert r1.currency == "USD"
        assert r1.pay_period == "annual"
        assert r1.salary_is_predicted is False
        assert r1.source_vendor == "greenhouse"
        assert r1.source_attribution_text == "Original listing via Greenhouse"

        # Job 2: missing source_posted_at stays None (NOT first_seen_at!), legacy pay hourly preserved
        r2 = p1.raw_postings[1]
        assert r2.created_at is None
        assert r2.first_seen_at == datetime(2026, 12, 10, 2, 0, 0, tzinfo=UTC)
        assert r2.salary_min == 65.0
        assert r2.salary_max == 75.0
        assert r2.pay_period == "hourly"

        # Job 3: non-ok amount_status dropped cleanly, source_omitted employer -> None
        r3 = p1.raw_postings[2]
        assert r3.company_display_name is None
        assert r3.salary_min is None and r3.salary_max is None

        # Page 2 using cursor
        p2 = await provider.search_page(
            country="us",
            query="Software Engineer",
            location="Austin, Texas",
            max_days_old=30,
            page=2,
            page_size=50,
            query_fingerprint="fp-p2",
            cursor=p1.next_cursor,
            as_of=as_of,
        )
        assert len(p2.raw_postings) == 1
        assert p2.has_more_pages is False
        assert p2.next_cursor is None
        assert p2.raw_postings[0].salary_min == 145000.0
        assert p2.raw_postings[0].salary_max == 145000.0

        # Calling page > 1 without cursor returns empty without issuing an extra HTTP call
        p3 = await provider.search_page(
            country="us",
            query="Software Engineer",
            location="Austin, Texas",
            max_days_old=30,
            page=3,
            page_size=50,
            query_fingerprint="fp-p3",
            cursor=None,
            as_of=as_of,
        )
        assert p3.raw_postings == []
        assert p3.has_more_pages is False
        assert len(seen_requests) == 2


@pytest.mark.asyncio
async def test_headcount_labs_auth_429_retry_and_quota_exhaustion() -> None:
    # 1. HTTP 401 -> immediate ProviderAuthError without retries or secret leak
    auth_calls = 0

    def auth_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal auth_calls
        auth_calls += 1
        return httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "Invalid"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(auth_handler)) as client:
        prov = HeadcountLabsJobsProvider(settings=_make_settings(), client=client)
        with pytest.raises(ProviderAuthError) as exc_info:
            await prov.search_page("us", "Software Engineer", "Austin", 30, 1, 10, "fp-auth")
        assert auth_calls == 1
        assert "jc_live_" not in str(exc_info.value)

    # 2. Transient 429 with short Retry-After -> retries and succeeds
    retry_calls = 0

    def retry_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal retry_calls
        retry_calls += 1
        if retry_calls == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "0.05", "RateLimit-Remaining": "0"},
                json={"error": {"code": "rate_limited", "message": "Slow down to 1 req/s"}},
            )
        return httpx.Response(200, json={"data": [], "next_cursor": None})

    async with httpx.AsyncClient(transport=httpx.MockTransport(retry_handler)) as client:
        prov = HeadcountLabsJobsProvider(settings=_make_settings(), client=client)
        res = await prov.search_page("us", "Software Engineer", "Austin", 30, 1, 10, "fp-retry")
        assert retry_calls == 2
        assert res.retries_used == 1

    # 3. Exhausted quota 429 (data_limit_exceeded / records_remaining=0) -> immediate ProviderQuotaExceededError
    quota_calls = 0

    def quota_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal quota_calls
        quota_calls += 1
        return httpx.Response(
            429,
            headers={
                "Retry-After": "3600",
                "X-Data-Records-Window": "month",
                "X-Data-Records-Used": "100000",
                "X-Data-Records-Limit": "100000",
                "X-Data-Records-Remaining": "0",
                "X-Data-Records-Reset": "2027-01-01T00:00:00Z",
            },
            json={
                "error": {
                    "code": "data_limit_exceeded",
                    "message": "Monthly free record limit reached.",
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(quota_handler)) as client:
        prov = HeadcountLabsJobsProvider(settings=_make_settings(), client=client)
        with pytest.raises(ProviderQuotaExceededError) as q_exc:
            await prov.search_page("us", "Software Engineer", "Austin", 30, 1, 10, "fp-quota")
        assert quota_calls == 1
        assert q_exc.value.retryable is False
        assert q_exc.value.quota_telemetry["records_remaining"] == 0


@pytest.mark.asyncio
async def test_pilot_cases_bengaluru_data_analyst_and_austin_swe_plus_mixed_source_guardrail() -> (
    None
):
    """End-to-end mocked Headcount Labs pilot cases for Bengaluru Data Analyst & Austin SWE."""
    as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)

    # --- Pilot 1: Bengaluru Data Analyst (sparse pay yield -> insufficient pay evidence behavior) ---
    blr_requests: list[httpx.Request] = []

    def blr_handler(request: httpx.Request) -> httpx.Response:
        blr_requests.append(request)
        items = []
        for idx in range(12):
            posted_dt = (as_of - timedelta(days=(idx % 20) + 1)).isoformat().replace("+00:00", "Z")
            first_seen_dt = (as_of - timedelta(days=idx % 10)).isoformat().replace("+00:00", "Z")
            # Only 2 postings have employer-published INR pay (<5 threshold -> salary band withheld!)
            money: list[dict[str, object]] = []
            if idx < 2:
                money = [
                    {
                        "kind": "range",
                        "min_cents": (1200000 + idx * 200000) * 100,
                        "max_cents": (1600000 + idx * 200000) * 100,
                        "currency": "INR",
                        "period": "year",
                        "amount_status": {"min": "ok", "max": "ok"},
                    }
                ]
            items.append(
                _hcl_job(
                    job_id=f"blr-da-{idx + 1:02d}",
                    title="Data Analyst" if idx % 2 == 0 else "Senior Data Analyst",
                    employer=f"BengaluruCo {idx + 1}",
                    city="Bengaluru" if idx % 2 == 0 else "Bangalore",
                    region="Karnataka",
                    country="IN",
                    description=(
                        f"Employer confidential JD #{idx + 1}: Analyze product metrics with SQL, "
                        "Python, Tableau, Power BI and Excel."
                    ),
                    source_posted_at=posted_dt if idx != 11 else None,
                    first_seen_at=first_seen_dt,
                    updated_at=first_seen_dt,
                    money=money,
                    source_vendor="lever",
                )
            )
        return httpx.Response(
            200,
            headers={
                "X-Data-Records-Window": "month",
                "X-Data-Records-Used": "12",
                "X-Data-Records-Limit": "100000",
                "X-Data-Records-Remaining": "99988",
            },
            json={"data": items, "next_cursor": None, "snapshot_watermark": "2026-12-13T12:00:00Z"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(blr_handler)) as blr_client:
        settings = _make_settings()
        provider = HeadcountLabsJobsProvider(settings=settings, client=blr_client)
        graph = build_scout_graph(checkpointer=MemorySaver())
        deps = GraphRuntimeDeps(
            provider=provider,
            model=ScriptedScoutModel(),
            settings=settings,
        )
        init_blr = make_initial_state(
            run_id="pilot_blr_hcl",
            profile_id="pilot",
            request_text="Data Analyst, Bangalore",
            mode="live_research",
            constraints={"live_provider": "headcount_labs"},
            as_of=as_of,
        )
        res_blr = await graph.ainvoke(
            init_blr, config={"configurable": {"thread_id": "thr_pilot_blr", "deps": deps}}
        )
        blr_brief = MarketBrief.model_validate(res_blr["brief"])

    assert blr_requests[0].url.params["country"] == "IN"
    assert blr_requests[0].url.params["city"] == "Bengaluru"
    assert blr_brief.metadata.provider_id == "headcount_labs"
    assert blr_brief.scope.source_name == "Headcount Labs Jobs API"
    assert blr_brief.metadata.provider_attribution == HEADCOUNT_LABS_ATTRIBUTION
    assert blr_brief.metadata.provider_attribution_url == HEADCOUNT_LABS_ATTRIBUTION_URL
    assert blr_brief.demand.relevant_count == 12
    # 11 of 12 have valid original source_posted_at (posting #12 had None and did NOT inherit first_seen_at!)
    assert blr_brief.demand.valid_date_denominator == 11
    # Sparse pay yield (2/12 comparable < 5) -> reuses insufficient-evidence withheld pay band!
    assert blr_brief.compensation.comparable_count == 2
    assert blr_brief.compensation.descriptive_only is True
    assert blr_brief.recommendations.salary_band.available is False
    assert blr_brief.run_notes.provider_quota_telemetry is not None
    assert blr_brief.run_notes.provider_quota_telemetry["records_remaining"] == 99988
    assert verify_brief_integrity(blr_brief).passed is True

    # Client handoff MUST omit employer-owned raw description text & internal quota telemetry, keep ODbL attribution!
    approved_blr = blr_brief.model_copy(
        update={"metadata": blr_brief.metadata.model_copy(update={"approval_status": "approved"})}
    )
    preview = build_export_preview(approved_blr, audience="client_handoff")
    assert preview.allowed is True
    assert HEADCOUNT_LABS_ATTRIBUTION in preview.attribution
    handoff = project_brief_for_audience(approved_blr, audience="client_handoff")
    assert handoff.run_notes.provider_quota_telemetry is None
    assert all(p.snippet_excerpt is None for p in handoff.evidence.postings.values())
    handoff_md = render_brief_markdown(approved_blr, audience="client_handoff")
    assert "Employer confidential JD" not in handoff_md
    assert HEADCOUNT_LABS_ATTRIBUTION in handoff_md

    # --- Pilot 2: Austin Software Engineer (2-page cursor pagination + employer pay + mixed-source compare) ---
    aus_requests: list[httpx.Request] = []

    def aus_handler(request: httpx.Request) -> httpx.Response:
        aus_requests.append(request)
        cursor = request.url.params.get("cursor")
        start_idx = 0 if cursor is None else 8
        items = []
        for idx in range(start_idx, start_idx + 8):
            posted_dt = (as_of - timedelta(days=(idx % 18) + 1)).isoformat().replace("+00:00", "Z")
            first_seen_dt = (as_of - timedelta(days=idx % 6)).isoformat().replace("+00:00", "Z")
            if idx < 10:
                lo_usd = 130_000 + (idx % 5) * 10_000
                hi_usd = lo_usd + 25_000
                money = [
                    {
                        "kind": "range",
                        "min_cents": lo_usd * 100,
                        "max_cents": hi_usd * 100,
                        "currency": "USD",
                        "period": "year",
                        "amount_status": {"min": "ok", "max": "ok"},
                    }
                ]
            elif idx < 12:
                # Employer-published full-time hourly USD -> annualized x2,080
                money = [
                    {
                        "kind": "range",
                        "min_cents": 6500,
                        "max_cents": 7500,
                        "currency": "USD",
                        "period": "hour",
                        "amount_status": {"min": "ok", "max": "ok"},
                    }
                ]
            else:
                money = []
            items.append(
                _hcl_job(
                    job_id=f"aus-swe-{idx + 1:02d}",
                    title="Software Engineer" if idx % 2 == 0 else "Senior Software Engineer",
                    employer=f"AustinTech {idx + 1}",
                    city="Austin",
                    region="TX",
                    country="US",
                    description=(
                        "Build scalable backend services in Austin, TX using Python, TypeScript, "
                        "React, PostgreSQL and AWS."
                    ),
                    source_posted_at=posted_dt,
                    first_seen_at=first_seen_dt,
                    updated_at=first_seen_dt,
                    money=money,
                    supplemental_pay={"state": "known", "value": {"equity": "$50,000 RSU"}},
                    source_vendor="greenhouse",
                )
            )
        return httpx.Response(
            200,
            headers={"X-Data-Records-Remaining": "99970", "X-Data-Requests-Remaining": "990"},
            json={
                "data": items,
                "next_cursor": "aus_cursor_p2" if cursor is None else None,
                "snapshot_watermark": "2026-12-13T12:00:00Z",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(aus_handler)) as aus_client:
        settings = _make_settings()
        provider = HeadcountLabsJobsProvider(settings=settings, client=aus_client)
        graph = build_scout_graph(checkpointer=MemorySaver())
        deps = GraphRuntimeDeps(
            provider=provider,
            model=ScriptedScoutModel(),
            settings=settings,
        )
        init_aus = make_initial_state(
            run_id="pilot_aus_hcl",
            profile_id="pilot",
            request_text="Software Engineer, Austin, Texas",
            mode="live_research",
            constraints={"live_provider": "headcount_labs", "max_pages_per_round": 2},
            as_of=as_of,
        )
        res_aus = await graph.ainvoke(
            init_aus, config={"configurable": {"thread_id": "thr_pilot_aus", "deps": deps}}
        )
        aus_brief = MarketBrief.model_validate(res_aus["brief"])

    # Verify cursor pagination actually chained page 1 -> page 2!
    assert len(aus_requests) >= 2
    assert aus_requests[0].url.params.get("cursor") is None
    assert aus_requests[1].url.params.get("cursor") == "aus_cursor_p2"
    assert aus_brief.demand.relevant_count == 16
    assert aus_brief.compensation.comparable_count == 12
    assert aus_brief.recommendations.salary_band.available is True
    assert any(
        a.get("cursor_used") == "aus_cursor_p2" and a.get("provider") == "headcount_labs"
        for a in aus_brief.run_notes.search_attempts
    )
    assert verify_brief_integrity(aus_brief).passed is True

    # Mixed-source comparison guardrail: Headcount Labs vs Adzuna MUST suppress numeric deltas!
    adzuna_twin = aus_brief.model_copy(
        update={
            "metadata": aus_brief.metadata.model_copy(update={"provider_id": "adzuna"}),
            "scope": aus_brief.scope.model_copy(update={"source_name": "Adzuna Jobs API"}),
        }
    )
    cmp = compare_brief_revisions(adzuna_twin, aus_brief)
    assert any("Different job sources" in w for w in cmp.compatibility_warnings)
    assert all(m.comparable is False and m.delta_display is None for m in cmp.metrics)


@pytest.mark.asyncio
async def test_headcount_labs_partial_quota_exhaustion_preserves_page1_without_switching() -> None:
    """Page 1 succeeds, page 2 hits monthly record quota -> status='partial', no silent switch."""
    as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    call_num = 0

    def partial_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_num
        call_num += 1
        if call_num == 1:
            items = [
                _hcl_job(
                    job_id=f"part-{i}",
                    title="Software Engineer",
                    employer=f"PartCo {i}",
                    city="Austin",
                    region="TX",
                    country="US",
                    description="Python, AWS, SQL backend services.",
                    source_posted_at=(as_of - timedelta(days=3)).isoformat().replace("+00:00", "Z"),
                    first_seen_at=(as_of - timedelta(days=2)).isoformat().replace("+00:00", "Z"),
                    updated_at=(as_of - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
                )
                for i in range(6)
            ]
            return httpx.Response(
                200,
                headers={"X-Data-Records-Remaining": "6"},
                json={"data": items, "next_cursor": "part_cursor_2"},
            )
        return httpx.Response(
            429,
            headers={"X-Data-Records-Remaining": "0", "Retry-After": "86400"},
            json={"error": {"code": "data_limit_exceeded", "message": "Monthly quota reached"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(partial_handler)) as client:
        settings = _make_settings()
        provider = HeadcountLabsJobsProvider(settings=settings, client=client)
        graph = build_scout_graph(checkpointer=MemorySaver())
        deps = GraphRuntimeDeps(provider=provider, model=ScriptedScoutModel(), settings=settings)
        init = make_initial_state(
            run_id="partial_quota_run",
            profile_id="pilot",
            request_text="Software Engineer, Austin, Texas",
            mode="live_research",
            constraints={"live_provider": "headcount_labs"},
            as_of=as_of,
        )
        res = await graph.ainvoke(
            init, config={"configurable": {"thread_id": "thr_partial_quota", "deps": deps}}
        )
        brief = MarketBrief.model_validate(res["brief"])

    assert call_num == 2
    assert brief.status == "partial"
    assert brief.demand.relevant_count == 6
    assert brief.run_notes.partial_search is True
    assert any("quota was exhausted" in w for w in brief.run_notes.warnings)
