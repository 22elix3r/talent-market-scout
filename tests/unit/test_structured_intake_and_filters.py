"""Unit tests for structured Role/Location inputs, comma preservation, custom lookback, and local keyword filters."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from scout.analysis.composer import compose_market_brief
from scout.analysis.metrics import compute_market_analysis
from scout.analysis.normalize import normalize_and_deduplicate
from scout.contracts.api import CreateRunRequest, DuplicateRunRequest
from scout.contracts.graph_io import ExtractionRow, SearchPlan, SkillSpan
from scout.contracts.provider import RawPosting
from scout.providers.adzuna import AdzunaJobsProvider
from scout.providers.fixtures import FIXTURE_CONTRACT
from scout.providers.headcount_labs import HeadcountLabsJobsProvider
from scout.providers.llm import ScriptedScoutModel
from scout.settings import Settings


def test_create_run_request_preserves_commas_in_structured_role_and_location() -> None:
    req = CreateRunRequest(
        role="VP, Engineering",
        location="Austin, TX",
        market_country="us",
        lookback_days=21,
        include_keywords=["Python", "python", " Distributed Systems "],
        exclude_keywords=["Intern", "Sales", "intern"],
    )
    assert req.role == "VP, Engineering"
    assert req.location == "Austin, TX"
    assert req.request_text == "VP, Engineering — Austin, TX"
    assert req.market_country == "us"
    assert req.lookback_days == 21
    assert req.include_keywords == ["Python", "Distributed Systems"]
    assert req.exclude_keywords == ["Intern", "Sales"]


def test_create_run_request_keeps_legacy_request_text_and_validates_lookback_range() -> None:
    legacy = CreateRunRequest(request_text="Data Analyst, Bangalore")
    assert legacy.request_text == "Data Analyst, Bangalore"
    assert legacy.role is None
    assert legacy.location is None

    with pytest.raises(ValidationError):
        CreateRunRequest(role="Data Analyst", location="Bangalore", lookback_days=0)

    with pytest.raises(ValidationError):
        CreateRunRequest(role="Data Analyst", location="Bangalore", lookback_days=61)

    with pytest.raises(ValidationError):
        CreateRunRequest()  # neither request_text nor role+location

    dup = DuplicateRunRequest(
        role="Staff Engineer, Platform",
        location="Toronto, ON, Canada",
        market_country="ca",
        include_keywords=["Go", "Kubernetes"],
        exclude_keywords=["Contract"],
    )
    assert dup.role == "Staff Engineer, Platform"
    assert dup.location == "Toronto, ON, Canada"
    assert dup.market_country == "ca"


@pytest.mark.asyncio
async def test_scripted_model_preserves_internal_commas_and_disambiguates_markets() -> None:
    model = ScriptedScoutModel()

    # Commas inside title and location are NEVER split ambiguously
    dec_commas, _ = await model.interpret_request(
        request_text="VP, Engineering — Austin, TX",
        constraints={"role": "VP, Engineering", "location": "Austin, TX"},
        qa_history=[],
        clarification_round=0,
    )
    assert dec_commas.status == "clear"
    assert dec_commas.normalized_role == "VP, Engineering"
    assert dec_commas.location is not None
    assert dec_commas.location.country_code == "us"
    assert dec_commas.currency == "USD"

    # Market disambiguation: "London" with explicit market_country="ca" resolves to Canada (CAD)
    dec_ca, _ = await model.interpret_request(
        request_text="Data Analyst — London",
        constraints={"role": "Data Analyst", "location": "London", "market_country": "ca"},
        qa_history=[],
        clarification_round=0,
    )
    assert dec_ca.status == "clear"
    assert dec_ca.location is not None
    assert dec_ca.location.country_code == "ca"
    assert dec_ca.currency == "CAD"

    # Ambiguous structured Engineer / Texas STILL triggers clarification pause cleanly
    dec_amb, _ = await model.interpret_request(
        request_text="Engineer — Texas",
        constraints={"role": "Engineer", "location": "Texas"},
        qa_history=[],
        clarification_round=0,
    )
    assert dec_amb.status == "needs_clarification"
    field_names = {q.field_name for q in dec_amb.questions}
    assert {"role_discipline", "location_scope"} <= field_names


def test_local_keyword_filters_enforce_include_and_exclude_deterministically() -> None:
    now = datetime.now(UTC)
    plan = SearchPlan(
        primary_query="Data Analyst",
        title_variants=["Data Analyst"],
        country_code="in",
        location_display="Bengaluru, India",
        location_query="Bengaluru",
        lookback_days=30,
        currency="INR",
        include_keywords=["Python", "SQL"],
        exclude_keywords=["Intern", "Sales"],
    )

    def _raw(pid: str, title: str, snippet: str, pay: float = 1500000.0) -> RawPosting:
        return RawPosting(
            provider="offline_fixture",
            provider_id=pid,
            title=title,
            company_display_name="Acme Analytics",
            location_display_name="Bengaluru, Karnataka, India",
            location_area=["India", "Karnataka", "Bengaluru"],
            created_at=now - timedelta(days=3),
            description_snippet=snippet,
            salary_min=pay,
            salary_max=pay + 200000.0,
            currency="INR",
            salary_is_predicted=False,
        )

    raw_rows = [
        _raw("p1", "Data Analyst", "Requires Python, SQL, and Tableau dashboards."),
        _raw("p2", "Data Analyst Intern", "Requires Python and SQL for analytics team."),
        _raw("p3", "Data Analyst", "Requires Excel and Power BI only."),
        _raw("p4", "Data Analyst (Sales Ops)", "Python and SQL supporting sales pipeline."),
    ]

    merged, new_ids, invalid_cnt, dup_cnt, dup_records = normalize_and_deduplicate(
        raw_postings=raw_rows,
        existing_postings={},
        plan=plan,
        as_of=now,
        effective_lookback_days=30,
        query_round=1,
    )
    assert invalid_cnt == 0
    assert dup_cnt == 0

    by_provider_id = {p.provider_id: p for p in merged.values()}
    assert by_provider_id["p1"].hard_filter_status == "candidate"
    assert by_provider_id["p1"].posting_id in new_ids
    assert by_provider_id["p2"].hard_filter_status == "excluded"
    assert by_provider_id["p2"].hard_filter_reason == "excluded_keyword:Intern"
    assert by_provider_id["p3"].hard_filter_status == "excluded"
    assert by_provider_id["p3"].hard_filter_reason == "missing_include_keyword"
    assert by_provider_id["p4"].hard_filter_status == "excluded"
    assert by_provider_id["p4"].hard_filter_reason == "excluded_keyword:Sales"

    p1_id = by_provider_id["p1"].posting_id
    extractions = {
        p1_id: ExtractionRow(
            posting_id=p1_id,
            relevance="relevant",
            relevance_reason="Matches Data Analyst role and Bengaluru scope.",
            skills=[
                SkillSpan(
                    raw_mention="Python",
                    quoted_span="Python",
                    canonical_skill="Python",
                    verified_in_source=True,
                ),
                SkillSpan(
                    raw_mention="SQL",
                    quoted_span="SQL",
                    canonical_skill="SQL",
                    verified_in_source=True,
                ),
            ],
        )
    }

    analysis = compute_market_analysis(
        postings=merged,
        duplicate_records=dup_records,
        extractions=extractions,
        plan=plan,
        as_of=now,
        raw_rows_fetched=4,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        qa_history=[],
        expansions_performed=[],
        pages_fetched=1,
        failed_pages=0,
        truncated_retrieval=False,
        assumptions=[],
        warnings=[],
        method_version="1.0.0",
    )
    assert analysis.demand.relevant_count == 1
    assert analysis.run_notes.exclusion_breakdown.get("excluded_keyword") == 2
    assert analysis.run_notes.exclusion_breakdown.get("missing_include_keyword") == 1

    brief = compose_market_brief(
        analysis=analysis,
        plan=plan,
        original_request="Data Analyst — Bengaluru, India",
        requested_role="Data Analyst",
        requested_location="Bengaluru, India",
        market_country_hint="in",
        currency_source="market_default",
        run_id="run_kw_test",
        revision_number=1,
        parent_revision_number=None,
        mode="offline_demo",
        model_id="scripted_offline_v1",
        provider_contract=FIXTURE_CONTRACT,
        as_of=now,
        lookback_days_requested=30,
        lookback_days_effective=30,
        posting_hashes=[p.content_hash for p in merged.values()],
    )
    assert brief.scope.market_country_hint == "in"
    assert brief.scope.include_keywords == ["Python", "SQL"]
    assert brief.scope.exclude_keywords == ["Intern", "Sales"]
    assert brief.run_notes.exclusion_breakdown["excluded_keyword"] == 2
    assert brief.run_notes.exclusion_breakdown["missing_include_keyword"] == 1
    p2_ev = brief.evidence.postings[by_provider_id["p2"].posting_id]
    p3_ev = brief.evidence.postings[by_provider_id["p3"].posting_id]
    assert "local keyword filter" in p2_ev.inclusion_reason.lower()
    assert "intern" in p2_ev.inclusion_reason.lower()
    assert "local keyword filter" in p3_ev.inclusion_reason.lower()


@pytest.mark.asyncio
async def test_both_providers_map_custom_lookback_and_structured_queries() -> None:
    """Verify both Adzuna and Headcount Labs HTTP request mappings conserve custom lookback & location."""
    adzuna_requests: list[httpx.Request] = []

    def _adzuna_handler(request: httpx.Request) -> httpx.Response:
        adzuna_requests.append(request)
        return httpx.Response(200, json={"count": 0, "results": []})

    hcl_requests: list[httpx.Request] = []

    def _hcl_handler(request: httpx.Request) -> httpx.Response:
        hcl_requests.append(request)
        return httpx.Response(200, json={"data": [], "pagination": {"next_cursor": None}})

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        scout_allow_live_research=True,
        adzuna_app_id=SecretStr("test_app"),
        adzuna_app_key=SecretStr("test_key"),
        headcount_labs_api_key=SecretStr("hcl_test_key"),
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_adzuna_handler)) as adz_client:
        adz = AdzunaJobsProvider(settings=settings, client=adz_client)
        await adz.search_page(
            country="us",
            query="VP, Engineering",
            location="Austin, TX",
            max_days_old=14,
            page=1,
            page_size=25,
            query_fingerprint="fp-adz-1",
        )

    assert len(adzuna_requests) == 1
    adz_url = adzuna_requests[0].url
    assert "/v1/api/jobs/us/search/1" in adz_url.path
    assert adz_url.params["what"] == "VP, Engineering"
    assert adz_url.params["where"] == "Austin, TX"
    assert adz_url.params["max_days_old"] == "14"

    async with httpx.AsyncClient(transport=httpx.MockTransport(_hcl_handler)) as hcl_client:
        hcl = HeadcountLabsJobsProvider(settings=settings, client=hcl_client)
        await hcl.search_page(
            country="us",
            query="VP, Engineering",
            location="Austin, TX",
            max_days_old=14,
            page=1,
            page_size=25,
            query_fingerprint="fp-hcl-1",
        )

    assert len(hcl_requests) == 1
    hcl_url = hcl_requests[0].url
    assert hcl_url.path.endswith("/v1/jobs")
    assert hcl_url.params["country"] == "US"
    assert hcl_url.params["title"] == "VP, Engineering"
    assert hcl_url.params["city"] == "Austin"
    assert hcl_url.params["state"] == "TX"
    assert "posted_since" in hcl_url.params
    assert json.dumps(dict(hcl_url.params))  # valid serializable query params
