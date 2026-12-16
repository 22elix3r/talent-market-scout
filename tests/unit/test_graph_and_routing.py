"""Unit tests for LangGraph state, routing, interrupts, tool validation, retries & Adzuna adapter."""

from __future__ import annotations

import httpx
import pytest
import respx
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import SearchPlan
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.routing import (
    route_after_interpret,
    route_after_merge,
    route_after_plan,
)
from scout.graph.state import GraphRuntimeDeps, merge_analyses_reducer, pack_analysis_batches
from scout.providers.adzuna import AdzunaJobsProvider
from scout.providers.base import (
    CircuitBreaker,
    ProviderAuthError,
    ProviderCircuitOpenError,
    ProviderOutageError,
    ProviderRateLimitError,
)
from scout.providers.fixtures import FixtureJobsProvider
from scout.providers.llm import ScriptedScoutModel
from scout.providers.tools import validate_tool_call_against_plan
from scout.settings import Settings


def _deps(model: ScriptedScoutModel | None = None, sequential: bool = False) -> GraphRuntimeDeps:
    return GraphRuntimeDeps(
        provider=FixtureJobsProvider(),
        model=model or ScriptedScoutModel(),
        settings=Settings(scout_sequential_analysis=sequential),
        sequential_analysis=sequential,
    )


@pytest.mark.asyncio
async def test_clear_journey_data_analyst_bangalore() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    st = make_initial_state(
        run_id="ut_clear",
        profile_id="prof_1",
        request_text="Data Analyst, Bangalore",
    )
    res = await graph.ainvoke(st, config={"configurable": {"thread_id": "ut_t1", "deps": _deps()}})
    assert "__interrupt__" not in res
    assert "clarify_interrupt" not in res["node_trace"]
    assert "interpret_request" in res["node_trace"]
    assert "select_search" in res["node_trace"]
    assert "execute_search" in res["node_trace"]
    assert "render_outputs" in res["node_trace"]

    brief = MarketBrief.model_validate(res["brief"])
    assert brief.scope.requested_location == "Bangalore"
    assert brief.scope.normalized_location == "Bengaluru, India"
    assert brief.scope.currency == "INR"
    assert brief.demand.relevant_count == 44
    assert brief.run_notes.qa_history == []
    # Prompt injection ad (99999999) must NEVER corrupt salary median
    assert brief.compensation.median is not None
    assert brief.compensation.median < 5_000_000
    assert brief.run_notes.duplicate_rows_collapsed >= 2


@pytest.mark.asyncio
async def test_ambiguous_journey_engineer_texas_pause_and_resume() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = _deps()
    st = make_initial_state(
        run_id="ut_amb",
        profile_id="prof_1",
        request_text="Engineer, Texas",
    )
    cfg = {"configurable": {"thread_id": "ut_t_amb", "deps": deps}}

    paused = await graph.ainvoke(st, config=cfg)
    assert "__interrupt__" in paused
    assert paused["pending_interrupt_kind"] == "clarification"
    # Zero jobs calls before clarification!
    assert paused["pages_fetched"] == 0
    assert len(paused["search_log"]) == 0
    assert len(paused["questions"]) == 2

    resumed = await graph.ainvoke(
        Command(
            resume={
                "answers": {
                    "role_discipline": "Software engineering",
                    "location_scope": "Austin",
                }
            }
        ),
        config=cfg,
    )
    assert "__interrupt__" not in resumed
    brief = MarketBrief.model_validate(resumed["brief"])
    assert brief.scope.effective_role == "Software Engineer"
    assert brief.scope.normalized_location == "Austin, Texas, US"
    assert brief.scope.currency == "USD"
    assert len(brief.run_notes.qa_history) == 2
    assert brief.demand.relevant_count == 46
    # Non-software engineers on page 1 excluded & stopped cleanly once target (40) met!
    assert brief.run_notes.excluded_count >= 2
    assert brief.run_notes.pages_fetched == 1


@pytest.mark.asyncio
async def test_vague_answer_followup_and_still_ambiguous_block() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = _deps()
    st = make_initial_state(run_id="ut_vague", profile_id="prof_1", request_text="Engineer, Texas")
    cfg = {"configurable": {"thread_id": "ut_t_vague", "deps": deps}}

    p1 = await graph.ainvoke(st, config=cfg)
    assert "__interrupt__" in p1

    # First vague answer -> narrower follow-up question (never guesses discipline!)
    p2 = await graph.ainvoke(
        Command(resume={"answers": {"role_discipline": "whatever", "location_scope": "Austin"}}),
        config=cfg,
    )
    assert "__interrupt__" in p2
    assert p2["pages_fetched"] == 0

    # Second vague answer -> returns editable blocked_request cleanly without guessing!
    final = await graph.ainvoke(
        Command(resume={"answers": {"role_discipline_followup": "idk"}}),
        config=cfg,
    )
    assert final["outcome"] == "blocked_request"
    assert final["pages_fetched"] == 0
    assert final["brief"] is None


@pytest.mark.asyncio
async def test_plan_review_interrupt_edit_and_cancel() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = _deps()

    # 1. Edit location & lookback during plan review
    st = make_initial_state(
        run_id="ut_rev1",
        profile_id="prof_1",
        request_text="Data Analyst, Bangalore",
        review_plan_before_search=True,
    )
    cfg = {"configurable": {"thread_id": "ut_t_rev1", "deps": deps}}
    paused = await graph.ainvoke(st, config=cfg)
    assert "__interrupt__" in paused
    assert paused["pending_interrupt_kind"] == "plan_review"
    assert paused["pages_fetched"] == 0

    resumed = await graph.ainvoke(
        Command(
            resume={
                "plan_edit": {
                    "action": "edit_and_approve",
                    "primary_query": "Software Engineer",
                    "title_variants": ["Software Engineer", "Backend Software Engineer"],
                    "location_display": "Austin, Texas",
                    "lookback_days": 14,
                    "lock_lookback": True,
                }
            }
        ),
        config=cfg,
    )
    brief = MarketBrief.model_validate(resumed["brief"])
    assert brief.scope.normalized_location == "Austin, Texas, US"
    assert brief.scope.currency == "USD"
    assert brief.scope.lookback_days_effective == 14
    assert any("Changed location" in e for e in brief.run_notes.approved_plan_edits)

    # 2. Cancel during plan review
    st2 = make_initial_state(
        run_id="ut_rev2",
        profile_id="prof_1",
        request_text="Data Analyst, Bangalore",
        review_plan_before_search=True,
    )
    cfg2 = {"configurable": {"thread_id": "ut_t_rev2", "deps": deps}}
    paused2 = await graph.ainvoke(st2, config=cfg2)
    assert "__interrupt__" in paused2
    cancelled = await graph.ainvoke(
        Command(resume={"plan_edit": {"action": "cancel"}}), config=cfg2
    )
    assert cancelled["outcome"] == "cancelled"
    assert cancelled["pages_fetched"] == 0


@pytest.mark.asyncio
async def test_bounded_expansions_0_1_and_2_and_low_yield_50_raw_6_relevant() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = _deps()

    # 0 expansions: clear Bangalore meets target 40 in initial round
    r0 = await graph.ainvoke(
        make_initial_state(run_id="e0", profile_id="p", request_text="Data Analyst, Bangalore"),
        config={"configurable": {"thread_id": "t_e0", "deps": deps}},
    )
    assert r0["expansions"] == 0

    # 2 expansions max: sparse Quantum Compiler Engineer in Boise (only 3 base + 3 at 60d -> still < 40)
    r2 = await graph.ainvoke(
        make_initial_state(
            run_id="e2",
            profile_id="p",
            request_text="Quantum Compiler Engineer, Boise",
        ),
        config={"configurable": {"thread_id": "t_e2", "deps": deps}},
    )
    assert r2["expansions"] == 2
    b2 = MarketBrief.model_validate(r2["brief"])
    assert b2.run_notes.expansion_count == 2
    assert b2.scope.lookback_days_effective == 60

    # 1 expansion max when max_expansions=1 (or locked lookback with 1 synonym)
    r1 = await graph.ainvoke(
        make_initial_state(
            run_id="e1",
            profile_id="p",
            request_text="Quantum Compiler Engineer, Boise",
            constraints={"lookback_days": 30},  # locks lookback -> only 1 title synonym expansion!
        ),
        config={"configurable": {"thread_id": "t_e1", "deps": deps}},
    )
    assert r1["expansions"] == 1

    # Low-yield 50 raw matches with only 6 relevant -> MUST analyze before count check and broaden!
    r_ly = await graph.ainvoke(
        make_initial_state(
            run_id="ly",
            profile_id="p",
            request_text="Low Yield Software Engineer, Austin",
        ),
        config={"configurable": {"thread_id": "t_ly", "deps": deps}},
    )
    assert r_ly["raw_rows_fetched"] >= 50
    assert r_ly["relevant_count"] == 6
    assert r_ly["expansions"] >= 1
    assert "broaden_scope" in r_ly["node_trace"]


@pytest.mark.asyncio
async def test_tool_call_validation_corrective_turn_and_failure() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())

    # 1. Invalid tool call once -> server rejects -> model corrects on turn 2 -> succeeds!
    deps_recover = _deps(model=ScriptedScoutModel(inject_invalid_tool_once=True))
    res_ok = await graph.ainvoke(
        make_initial_state(run_id="tc_ok", profile_id="p", request_text="Data Analyst, Bangalore"),
        config={"configurable": {"thread_id": "t_tc_ok", "deps": deps_recover}},
    )
    assert MarketBrief.model_validate(res_ok["brief"]).demand.relevant_count == 44

    # 2. Always invalid out-of-scope tool call -> fails planning cleanly, zero provider calls!
    deps_fail = _deps(model=ScriptedScoutModel(inject_always_invalid_tool=True))
    res_fail = await graph.ainvoke(
        make_initial_state(
            run_id="tc_fail", profile_id="p", request_text="Data Analyst, Bangalore"
        ),
        config={"configurable": {"thread_id": "t_tc_fail", "deps": deps_fail}},
    )
    assert res_fail["outcome"] == "failed"
    assert res_fail["pages_fetched"] == 0
    assert res_fail["brief"] is None


@pytest.mark.asyncio
async def test_missing_batch_id_retry_and_bad_brief_draft_fallback() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = _deps(
        model=ScriptedScoutModel(
            inject_missing_batch_id_once=True,
            inject_bad_brief_draft=True,
        )
    )
    res = await graph.ainvoke(
        make_initial_state(
            run_id="repair_1", profile_id="p", request_text="Data Analyst, Bangalore"
        ),
        config={"configurable": {"thread_id": "t_repair_1", "deps": deps}},
    )
    brief = MarketBrief.model_validate(res["brief"])
    # Missing ID was retried and recovered -> zero unprocessed rows!
    assert brief.run_notes.unprocessed_count == 0
    # Fabricated BriefDraft was rejected -> clean deterministic summary rendered!
    assert "{nonexistent.fact}" not in brief.summary


@pytest.mark.asyncio
async def test_provider_errors_distinguished_from_empty_search() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = _deps()

    # 1. Zero-result legitimate search -> insufficient_evidence brief
    r_empty = await graph.ainvoke(
        make_initial_state(
            run_id="empty_1",
            profile_id="p",
            request_text="Zero Results Underwater Basket Engineer, Austin",
        ),
        config={"configurable": {"thread_id": "t_empty", "deps": deps}},
    )
    b_empty = MarketBrief.model_validate(r_empty["brief"])
    assert b_empty.status == "insufficient_evidence"
    assert b_empty.demand.relevant_count == 0
    assert b_empty.hiring_outlook.label == "Competitive"
    assert b_empty.hiring_outlook.is_planning_default is True
    assert b_empty.hiring_outlook.suppressed_in_client_view is True
    assert b_empty.recommendations.salary_band.available is False

    # 2. Total outage -> retryable_error (NEVER a zero-demand brief!)
    r_outage = await graph.ainvoke(
        make_initial_state(
            run_id="out_1", profile_id="p", request_text="__simulate_outage__ Engineer, Austin"
        ),
        config={"configurable": {"thread_id": "t_outage", "deps": deps}},
    )
    assert r_outage["outcome"] == "retryable_error"
    assert r_outage["brief"] is None

    # 3. 429 rate limit -> retryable_error
    r_429 = await graph.ainvoke(
        make_initial_state(
            run_id="rl_1", profile_id="p", request_text="__simulate_429__ Analyst, Bangalore"
        ),
        config={"configurable": {"thread_id": "t_429", "deps": deps}},
    )
    assert r_429["outcome"] == "retryable_error"

    # 4. 401 auth failure -> non-retryable failed
    r_auth = await graph.ainvoke(
        make_initial_state(
            run_id="auth_1",
            profile_id="p",
            request_text="__simulate_auth_error__ Analyst, Bangalore",
        ),
        config={"configurable": {"thread_id": "t_auth", "deps": deps}},
    )
    assert r_auth["outcome"] == "failed"


def test_routing_edges_and_reducers_directly() -> None:
    assert route_after_interpret({"intent": {"status": "clear"}}) == "draft_plan"
    assert (
        route_after_interpret({"intent": {"status": "needs_clarification"}}) == "clarify_interrupt"
    )
    assert route_after_interpret({"intent": {"status": "blocked_unsupported"}}) == "blocked_return"
    assert route_after_plan({"request": {"review_plan_before_search": True}}) == "review_interrupt"
    assert route_after_plan({"request": {"review_plan_before_search": False}}) == "select_search"
    assert route_after_merge({"pages_fetched": 0, "failed_pages": 1}) == "finalize_non_brief"

    # Keyed reducer: idempotent on identical replay, raises on conflicting duplicate
    base = {"p1": {"posting_id": "p1", "relevance": "relevant", "extraction_status": "ok"}}
    assert merge_analyses_reducer(base, base) == base
    with pytest.raises(ValueError, match="Conflicting duplicate"):
        merge_analyses_reducer(
            base,
            {"p1": {"posting_id": "p1", "relevance": "excluded", "extraction_status": "ok"}},
        )

    # Tool validator rejects invented tool, out-of-scope country, duplicate fingerprint
    plan = SearchPlan(
        primary_query="Data Analyst",
        title_variants=["Data Analyst"],
        country_code="in",
        location_display="Bengaluru, India",
        location_query="Bengaluru",
        lookback_days=30,
        currency="INR",
    )
    _, err_tool = validate_tool_call_against_plan(
        "web_scrape", {}, plan, ["Data Analyst"], 30, set(), 0, 6
    )
    assert err_tool and "Invented" in err_tool
    _, err_country = validate_tool_call_against_plan(
        "search_jobs",
        {
            "country": "us",
            "query": "Data Analyst",
            "location": "Bengaluru",
            "max_days_old": 30,
            "page": 1,
            "page_size": 50,
        },
        plan,
        ["Data Analyst"],
        30,
        set(),
        0,
        6,
    )
    assert err_country and "Out-of-scope country" in err_country


def test_token_budget_batch_splitter() -> None:
    from scout.contracts.provider import NormalizedPosting

    # Long snippets force early split well below max_batch_size=25
    posts = {
        f"p{i}": NormalizedPosting(
            posting_id=f"p{i}",
            provider="f",
            provider_id=f"p{i}",
            title_raw="Software Engineer",
            title_normalized="software engineer",
            country_code="us",
            snippet_sanitized="x" * 1200,
        )
        for i in range(15)
    }
    batches = pack_analysis_batches(list(posts.keys()), posts, max_batch_size=25, token_budget=5000)
    assert len(batches) > 1
    assert sum(len(b) for b in batches) == 15


@pytest.mark.asyncio
async def test_adzuna_adapter_contract_quarantine_and_errors() -> None:
    settings = Settings(
        adzuna_app_id="test_app_id_secret",
        adzuna_app_key="test_app_key_secret",
        scout_http_max_transient_retries=1,
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
            return_value=httpx.Response(
                200,
                json={
                    "count": 2,
                    "results": [
                        {
                            "id": "adz-1",
                            "title": "Data Analyst",
                            "description": "SQL and Python",
                            "company": {"display_name": "Razorpay"},
                            "location": {
                                "display_name": "Bengaluru",
                                "area": ["India", "Karnataka"],
                            },
                            "created": "2026-12-10T10:00:00Z",
                            "redirect_url": "https://www.adzuna.in/land/ad/adz-1",
                            "salary_min": 1200000,
                            "salary_max": 1600000,
                            "salary_is_predicted": "0",
                            "unexpected_drift_field": "quarantine_me",
                        },
                        {"id": "", "title": ""},  # invalid row counted cleanly
                    ],
                },
            )
        )
        provider = AdzunaJobsProvider(settings=settings)
        page = await provider.search_page("in", "Data Analyst", "Bengaluru", 30, 1, 50, "fp1")
        assert len(page.raw_postings) == 1
        assert page.invalid_row_count == 1
        assert "unexpected_drift_field" in page.quarantined_fields

        # 401 fails immediately without retries
        mock.get("https://api.adzuna.com/v1/api/jobs/us/search/1").mock(
            return_value=httpx.Response(401, json={"error": "unauthorized"})
        )
        with pytest.raises(ProviderAuthError):
            await provider.search_page("us", "Software Engineer", "Austin", 30, 1, 50, "fp2")

        # 429 raises ProviderRateLimitError
        mock.get("https://api.adzuna.com/v1/api/jobs/us/search/2").mock(
            return_value=httpx.Response(429, headers={"Retry-After": "0.01"})
        )
        with pytest.raises(ProviderRateLimitError):
            await provider.search_page("us", "Software Engineer", "Austin", 30, 2, 50, "fp3")

        # Circuit breaker trips after threshold consecutive 5xx failures
        breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=30.0)
        provider_cb = AdzunaJobsProvider(settings=settings, circuit_breaker=breaker)
        mock.get("https://api.adzuna.com/v1/api/jobs/us/search/3").mock(
            return_value=httpx.Response(503)
        )
        with pytest.raises(ProviderOutageError):
            await provider_cb.search_page("us", "Software Engineer", "Austin", 30, 3, 50, "fp4")
        with pytest.raises(ProviderCircuitOpenError):
            await provider_cb.search_page("us", "Software Engineer", "Austin", 30, 3, 50, "fp5")


def test_gemini_and_anthropic_provider_selection_and_key_redaction() -> None:
    from scout.providers.llm import AnthropicScoutModel, GeminiScoutModel, build_model_client
    from scout.security import redact_secrets

    gem_settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        scout_allow_live_research=True,
        scout_llm_provider="gemini",
        gemini_api_key="AIzaSyFakeTestKeyForUnitVerification1234567",
        adzuna_app_id="adz_id",
        adzuna_app_key="adz_key",
    )
    assert gem_settings.resolved_llm_provider == "gemini"
    assert gem_settings.live_research_ready is True
    gem_model = build_model_client("live_research", gem_settings)
    assert isinstance(gem_model, GeminiScoutModel)
    assert gem_model.model_id == "gemini-2.5-flash"

    ant_settings = Settings(
        scout_allow_live_research=True,
        scout_llm_provider="anthropic",
        anthropic_api_key="sk-ant-fake-unit-test-key-123456",
        adzuna_app_id="adz_id",
        adzuna_app_key="adz_key",
    )
    assert ant_settings.resolved_llm_provider == "anthropic"
    ant_model = build_model_client("live_research", ant_settings)
    assert isinstance(ant_model, AnthropicScoutModel)

    redacted = redact_secrets("Error calling AIzaSyFakeTestKeyForUnitVerification1234567")
    assert "AIzaSyFakeTest" not in redacted
    assert "[REDACTED_GEMINI_KEY]" in redacted

    # OpenAI & Groq selection + fallback chat wiring + redaction
    from scout.providers.llm import GroqScoutModel, OpenAIScoutModel

    oai_settings = Settings(
        scout_allow_live_research=True,
        scout_llm_provider="openai",
        openai_api_key="sk-proj-FakeOpenAIKeyForUnitTestVerification1234567890",
        scout_fallback_model="gpt-4o-mini",
        adzuna_app_id="adz_id",
        adzuna_app_key="adz_key",
    )
    oai_model = build_model_client("live_research", oai_settings)
    assert isinstance(oai_model, OpenAIScoutModel)
    assert oai_model._fallback_model_id == "gpt-4o-mini"

    groq_settings = Settings(
        scout_allow_live_research=True,
        scout_llm_provider="groq",
        groq_api_key="gsk_FakeGroqApiKeyForUnitTestVerification1234567890",
        adzuna_app_id="adz_id",
        adzuna_app_key="adz_key",
    )
    groq_model = build_model_client("live_research", groq_settings)
    assert isinstance(groq_model, GroqScoutModel)

    assert "[REDACTED_OPENAI_KEY]" in redact_secrets(
        "Failed sk-proj-FakeOpenAIKeyForUnitTestVerification1234567890"
    )
    assert "[REDACTED_GROQ_KEY]" in redact_secrets(
        "Failed gsk_FakeGroqApiKeyForUnitTestVerification1234567890"
    )


@pytest.mark.asyncio
async def test_global_markets_uk_canada_australia_and_execution_trace() -> None:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = _deps()

    for idx, (prompt, exp_country, exp_curr) in enumerate(
        [
            ("Software Engineer, London, UK", "gb", "GBP"),
            ("Data Analyst, Toronto, Canada", "ca", "CAD"),
            ("DevOps Engineer, Sydney, Australia", "au", "AUD"),
        ],
        start=1,
    ):
        res = await graph.ainvoke(
            make_initial_state(run_id=f"gm_{idx}", profile_id="p", request_text=prompt),
            config={"configurable": {"thread_id": f"t_gm_{idx}", "deps": deps}},
        )
        brief = MarketBrief.model_validate(res["brief"])
        assert brief.scope.country_code == exp_country
        assert brief.scope.currency == exp_curr
        assert brief.demand.relevant_count > 0
        assert "interpret_request" in brief.run_notes.execution_trace
        assert "compute_metrics" in brief.run_notes.execution_trace
        assert len(brief.run_notes.search_attempts) >= 1


@pytest.mark.asyncio
async def test_fallback_chat_model_recovers_after_primary_and_repair_fail() -> None:
    from pydantic import BaseModel

    from scout.providers.llm import _BaseLangChainScoutModel

    class _MiniSchema(BaseModel):
        answer: str

    class _FailingRunnable:
        async def ainvoke(self, _messages: object) -> object:
            raise ValueError("Simulated malformed JSON from primary model")

    class _SuccessRunnable:
        async def ainvoke(self, _messages: object) -> dict[str, object]:
            return {"parsed": _MiniSchema(answer="recovered_by_fallback"), "raw": None}

    class _FakeChat:
        def __init__(self, succeed: bool) -> None:
            self._succeed = succeed

        def bind_tools(self, _tools: object) -> object:
            return self

        def with_structured_output(self, _schema: object, include_raw: bool = True) -> object:
            return _SuccessRunnable() if self._succeed else _FailingRunnable()

    client = _BaseLangChainScoutModel(
        model_id="primary-model",
        chat=_FakeChat(succeed=False),  # type: ignore[arg-type]
        fallback_chat=_FakeChat(succeed=True),  # type: ignore[arg-type]
        fallback_model_id="fallback-model",
    )
    parsed, usage = await client._invoke_structured_with_repair(
        stage="interpret",
        schema=_MiniSchema,
        system_prompt="sys",
        user_prompt="usr",
    )
    assert parsed.answer == "recovered_by_fallback"
    assert usage.model_id == "fallback-model"
    assert usage.retries_used == 2
    assert usage.schema_failed is False


@pytest.mark.asyncio
async def test_batch_extraction_splits_on_error_and_never_leaks_raw_exception_names() -> None:
    """Bug 1: Failed large batch splits and recovers rows; exhausted retry uses plain-language note."""
    from scout.contracts.graph_io import BatchResult, ExtractionRow, SearchPlan
    from scout.contracts.provider import NormalizedPosting
    from scout.graph.nodes import _run_one_batch
    from scout.providers.llm import StageUsage

    plan = SearchPlan(
        primary_query="Data Analyst",
        title_variants=["Data Analyst"],
        country_code="in",
        location_display="Bengaluru, India",
        location_query="Bengaluru",
        currency="INR",
    )
    postings = [
        NormalizedPosting(
            posting_id=f"adzuna:{i}",
            provider="adzuna",
            provider_id=str(i),
            title_raw="Data Analyst",
            title_normalized="data analyst",
            country_code="in",
            snippet_sanitized="SQL and Power BI.",
        )
        for i in range(6)
    ]

    # Case A: batch fails when >3 rows (simulating output truncation), succeeds when split into halves
    class _SplitRecoverModel(ScriptedScoutModel):
        def __init__(self) -> None:
            super().__init__()
            self.call_sizes: list[int] = []

        async def analyze_batch(self, **kwargs: object) -> tuple[BatchResult, StageUsage]:
            chunk = list(kwargs["postings"])  # type: ignore[arg-type]
            self.call_sizes.append(len(chunk))
            if len(chunk) > 3:
                raise ValueError("Structured output validation failed: simulated truncation")
            rows = [
                ExtractionRow(
                    posting_id=p.posting_id,
                    relevance="relevant",
                    relevance_reason="Matches Data Analyst.",
                )
                for p in chunk
            ]
            return BatchResult(rows=rows), StageUsage(stage="analyze_batch", model_id=self.model_id)

    split_model = _SplitRecoverModel()
    res_ok, _u_ok, warns_ok = await _run_one_batch(_deps(model=split_model), plan, postings, 1, 1)
    assert split_model.call_sizes == [6, 3, 3]
    assert len(res_ok) == 6
    assert all(row["extraction_status"] == "repaired" for row in res_ok.values())
    assert warns_ok == []  # Clean split recovery leaves zero alarming error warnings

    # Case B: persistent failure degrades gracefully with plain-language warning (no ValueError leak)
    class _AlwaysFailModel(ScriptedScoutModel):
        async def analyze_batch(self, **kwargs: object) -> tuple[BatchResult, StageUsage]:
            raise ValueError("Internal parser failure: raw ValueError details")

    res_fail, _u_fail, warns_fail = await _run_one_batch(
        _deps(model=_AlwaysFailModel()), plan, postings[:2], 2, 2
    )
    assert len(res_fail) == 2
    assert all(row["extraction_status"] == "unprocessed" for row in res_fail.values())
    assert len(warns_fail) == 1
    assert "ValueError" not in warns_fail[0]
    assert "Batch 2" not in warns_fail[0]
    assert "unprocessed" in warns_fail[0].lower()
    for row in res_fail.values():
        assert "ValueError" not in row["relevance_reason"]

