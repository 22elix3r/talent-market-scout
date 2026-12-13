"""Regression tests for live intake prompt/payload alignment across IN, US, GB, CA, AU markets."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr

from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import ClarifyingQuestion, IntentDecision, LocationHierarchy
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.prompts import INTERPRET_SYSTEM_PROMPT
from scout.graph.state import GraphRuntimeDeps
from scout.providers.adzuna import AdzunaJobsProvider
from scout.providers.headcount_labs import HeadcountLabsJobsProvider
from scout.providers.llm import ScriptedScoutModel, _BaseLangChainScoutModel
from scout.providers.markets import (
    MARKET_PROFILES,
    UNSUPPORTED_MARKET_EXAMPLES,
    format_supported_markets_summary,
)
from scout.settings import Settings


class _CapturingStructuredRunnable:
    """Fake LangChain structured runnable recording exact SystemMessage + HumanMessage payloads."""

    def __init__(self, responses: list[IntentDecision]) -> None:
        self._responses = list(responses)
        self.recorded_calls: list[list[Any]] = []

    async def ainvoke(self, messages: list[Any]) -> dict[str, Any]:
        self.recorded_calls.append(list(messages))
        idx = min(len(self.recorded_calls) - 1, len(self._responses) - 1)
        return {
            "raw": AIMessage(
                content="",
                usage_metadata={"input_tokens": 120, "output_tokens": 45, "total_tokens": 165},
            ),
            "parsed": self._responses[idx],
            "parsing_error": None,
        }


class _FakeLiveChatModel:
    """Minimal BaseChatModel stub exercising _BaseLangChainScoutModel's real prompt/payload path."""

    def __init__(self, responses: list[IntentDecision]) -> None:
        self.runnable = _CapturingStructuredRunnable(responses)

    def bind_tools(self, _tools: list[Any]) -> Any:
        return self

    def with_structured_output(self, _schema: Any, include_raw: bool = True) -> Any:
        assert include_raw is True
        return self.runnable


def test_interpret_prompt_matches_authoritative_market_registry_without_contradiction() -> None:
    """INTERPRET_SYSTEM_PROMPT must reflect MARKET_PROFILES and never list GB/CA/AU as unsupported."""
    for code, profile in MARKET_PROFILES.items():
        assert profile.country_name in INTERPRET_SYSTEM_PROMPT
        assert f"'{code}'" in INTERPRET_SYSTEM_PROMPT
        assert profile.default_currency in INTERPRET_SYSTEM_PROMPT

    # Extract Rule 3 block and confirm UK/London/Canada/Australia are NOT listed as unsupported examples
    rule3_match = re.search(r"3\.\s*Unsupported markets:.*?(?=\n4\.)", INTERPRET_SYSTEM_PROMPT, re.S)
    assert rule3_match is not None
    first_sentence = rule3_match.group(0).splitlines()[0].lower()
    for supported_token in ("uk", "london", "canada", "toronto", "australia", "sydney"):
        assert supported_token not in first_sentence, (
            f"Rule 3 unsupported examples erroneously mentioned '{supported_token}': {first_sentence}"
        )

    # Authoritative unsupported examples must never overlap MARKET_PROFILES
    supported_names = {p.country_name.lower() for p in MARKET_PROFILES.values()}
    for ex in UNSUPPORTED_MARKET_EXAMPLES:
        assert ex.lower() not in supported_names


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_text", "expected_cc", "expected_curr", "expected_city", "expected_display"),
    [
        ("Software Engineer, London, UK", "gb", "GBP", "London", "London, UK"),
        ("Data Analyst, Toronto, Canada", "ca", "CAD", "Toronto", "Toronto, Ontario, Canada"),
        (
            "DevOps Engineer, Sydney, Australia",
            "au",
            "AUD",
            "Sydney",
            "Sydney, New South Wales, Australia",
        ),
    ],
)
async def test_live_interpreter_prompt_and_payload_accept_gb_ca_au_presets(
    request_text: str,
    expected_cc: str,
    expected_curr: str,
    expected_city: str,
    expected_display: str,
) -> None:
    """Exercise _BaseLangChainScoutModel.interpret_request prompt/payload boundary for GB, CA, AU."""
    clear_decision = IntentDecision(
        status="clear",
        normalized_role=request_text.split(",")[0].strip(),
        role_aliases=[request_text.split(",")[0].strip()],
        location=LocationHierarchy(
            original_text=request_text.split(",", 1)[1].strip(),
            normalized_display=expected_display,
            city=expected_city,
            country_code=expected_cc,  # type: ignore[arg-type]
            country_name=MARKET_PROFILES[expected_cc].country_name,
            scope_level="city",
        ),
        currency=expected_curr,  # type: ignore[arg-type]
        currency_source="market_default",
    )
    fake_chat = _FakeLiveChatModel([clear_decision])
    model = _BaseLangChainScoutModel(
        model_id="gemini-2.5-flash",
        chat=fake_chat,  # type: ignore[arg-type]
    )

    decision, usage = await model.interpret_request(
        request_text=request_text,
        constraints={"seniority": "any", "work_mode": "any"},
        qa_history=[],
        clarification_round=0,
    )

    assert decision.status == "clear"
    assert decision.location is not None
    assert decision.location.country_code == expected_cc
    assert decision.currency == expected_curr
    assert usage.retries_used == 0
    assert len(fake_chat.runnable.recorded_calls) == 1

    # Verify exact prompt & payload sent to the live LLM
    sys_msg, user_msg = fake_chat.runnable.recorded_calls[0]
    assert sys_msg.content == INTERPRET_SYSTEM_PROMPT
    payload = json.loads(user_msg.content)
    assert payload["request_text"] == request_text
    assert payload["supported_markets"] == format_supported_markets_summary()


@pytest.mark.asyncio
async def test_live_interpreter_corrects_false_unsupported_and_preserves_real_blocks_and_ambiguity() -> (
    None
):
    """Registry guardrail recovers false blocked_unsupported while keeping real blocks & ambiguity."""
    # 1. False blocked_unsupported for London -> triggers 1 authoritative correction turn -> clear
    false_block = IntentDecision(
        status="blocked_unsupported",
        normalized_role="Software Engineer",
        location=LocationHierarchy(
            original_text="London, UK",
            normalized_display="London, UK",
            country_code="unsupported",
            country_name="United Kingdom",
            scope_level="city",
        ),
        blocking_reason="UK is unsupported.",
    )
    recovered_clear = IntentDecision(
        status="clear",
        normalized_role="Software Engineer",
        role_aliases=["Software Engineer"],
        location=LocationHierarchy(
            original_text="London, UK",
            normalized_display="London, UK",
            city="London",
            country_code="gb",
            country_name="United Kingdom",
            scope_level="city",
        ),
        currency="GBP",
        currency_source="market_default",
    )
    fake_recover = _FakeLiveChatModel([false_block, recovered_clear])
    live_model = _BaseLangChainScoutModel(
        model_id="gemini-2.5-flash",
        chat=fake_recover,  # type: ignore[arg-type]
    )
    dec, usage = await live_model.interpret_request(
        request_text="Software Engineer, London, UK",
        constraints={},
        qa_history=[],
        clarification_round=0,
    )
    assert dec.status == "clear"
    assert dec.location is not None and dec.location.country_code == "gb"
    assert usage.retries_used == 1
    assert len(fake_recover.runnable.recorded_calls) == 2
    retry_payload = json.loads(fake_recover.runnable.recorded_calls[1][1].content)
    assert "United Kingdom" in retry_payload["authoritative_market_correction"]
    assert "country_code='gb'" in retry_payload["authoritative_market_correction"]

    # 2. Genuine unsupported market (Berlin, Germany) remains blocked_unsupported with 0 retries!
    berlin_block = IntentDecision(
        status="blocked_unsupported",
        normalized_role="Data Analyst",
        location=LocationHierarchy(
            original_text="Berlin, Germany",
            normalized_display="Berlin, Germany",
            country_code="unsupported",
            country_name="Germany",
            scope_level="city",
        ),
        blocking_reason="Germany is outside supported markets.",
    )
    fake_berlin = _FakeLiveChatModel([berlin_block])
    berlin_model = _BaseLangChainScoutModel(
        model_id="gemini-2.5-flash",
        chat=fake_berlin,  # type: ignore[arg-type]
    )
    b_dec, b_usage = await berlin_model.interpret_request(
        request_text="Data Analyst, Berlin, Germany",
        constraints={},
        qa_history=[],
        clarification_round=0,
    )
    assert b_dec.status == "blocked_unsupported"
    assert b_usage.retries_used == 0
    assert len(fake_berlin.runnable.recorded_calls) == 1

    # 3. Ambiguous country-only request ("Software Engineer, UK") stays needs_clarification
    uk_ambig = IntentDecision(
        status="needs_clarification",
        normalized_role="Software Engineer",
        location=LocationHierarchy(
            original_text="UK",
            normalized_display="United Kingdom",
            country_code="gb",
            country_name="United Kingdom",
            scope_level="ambiguous",
        ),
        unresolved_fields=["location_scope"],
        questions=[
            ClarifyingQuestion(
                question_id="location_scope",
                field_name="location_scope",
                prompt="All of United Kingdom or a specific city?",
                rationale="Pay varies sharply between London and regional UK metros.",
                options=["All of United Kingdom", "London", "Manchester", "Edinburgh"],
            )
        ],
    )
    fake_amb = _FakeLiveChatModel([uk_ambig])
    amb_model = _BaseLangChainScoutModel(
        model_id="gemini-2.5-flash",
        chat=fake_amb,  # type: ignore[arg-type]
    )
    a_dec, a_usage = await amb_model.interpret_request(
        request_text="Software Engineer, UK",
        constraints={},
        qa_history=[],
        clarification_round=0,
    )
    assert a_dec.status == "needs_clarification"
    assert a_usage.retries_used == 0
    assert len(a_dec.questions) == 1


@pytest.mark.asyncio
async def test_gb_ca_au_accepted_markets_reach_search_even_when_sparse_vs_blocked_request() -> None:
    """Accepted GB/CA/AU markets reach Headcount Labs & Adzuna search (sparse != blocked_request)."""
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        scout_env="test",
        scout_allow_live_research=True,
        headcount_labs_api_key=SecretStr("jc_live_testkey123.secretpayload456789"),
        scout_headcount_labs_min_interval_sec=0.0,
        adzuna_app_id=SecretStr("adz_test_id"),
        adzuna_app_key=SecretStr("adz_test_key"),
    )

    # Empty mocked Headcount Labs response proves accepted market reaches search -> insufficient_evidence
    hcl_seen: list[tuple[str, str]] = []

    def hcl_empty_handler(request: httpx.Request) -> httpx.Response:
        hcl_seen.append((request.url.params.get("country", ""), request.url.params.get("city", "")))
        return httpx.Response(200, json={"data": [], "next_cursor": None})

    async with httpx.AsyncClient(transport=httpx.MockTransport(hcl_empty_handler)) as hcl_client:
        hcl_prov = HeadcountLabsJobsProvider(settings=settings, client=hcl_client)
        graph = build_scout_graph(checkpointer=MemorySaver())
        for idx, (req_text, exp_cc, exp_city) in enumerate(
            [
                ("Software Engineer, London, UK", "GB", "London"),
                ("Data Analyst, Toronto, Canada", "CA", "Toronto"),
                ("DevOps Engineer, Sydney, Australia", "AU", "Sydney"),
            ]
        ):
            hcl_seen.clear()
            deps = GraphRuntimeDeps(
                provider=hcl_prov, model=ScriptedScoutModel(), settings=settings
            )
            res = await graph.ainvoke(
                make_initial_state(
                    run_id=f"sparse_hcl_{idx}",
                    profile_id="test",
                    request_text=req_text,
                    mode="live_research",
                    constraints={"live_provider": "headcount_labs"},
                ),
                config={"configurable": {"thread_id": f"thr_sparse_hcl_{idx}", "deps": deps}},
            )
            assert res["outcome"] != "blocked_request"
            brief = MarketBrief.model_validate(res["brief"])
            assert brief.status == "insufficient_evidence"
            assert brief.run_notes.pages_fetched >= 1
            assert (exp_cc, exp_city) in hcl_seen

    # Also verify London with Adzuna reaches /v1/api/jobs/gb/search/1 and strips redundant country suffix
    adz_calls: list[tuple[str, str | None]] = []

    def adz_handler(request: httpx.Request) -> httpx.Response:
        adz_calls.append((request.url.path, request.url.params.get("where")))
        return httpx.Response(200, json={"count": 0, "results": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(adz_handler)) as adz_client:
        adz_prov = AdzunaJobsProvider(settings=settings, client=adz_client)
        # Direct normalization check for trailing country suffix on GB & CA
        await adz_prov.search_page("gb", "Software Engineer", "London, United Kingdom", 30, 1, 10, "fp-gb")
        await adz_prov.search_page("ca", "Data Analyst", "Toronto, Ontario, Canada", 30, 1, 10, "fp-ca")
        assert ("/v1/api/jobs/gb/search/1", "London") in adz_calls
        assert ("/v1/api/jobs/ca/search/1", "Toronto, Ontario") in adz_calls

        adz_calls.clear()
        graph = build_scout_graph(checkpointer=MemorySaver())
        deps = GraphRuntimeDeps(provider=adz_prov, model=ScriptedScoutModel(), settings=settings)
        res = await graph.ainvoke(
            make_initial_state(
                run_id="sparse_adz_london",
                profile_id="test",
                request_text="Software Engineer, London, UK",
                mode="live_research",
                constraints={"live_provider": "adzuna"},
            ),
            config={"configurable": {"thread_id": "thr_sparse_adz_london", "deps": deps}},
        )
        assert res["outcome"] != "blocked_request"
        brief = MarketBrief.model_validate(res["brief"])
        assert brief.status == "insufficient_evidence"
        assert any(path == "/v1/api/jobs/gb/search/1" and where == "London" for path, where in adz_calls)
