"""Unified LLM client interface: Live ChatAnthropic (tool-bound + structured) & Scripted Offline."""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

import structlog
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError

from scout.analysis.compensation import parse_pay_mention_from_text
from scout.analysis.skills import extract_verified_skills_from_text
from scout.contracts.graph_io import (
    BatchResult,
    BriefDraft,
    ClarifyingQuestion,
    ExtractionRow,
    IntentDecision,
    QARecord,
    SearchPlan,
)
from scout.contracts.provider import NormalizedPosting
from scout.graph.prompts import (
    ANALYZE_SYSTEM_PROMPT,
    COMPOSE_SYSTEM_PROMPT,
    INTERPRET_SYSTEM_PROMPT,
    PLAN_SYSTEM_PROMPT,
    TOOL_SELECT_SYSTEM_PROMPT,
    format_untrusted_batch_prompt,
)
from scout.providers.markets import (
    MARKET_PROFILES,
    format_supported_markets_summary,
    get_market_profile,
    resolve_location,
)
from scout.providers.tools import search_jobs
from scout.security import minimize_outbound_text
from scout.settings import Settings, estimate_token_cost_usd

TModel = TypeVar("TModel", bound=BaseModel)
log = structlog.get_logger(__name__)


def _gemini_max_output_tokens(model_id: str) -> int:
    """Return a safe output-token ceiling that prevents 25-row BatchResult truncation."""
    if model_id.strip().lower().startswith("gemini-2.0"):
        return 8192
    return 16384


@dataclass
class StageUsage:
    """Recorded usage, latency and repair metrics for one model invocation."""

    stage: str
    model_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    estimated_cost_usd: float | None = 0.0
    retries_used: int = 0
    schema_failed: bool = False


@dataclass
class ToolCallProposal:
    """Validated or raw tool call proposed by a tool-bound LLM."""

    call_id: str
    tool_name: str
    args: dict[str, Any]
    raw_message_text: str = ""
    usage: StageUsage = field(
        default_factory=lambda: StageUsage(stage="select_search", model_id="unknown")
    )


class ScoutModelClient(Protocol):
    """Contract shared identically by Live Claude and Deterministic Offline Scripted models."""

    @property
    def model_id(self) -> str: ...

    async def interpret_request(
        self,
        *,
        request_text: str,
        constraints: dict[str, Any],
        qa_history: list[QARecord],
        clarification_round: int,
    ) -> tuple[IntentDecision, StageUsage]: ...

    async def draft_search_plan(
        self,
        *,
        intent: IntentDecision,
        lookback_days: int,
        target_postings: int,
        page_size: int,
        max_pages_per_round: int,
        max_expansions: int,
        lookback_locked: bool,
    ) -> tuple[SearchPlan, StageUsage]: ...

    async def select_search_tool_call(
        self,
        *,
        plan: SearchPlan,
        allowed_variants: list[str],
        effective_lookback_days: int,
        round_index: int,
        attempted_summary: list[dict[str, Any]],
        relevant_so_far: int,
        corrective_feedback: str | None = None,
    ) -> ToolCallProposal: ...

    async def analyze_batch(
        self,
        *,
        role_criteria: str,
        location_display: str,
        seniority: str,
        work_mode: str,
        postings: list[NormalizedPosting],
    ) -> tuple[BatchResult, StageUsage]: ...

    async def compose_brief_draft(
        self,
        *,
        facts_summary: dict[str, str],
        outlook_label: str,
        outlook_reason: str,
        scope_summary: dict[str, Any],
        caveats: list[str],
    ) -> tuple[BriefDraft, StageUsage]: ...


# ---------------------------------------------------------------------------
# Live LangChain Model Adapters (Google Gemini & Anthropic Claude)
# ---------------------------------------------------------------------------


class _BaseLangChainScoutModel:
    """Shared LangChain adapter with bind_tools([search_jobs]), structured-output repair & fallback model."""

    def __init__(
        self,
        *,
        model_id: str,
        chat: BaseChatModel,
        fallback_chat: BaseChatModel | None = None,
        fallback_model_id: str | None = None,
    ) -> None:
        self._model_id = model_id
        self._chat = chat
        self._tool_bound = chat.bind_tools([search_jobs])
        self._fallback_chat = fallback_chat
        self._fallback_model_id = fallback_model_id

    @property
    def model_id(self) -> str:
        return self._model_id

    async def _invoke_structured_with_repair(
        self,
        *,
        stage: str,
        schema: type[TModel],
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[TModel, StageUsage]:
        """Call structured output with 1 validation repair turn, then optional fallback model."""
        t0 = time.monotonic()
        total_in = 0
        total_out = 0
        retries = 0
        last_err: str | None = None

        base_messages: list[Any] = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]

        async def _try_chat(
            chat_model: BaseChatModel, active_model_id: str, max_attempts: int
        ) -> tuple[TModel, StageUsage] | None:
            nonlocal total_in, total_out, retries, last_err
            structured = chat_model.with_structured_output(schema, include_raw=True)
            messages = list(base_messages)
            for attempt in range(max_attempts):
                try:
                    result = await structured.ainvoke(messages)
                except Exception as exc:
                    last_err = f"{type(exc).__name__}: {exc}"
                    if attempt + 1 < max_attempts:
                        retries += 1
                    continue
                raw_msg = result.get("raw") if isinstance(result, dict) else None
                if isinstance(raw_msg, AIMessage) and raw_msg.usage_metadata:
                    total_in += int(raw_msg.usage_metadata.get("input_tokens", 0))
                    total_out += int(raw_msg.usage_metadata.get("output_tokens", 0))

                parsed = result.get("parsed") if isinstance(result, dict) else result
                parsing_error = result.get("parsing_error") if isinstance(result, dict) else None

                if parsed is not None and parsing_error is None:
                    try:
                        validated = schema.model_validate(parsed)
                        latency = int((time.monotonic() - t0) * 1000)
                        return validated, StageUsage(
                            stage=stage,
                            model_id=active_model_id,
                            input_tokens=total_in,
                            output_tokens=total_out,
                            latency_ms=latency,
                            estimated_cost_usd=estimate_token_cost_usd(
                                active_model_id, total_in, total_out
                            ),
                            retries_used=retries,
                            schema_failed=False,
                        )
                    except ValidationError as exc:
                        last_err = str(exc)
                else:
                    last_err = str(parsing_error or "Model returned empty or unparseable output.")

                if attempt + 1 < max_attempts:
                    log.warning(
                        "llm_structured_output_attempt_failed",
                        stage=stage,
                        model_id=active_model_id,
                        attempt=attempt + 1,
                        error=(last_err or "")[:400],
                    )
                    retries += 1
                    messages.append(
                        HumanMessage(
                            content=(
                                f"Your previous output failed strict schema validation:\n{last_err}\n"
                                "Return a strictly valid JSON object matching the exact schema."
                            )
                        )
                    )
            log.warning(
                "llm_structured_output_exhausted",
                stage=stage,
                model_id=active_model_id,
                attempts=max_attempts,
                error=(last_err or "")[:400],
            )
            return None

        primary_res = await _try_chat(self._chat, self._model_id, max_attempts=2)
        if primary_res is not None:
            return primary_res

        if self._fallback_chat is not None:
            retries += 1
            fb_id = self._fallback_model_id or f"{self._model_id}:fallback"
            fb_res = await _try_chat(self._fallback_chat, fb_id, max_attempts=1)
            if fb_res is not None:
                return fb_res

        raise ValueError(
            f"Structured output validation failed after repair & fallback in {stage}: {last_err}"
        )

    async def interpret_request(
        self,
        *,
        request_text: str,
        constraints: dict[str, Any],
        qa_history: list[QARecord],
        clarification_round: int,
    ) -> tuple[IntentDecision, StageUsage]:
        supported_markets = format_supported_markets_summary()
        structured_role = (
            minimize_outbound_text(str(constraints["role"]))
            if constraints.get("role")
            else None
        )
        structured_location = (
            minimize_outbound_text(str(constraints["location"]))
            if constraints.get("location")
            else None
        )
        market_hint = constraints.get("market_country")
        payload: dict[str, Any] = {
            "request_text": minimize_outbound_text(request_text),
            "structured_role": structured_role,
            "structured_location": structured_location,
            "market_country_hint": market_hint,
            "explicit_constraints": constraints,
            "qa_history": [q.model_dump(mode="json") for q in qa_history],
            "clarification_round": clarification_round,
            "supported_markets": supported_markets,
        }
        decision, usage = await self._invoke_structured_with_repair(
            stage="interpret",
            schema=IntentDecision,
            system_prompt=INTERPRET_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
        )

        # Authoritative market registry guardrail: if a live model falsely blocks a location
        # that MARKET_PROFILES explicitly supports, run one corrective turn citing the registry.
        if decision.status == "blocked_unsupported":
            loc_candidates: list[str] = []
            if structured_location:
                if market_hint in MARKET_PROFILES:
                    loc_candidates.append(
                        f"{structured_location}, {MARKET_PROFILES[str(market_hint)].country_name}"
                    )
                loc_candidates.append(structured_location)
            if decision.location is not None and decision.location.original_text:
                loc_candidates.append(decision.location.original_text)
            _role_raw, extracted_loc, _sen, _wm = _extract_role_and_location(request_text)
            if extracted_loc:
                loc_candidates.append(extracted_loc)

            resolved_supported = None
            for cand in loc_candidates:
                loc_obj, _choices = resolve_location(cand)
                if loc_obj is not None and loc_obj.country_code in MARKET_PROFILES:
                    resolved_supported = loc_obj
                    break

            if resolved_supported is not None:
                profile = MARKET_PROFILES[resolved_supported.country_code]
                correction_payload = {
                    **payload,
                    "authoritative_market_correction": (
                        f"'{resolved_supported.original_text}' resolves to supported market "
                        f"{profile.country_name} (country_code='{profile.country_code}', "
                        f"default_currency='{profile.default_currency}'). "
                        "Do NOT return status='blocked_unsupported'. Re-evaluate using the "
                        "authoritative supported_markets list and return 'clear' if role and "
                        "city/region scope are clear, or 'needs_clarification' if role or "
                        "location scope is ambiguous."
                    ),
                }
                corrected, retry_usage = await self._invoke_structured_with_repair(
                    stage="interpret",
                    schema=IntentDecision,
                    system_prompt=INTERPRET_SYSTEM_PROMPT,
                    user_prompt=json.dumps(correction_payload, ensure_ascii=False),
                )
                combined_cost: float | None
                if usage.estimated_cost_usd is None or retry_usage.estimated_cost_usd is None:
                    combined_cost = None
                else:
                    combined_cost = round(
                        usage.estimated_cost_usd + retry_usage.estimated_cost_usd, 6
                    )
                combined_usage = StageUsage(
                    stage="interpret",
                    model_id=retry_usage.model_id,
                    input_tokens=usage.input_tokens + retry_usage.input_tokens,
                    output_tokens=usage.output_tokens + retry_usage.output_tokens,
                    latency_ms=usage.latency_ms + retry_usage.latency_ms,
                    estimated_cost_usd=combined_cost,
                    retries_used=usage.retries_used + retry_usage.retries_used + 1,
                    schema_failed=usage.schema_failed or retry_usage.schema_failed,
                )
                return corrected, combined_usage

        return decision, usage

    async def draft_search_plan(
        self,
        *,
        intent: IntentDecision,
        lookback_days: int,
        target_postings: int,
        page_size: int,
        max_pages_per_round: int,
        max_expansions: int,
        lookback_locked: bool,
    ) -> tuple[SearchPlan, StageUsage]:
        payload = {
            "intent": intent.model_dump(mode="json"),
            "lookback_days": lookback_days,
            "lookback_locked": lookback_locked,
            "target_relevant_postings": target_postings,
            "page_size": page_size,
            "max_pages_per_round": max_pages_per_round,
            "max_expansions": max_expansions,
        }
        return await self._invoke_structured_with_repair(
            stage="draft_plan",
            schema=SearchPlan,
            system_prompt=PLAN_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
        )

    async def select_search_tool_call(
        self,
        *,
        plan: SearchPlan,
        allowed_variants: list[str],
        effective_lookback_days: int,
        round_index: int,
        attempted_summary: list[dict[str, Any]],
        relevant_so_far: int,
        corrective_feedback: str | None = None,
    ) -> ToolCallProposal:
        t0 = time.monotonic()
        prompt_obj: dict[str, Any] = {
            "approved_plan": {
                "country": plan.country_code,
                "location": plan.location_query,
                "allowed_variants_this_round": allowed_variants,
                "effective_max_days_old": effective_lookback_days,
                "max_pages_per_round": plan.max_pages_per_round,
                "page_size": plan.page_size,
                "target_relevant_postings": plan.target_relevant_postings,
            },
            "round_index": round_index,
            "relevant_postings_so_far": relevant_so_far,
            "attempted_queries_and_yields": attempted_summary,
        }
        if corrective_feedback:
            prompt_obj["corrective_feedback"] = corrective_feedback

        msg = await self._tool_bound.ainvoke(
            [
                SystemMessage(content=TOOL_SELECT_SYSTEM_PROMPT),
                HumanMessage(content=json.dumps(prompt_obj, ensure_ascii=False)),
            ]
        )
        latency = int((time.monotonic() - t0) * 1000)
        usage_meta: dict[str, Any] = dict(msg.usage_metadata) if msg.usage_metadata else {}
        in_tok = int(usage_meta.get("input_tokens", 0))
        out_tok = int(usage_meta.get("output_tokens", 0))
        usage = StageUsage(
            stage="select_search",
            model_id=self._model_id,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency,
            estimated_cost_usd=estimate_token_cost_usd(self._model_id, in_tok, out_tok),
            retries_used=1 if corrective_feedback else 0,
        )

        if not msg.tool_calls:
            return ToolCallProposal(
                call_id=f"missing_{uuid.uuid4().hex[:8]}",
                tool_name="__missing_tool_call__",
                args={},
                raw_message_text=str(msg.content),
                usage=usage,
            )

        tc = msg.tool_calls[0]
        return ToolCallProposal(
            call_id=str(tc.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
            tool_name=str(tc.get("name") or ""),
            args=dict(tc.get("args") or {}),
            raw_message_text=str(msg.content),
            usage=usage,
        )

    async def analyze_batch(
        self,
        *,
        role_criteria: str,
        location_display: str,
        seniority: str,
        work_mode: str,
        postings: list[NormalizedPosting],
    ) -> tuple[BatchResult, StageUsage]:
        user_prompt = format_untrusted_batch_prompt(
            role_criteria=role_criteria,
            location_display=location_display,
            seniority=seniority,
            work_mode=work_mode,
            postings=postings,
        )
        return await self._invoke_structured_with_repair(
            stage="analyze_batch",
            schema=BatchResult,
            system_prompt=ANALYZE_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )

    async def compose_brief_draft(
        self,
        *,
        facts_summary: dict[str, str],
        outlook_label: str,
        outlook_reason: str,
        scope_summary: dict[str, Any],
        caveats: list[str],
    ) -> tuple[BriefDraft, StageUsage]:
        payload = {
            "scope": scope_summary,
            "approved_facts": facts_summary,
            "outlook_label": outlook_label,
            "outlook_reason": outlook_reason,
            "caveats": caveats,
        }
        return await self._invoke_structured_with_repair(
            stage="compose_brief",
            schema=BriefDraft,
            system_prompt=COMPOSE_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
        )


class GeminiScoutModel(_BaseLangChainScoutModel):
    """Production Google Gemini adapter via langchain-google-genai (free tier supported)."""

    def __init__(
        self,
        settings: Settings,
        *,
        fallback_chat: BaseChatModel | None = None,
        fallback_model_id: str | None = None,
    ) -> None:
        api_key = settings.resolved_gemini_api_key
        if not api_key:
            raise ValueError("GEMINI_API_KEY (or GOOGLE_API_KEY) is required for Gemini live mode.")
        chat = ChatGoogleGenerativeAI(
            model=settings.scout_gemini_model,
            google_api_key=api_key,
            temperature=0.0,
            max_output_tokens=_gemini_max_output_tokens(settings.scout_gemini_model),
            timeout=settings.scout_http_read_timeout_sec,
            max_retries=settings.scout_http_max_transient_retries,
        )
        super().__init__(
            model_id=settings.scout_gemini_model,
            chat=chat,
            fallback_chat=fallback_chat,
            fallback_model_id=fallback_model_id,
        )


class AnthropicScoutModel(_BaseLangChainScoutModel):
    """Production Anthropic Claude adapter via langchain-anthropic."""

    def __init__(
        self,
        settings: Settings,
        *,
        fallback_chat: BaseChatModel | None = None,
        fallback_model_id: str | None = None,
    ) -> None:
        api_key = settings.anthropic_api_key.get_secret_value().strip()
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is required for Anthropic Claude live mode.")
        chat = ChatAnthropic(
            model_name=settings.scout_claude_model,
            api_key=api_key,  # type: ignore[arg-type]
            temperature=0.0,
            max_tokens_to_sample=8192,
            timeout=settings.scout_http_read_timeout_sec,
            max_retries=settings.scout_http_max_transient_retries,
            stop=None,
        )
        super().__init__(
            model_id=settings.scout_claude_model,
            chat=chat,
            fallback_chat=fallback_chat,
            fallback_model_id=fallback_model_id,
        )


class OpenAIScoutModel(_BaseLangChainScoutModel):
    """Production OpenAI adapter via langchain-openai."""

    def __init__(
        self,
        settings: Settings,
        *,
        fallback_chat: BaseChatModel | None = None,
        fallback_model_id: str | None = None,
    ) -> None:
        api_key = settings.openai_api_key.get_secret_value().strip()
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required for OpenAI live mode.")
        chat = ChatOpenAI(
            model=settings.scout_openai_model,
            api_key=api_key,  # type: ignore[arg-type]
            temperature=0.0,
            timeout=settings.scout_http_read_timeout_sec,
            max_retries=settings.scout_http_max_transient_retries,
        )
        super().__init__(
            model_id=settings.scout_openai_model,
            chat=chat,
            fallback_chat=fallback_chat,
            fallback_model_id=fallback_model_id,
        )


class GroqScoutModel(_BaseLangChainScoutModel):
    """Production Groq adapter via OpenAI-compatible LangChain client."""

    def __init__(
        self,
        settings: Settings,
        *,
        fallback_chat: BaseChatModel | None = None,
        fallback_model_id: str | None = None,
    ) -> None:
        api_key = settings.groq_api_key.get_secret_value().strip()
        if not api_key:
            raise ValueError("GROQ_API_KEY is required for Groq live mode.")
        chat = ChatOpenAI(
            model=settings.scout_groq_model,
            api_key=api_key,  # type: ignore[arg-type]
            base_url="https://api.groq.com/openai/v1",
            temperature=0.0,
            timeout=settings.scout_http_read_timeout_sec,
            max_retries=settings.scout_http_max_transient_retries,
        )
        super().__init__(
            model_id=settings.scout_groq_model,
            chat=chat,
            fallback_chat=fallback_chat,
            fallback_model_id=fallback_model_id,
        )


# ---------------------------------------------------------------------------
# Deterministic Scripted Offline Model (Zero Outbound Requests, Same Graph)
# ---------------------------------------------------------------------------

_AMBIGUOUS_GENERIC_ROLES: dict[str, tuple[str, list[str]]] = {
    "engineer": (
        "Which engineering discipline are you hiring for?",
        [
            "Software engineering",
            "Data engineering",
            "Mechanical engineering",
            "Civil engineering",
            "Electrical engineering",
        ],
    ),
    "developer": (
        "Which software development specialization are you targeting?",
        [
            "Full Stack Developer",
            "Backend Software Engineer",
            "Frontend Developer",
            "Mobile App Developer",
        ],
    ),
    "analyst": (
        "Which type of analyst role are you hiring for?",
        [
            "Data Analyst",
            "Business Analyst",
            "Financial Analyst",
            "Marketing Analyst",
        ],
    ),
    "manager": (
        "Which management function is this role for?",
        [
            "Product Manager",
            "Engineering Manager",
            "Customer Success Manager",
            "Operations Manager",
        ],
    ),
    "designer": (
        "Which design discipline are you hiring for?",
        [
            "Product Designer",
            "UX/UI Designer",
            "Graphic Designer",
            "Industrial Designer",
        ],
    ),
    "consultant": (
        "Which consulting specialty is this role for?",
        [
            "Management Consultant",
            "IT / Solutions Consultant",
            "HR Consultant",
            "Financial Consultant",
        ],
    ),
    "architect": (
        "Which architecture discipline are you hiring for?",
        [
            "Cloud Solutions Architect",
            "Software Architect",
            "Data Architect",
            "Building / Civil Architect",
        ],
    ),
    "specialist": (
        "Which functional specialty is this role for?",
        [
            "Digital Marketing Specialist",
            "HR / Talent Specialist",
            "IT Support Specialist",
            "Supply Chain Specialist",
        ],
    ),
    "lead": (
        "Which team or technical domain should this lead role cover?",
        [
            "Software Engineering Lead",
            "Data Science Lead",
            "Product Design Lead",
            "Customer Success Lead",
        ],
    ),
    "coordinator": (
        "Which operational area is this coordinator role for?",
        [
            "Project Coordinator",
            "Recruiting Coordinator",
            "Marketing Coordinator",
            "Logistics Coordinator",
        ],
    ),
}

_DISCIPLINE_CANONICAL_MAP: dict[str, str] = {
    "software": "Software Engineer",
    "software engineering": "Software Engineer",
    "software engineer": "Software Engineer",
    "swe": "Software Engineer",
    "backend": "Backend Software Engineer",
    "frontend": "Frontend Engineer",
    "full stack": "Full Stack Software Engineer",
    "fullstack": "Full Stack Software Engineer",
    "data engineering": "Data Engineer",
    "data engineer": "Data Engineer",
    "mechanical": "Mechanical Engineer",
    "mechanical engineering": "Mechanical Engineer",
    "civil": "Civil Engineer",
    "civil engineering": "Civil Engineer",
    "electrical": "Electrical Engineer",
    "electrical engineering": "Electrical Engineer",
    "devops": "DevOps Engineer",
    "ml": "Machine Learning Engineer",
    "machine learning": "Machine Learning Engineer",
    "qa": "QA Automation Engineer",
    "data analyst": "Data Analyst",
    "business analyst": "Business Analyst",
    "financial analyst": "Financial Analyst",
    "marketing analyst": "Marketing Analyst",
    "product manager": "Product Manager",
    "engineering manager": "Engineering Manager",
    "customer success manager": "Customer Success Manager",
    "operations manager": "Operations Manager",
    "product designer": "Product Designer",
    "ux": "UX/UI Designer",
    "ux/ui": "UX/UI Designer",
    "graphic": "Graphic Designer",
}

_ROLE_SYNONYMS: dict[str, list[str]] = {
    "data analyst": ["Data Analyst", "Business Data Analyst", "Analytics Analyst"],
    "software engineer": ["Software Engineer", "Software Developer", "Backend Software Engineer"],
    "backend software engineer": [
        "Backend Software Engineer",
        "Software Engineer",
        "Backend Developer",
    ],
    "data engineer": ["Data Engineer", "Analytics Engineer", "ETL Engineer"],
    "product manager": ["Product Manager", "Technical Product Manager"],
    "customer success manager": ["Customer Success Manager", "Client Success Manager"],
    "machine learning engineer": ["Machine Learning Engineer", "AI Engineer", "ML Engineer"],
    "devops engineer": ["DevOps Engineer", "Site Reliability Engineer", "Platform Engineer"],
}

_VAGUE_ANSWERS = {
    "",
    "any",
    "anything",
    "whatever",
    "idk",
    "not sure",
    "unsure",
    "either",
    "maybe",
    "depends",
    "general",
    "n/a",
    "na",
    "?",
}

_SENIORITY_PREFIXES = (
    "senior",
    "sr",
    "sr.",
    "junior",
    "jr",
    "jr.",
    "lead",
    "staff",
    "principal",
    "intern",
    "entry-level",
    "mid-level",
    "mid",
)


def _extract_role_and_location(request_text: str) -> tuple[str, str, str | None, str | None]:
    """Parse natural-language hiring request like 'Data Analyst, Bangalore' or 'Senior SWE in Austin'."""
    text = request_text.strip()
    detected_seniority: str | None = None
    detected_work_mode: str | None = None

    if re.search(r"\bremote\b", text, re.IGNORECASE):
        detected_work_mode = "remote"
    elif re.search(r"\bhybrid\b", text, re.IGNORECASE):
        detected_work_mode = "hybrid"
    elif re.search(r"\b(?:on[\s-]?site|onsite|in[\s-]?office)\b", text, re.IGNORECASE):
        detected_work_mode = "onsite"

    # Strip leading phrasing like "Hire a ...", "We need a ...", "Looking for ..."
    cleaned = re.sub(
        r"^(?:hire|hiring|looking\s+for|need|we\s+need|find|scout|search\s+for)\s+(?:an?\s+)?",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()

    # Split role vs location on comma, " in ", " - ", " @ ", " | "
    role_part = cleaned
    loc_part = ""

    sep_match = re.search(r"\s+(?:in|at|near|for|based\s+in)\s+", cleaned, re.IGNORECASE)
    if "," in cleaned:
        first, rest = cleaned.split(",", 1)
        role_part = first.strip()
        loc_part = rest.strip()
    elif sep_match:
        role_part = cleaned[: sep_match.start()].strip()
        loc_part = cleaned[sep_match.end() :].strip()
    elif " - " in cleaned:
        first, rest = cleaned.split(" - ", 1)
        role_part = first.strip()
        loc_part = rest.strip()
    elif " | " in cleaned:
        first, rest = cleaned.split(" | ", 1)
        role_part = first.strip()
        loc_part = rest.strip()

    # Strip trailing work-mode words from role_part
    role_clean = re.sub(
        r"\b(?:remote|hybrid|on[\s-]?site|onsite)\b", "", role_part, flags=re.IGNORECASE
    ).strip(" ,-/")

    # Detect seniority prefix on role
    tokens = role_clean.split()
    if tokens and tokens[0].lower().rstrip(".") in {p.rstrip(".") for p in _SENIORITY_PREFIXES}:
        first_tok = tokens[0].lower().rstrip(".")
        if first_tok in {"sr", "senior"}:
            detected_seniority = "senior"
        elif first_tok in {"jr", "junior", "entry-level"}:
            detected_seniority = "junior"
        elif first_tok in {"staff", "principal"}:
            detected_seniority = "staff"
        elif first_tok == "lead":
            detected_seniority = "lead"
        elif first_tok == "intern":
            detected_seniority = "intern"
        elif first_tok in {"mid", "mid-level"}:
            detected_seniority = "mid"
        role_clean = " ".join(tokens[1:]).strip() or role_clean

    # If work mode remote + country in text without comma
    if not loc_part and detected_work_mode == "remote":
        if re.search(r"\bindia\b", text, re.IGNORECASE):
            loc_part = "Remote, India"
            role_clean = re.sub(r"\bindia\b", "", role_clean, flags=re.IGNORECASE).strip()
        elif re.search(r"\b(?:us|usa|united\s+states)\b", text, re.IGNORECASE):
            loc_part = "Remote, US"
            role_clean = re.sub(
                r"\b(?:us|usa|united\s+states)\b", "", role_clean, flags=re.IGNORECASE
            ).strip()

    return role_clean.strip(), loc_part.strip(), detected_seniority, detected_work_mode


class ScriptedScoutModel:
    """Deterministic model powering Offline Demo, unit tests and evals through the exact same graph."""

    def __init__(
        self,
        *,
        inject_invalid_tool_once: bool = False,
        inject_always_invalid_tool: bool = False,
        inject_missing_batch_id_once: bool = False,
        inject_bad_brief_draft: bool = False,
    ) -> None:
        self._inject_invalid_tool_once = inject_invalid_tool_once
        self._inject_always_invalid_tool = inject_always_invalid_tool
        self._inject_missing_batch_id_once = inject_missing_batch_id_once
        self._inject_bad_brief_draft = inject_bad_brief_draft
        self._invalid_tool_fired = False
        self._missing_id_fired = False

    @property
    def model_id(self) -> str:
        return "scripted-offline-v1"

    async def interpret_request(
        self,
        *,
        request_text: str,
        constraints: dict[str, Any],
        qa_history: list[QARecord],
        clarification_round: int,
    ) -> tuple[IntentDecision, StageUsage]:
        t0 = time.monotonic()
        structured_role = str(constraints.get("role") or "").strip()
        structured_loc = str(constraints.get("location") or "").strip()
        market_hint = str(constraints.get("market_country") or "").strip().lower() or None

        if structured_role or structured_loc:
            # Preserve commas inside structured role/location verbatim (never split on ',')
            role_raw = structured_role
            loc_raw = structured_loc
            det_sen = None
            det_wm = None
            if not role_raw or not loc_raw:
                fb_role, fb_loc, det_sen, det_wm = _extract_role_and_location(request_text)
                role_raw = role_raw or fb_role
                loc_raw = loc_raw or fb_loc
            else:
                # Still infer optional seniority/work_mode hints from structured text when unspecified
                combined_hint = f"{role_raw} {loc_raw}"
                if re.search(r"\bremote\b", combined_hint, re.IGNORECASE):
                    det_wm = "remote"
                elif re.search(r"\bhybrid\b", combined_hint, re.IGNORECASE):
                    det_wm = "hybrid"
                elif re.search(r"\b(?:on[\s-]?site|onsite|in[\s-]?office)\b", combined_hint, re.IGNORECASE):
                    det_wm = "onsite"
                tokens = role_raw.split()
                if tokens and tokens[0].lower().rstrip(".") in {
                    p.rstrip(".") for p in _SENIORITY_PREFIXES
                }:
                    first_tok = tokens[0].lower().rstrip(".")
                    if first_tok in {"sr", "senior"}:
                        det_sen = "senior"
                    elif first_tok in {"jr", "junior", "entry-level"}:
                        det_sen = "junior"
                    elif first_tok in {"staff", "principal"}:
                        det_sen = "staff"
                    elif first_tok == "lead":
                        det_sen = "lead"
                    elif first_tok == "intern":
                        det_sen = "intern"
                    elif first_tok in {"mid", "mid-level"}:
                        det_sen = "mid"
        else:
            role_raw, loc_raw, det_sen, det_wm = _extract_role_and_location(request_text)

        # Merge answers from previous Q&A rounds
        answers_by_field: dict[str, str] = {}
        for qa in qa_history:
            ans = qa.answer.strip()
            qid = qa.question_id.lower()
            if "role" in qid or "discipline" in qid:
                answers_by_field["role_discipline"] = ans
            elif "loc" in qid or "city" in qid or "geo" in qid:
                answers_by_field["location_scope"] = ans
            elif "curr" in qid:
                answers_by_field["currency"] = ans

        assumptions: list[str] = []
        questions: list[ClarifyingQuestion] = []
        unresolved: list[str] = []

        # 1. Resolve role discipline
        role_answer = answers_by_field.get("role_discipline", "")
        effective_role: str | None = None
        role_lower = role_raw.lower().strip()

        if role_answer:
            ans_l = role_answer.lower().strip()
            if ans_l in _VAGUE_ANSWERS or len(ans_l) < 2:
                unresolved.append("role_discipline")
                questions.append(
                    ClarifyingQuestion(
                        question_id="role_discipline_followup",
                        field_name="role_discipline",
                        prompt="Please choose one specific role discipline so we search comparable job ads:",
                        rationale="A generic role mixes unrelated salary bands and skills.",
                        options=[
                            "Software Engineer",
                            "Data Engineer",
                            "Mechanical Engineer",
                            "Data Analyst",
                            "Product Manager",
                        ],
                    )
                )
            else:
                effective_role = _DISCIPLINE_CANONICAL_MAP.get(ans_l, role_answer.strip().title())
        elif not role_lower or len(role_lower) < 2:
            unresolved.append("role_discipline")
            questions.append(
                ClarifyingQuestion(
                    question_id="role_discipline",
                    field_name="role_discipline",
                    prompt="Which specific role or job title are you hiring for?",
                    rationale="A clear role title is required to collect relevant job postings.",
                    options=[
                        "Software Engineer",
                        "Data Analyst",
                        "Product Manager",
                        "Data Engineer",
                    ],
                )
            )
        elif role_lower in _AMBIGUOUS_GENERIC_ROLES:
            prompt_q, opts = _AMBIGUOUS_GENERIC_ROLES[role_lower]
            unresolved.append("role_discipline")
            questions.append(
                ClarifyingQuestion(
                    question_id="role_discipline",
                    field_name="role_discipline",
                    prompt=prompt_q,
                    rationale=f"'{role_raw}' spans multiple distinct talent pools and salary bands.",
                    options=opts,
                )
            )
        else:
            effective_role = _DISCIPLINE_CANONICAL_MAP.get(role_lower, role_raw.strip())

        # 2. Resolve location hierarchy
        loc_answer = answers_by_field.get("location_scope", "")
        allow_statewide = False
        loc_input = loc_raw

        if loc_answer:
            ans_l = loc_answer.lower().strip()
            if ans_l in _VAGUE_ANSWERS:
                unresolved.append("location_scope")
                questions.append(
                    ClarifyingQuestion(
                        question_id="location_scope_followup",
                        field_name="location_scope",
                        prompt="Please choose either a specific city or statewide scope:",
                        rationale="Pay and competition vary significantly across metros.",
                        options=[
                            f"All of {loc_raw.title()}" if loc_raw else "Austin, Texas",
                            "Austin, Texas",
                            "Bengaluru, India",
                            "San Francisco, California",
                        ],
                    )
                )
            elif ans_l.startswith(("all of ", "entire ", "whole ", "statewide")):
                allow_statewide = True
                loc_input = loc_answer
            else:
                # If original was a state like "Texas" and user answered "Austin", combine cleanly
                loc_input = (
                    f"{loc_answer}, {loc_raw}"
                    if loc_raw and loc_raw.lower() not in ans_l and "," not in loc_answer
                    else loc_answer
                )

        location_obj, disambig_choices = resolve_location(
            loc_input, allow_state_wide=allow_statewide
        )
        if (
            market_hint in MARKET_PROFILES
            and loc_input
            and (
                location_obj is None
                or (
                    location_obj.country_code != market_hint
                    and location_obj.country_code != "unsupported"
                )
            )
        ):
            hint_profile = MARKET_PROFILES[market_hint]
            hinted_obj, hinted_choices = resolve_location(
                f"{loc_input}, {hint_profile.country_name}",
                allow_state_wide=allow_statewide,
            )
            if hinted_obj is not None and hinted_obj.country_code == market_hint:
                location_obj, disambig_choices = hinted_obj, hinted_choices
                assumptions.append(
                    f"Applied market disambiguation filter: {hint_profile.country_name} ({market_hint.upper()})."
                )

        # Fallback if combining "Austin, Texas" or bare answer worked better directly
        if location_obj is None and loc_answer:
            location_obj, disambig_choices = resolve_location(
                loc_answer, allow_state_wide=allow_statewide
            )

        if location_obj is not None and location_obj.country_code == "unsupported":
            return (
                IntentDecision(
                    status="blocked_unsupported",
                    normalized_role=effective_role,
                    location=location_obj,
                    blocking_reason=(
                        f"{location_obj.country_name} ({location_obj.original_text}) is outside "
                        "the currently qualified markets (India, US, UK, Canada, and Australia). "
                        "Select a qualified market to continue."
                    ),
                ),
                StageUsage(
                    stage="interpret",
                    model_id=self.model_id,
                    latency_ms=int((time.monotonic() - t0) * 1000),
                ),
            )

        if location_obj is None:
            unresolved.append("location_scope")
            if not any(q.field_name == "location_scope" for q in questions):
                questions.append(
                    ClarifyingQuestion(
                        question_id="location_scope",
                        field_name="location_scope",
                        prompt="Which city or market (India, US, UK, Canada, or Australia) should we research?",
                        rationale="Scout supports India (INR), US (USD), UK (GBP), Canada (CAD), and Australia (AUD).",
                        options=[
                            "Bengaluru, India",
                            "Austin, Texas",
                            "London, UK",
                            "Toronto, Canada",
                            "Sydney, Australia",
                        ],
                    )
                )
        elif location_obj.scope_level == "ambiguous":
            unresolved.append("location_scope")
            if not any(q.field_name == "location_scope" for q in questions):
                place_name = location_obj.state_or_region or location_obj.original_text
                q_prompt = (
                    f"All of {place_name} or a particular city?"
                    if location_obj.state_or_region
                    else f"Which {location_obj.original_text} do you mean?"
                )
                questions.append(
                    ClarifyingQuestion(
                        question_id="location_scope",
                        field_name="location_scope",
                        prompt=q_prompt,
                        rationale="Metro-level salaries and employer density differ sharply from statewide totals.",
                        options=disambig_choices[:5]
                        or [f"All of {place_name}", f"Major city in {place_name}"],
                    )
                )
        elif location_obj.alias_applied:
            assumptions.append(f"Normalized location alias: {location_obj.alias_applied}.")

        # If unresolved fields remain: ask clarification once, allow at most 1 follow-up round
        if unresolved:
            if clarification_round >= 2:
                return (
                    IntentDecision(
                        status="still_ambiguous",
                        normalized_role=effective_role,
                        location=location_obj,
                        unresolved_fields=unresolved,
                        blocking_reason=(
                            "Essential scope remained ambiguous after follow-up "
                            f"({', '.join(unresolved)}). Edit your hiring request with a concrete "
                            "role discipline and city/state to continue."
                        ),
                    ),
                    StageUsage(
                        stage="interpret",
                        model_id=self.model_id,
                        latency_ms=int((time.monotonic() - t0) * 1000),
                    ),
                )
            return (
                IntentDecision(
                    status="needs_clarification",
                    normalized_role=effective_role,
                    location=location_obj,
                    unresolved_fields=unresolved,
                    questions=questions[:3],
                    assumptions=assumptions,
                ),
                StageUsage(
                    stage="interpret",
                    model_id=self.model_id,
                    latency_ms=int((time.monotonic() - t0) * 1000),
                ),
            )

        assert effective_role is not None
        assert location_obj is not None
        market = get_market_profile(location_obj.country_code)

        # Respect explicit constraints > detected > saved preference > market default
        explicit_sen = constraints.get("seniority")
        final_sen = explicit_sen if explicit_sen and explicit_sen != "any" else (det_sen or "any")
        explicit_wm = constraints.get("work_mode")
        final_wm = (
            explicit_wm
            if explicit_wm and explicit_wm != "any"
            else (det_wm or ("remote" if location_obj.scope_level == "remote_country" else "any"))
        )
        final_curr = constraints.get("resolved_currency") or market.default_currency
        curr_source = constraints.get("currency_source") or "market_default"
        if curr_source == "market_default":
            assumptions.append(
                f"Defaulted compensation currency to {market.default_currency} for {market.country_name}."
            )
        elif curr_source == "saved_preference":
            assumptions.append(f"Applied saved profile preference for currency ({final_curr}).")

        role_aliases = _ROLE_SYNONYMS.get(
            effective_role.lower(),
            [effective_role, f"{effective_role} Specialist"],
        )

        return (
            IntentDecision(
                status="clear",
                normalized_role=effective_role,
                role_aliases=role_aliases,
                location=location_obj,
                seniority=final_sen,  # type: ignore[arg-type]
                work_mode=final_wm,  # type: ignore[arg-type]
                currency=final_curr,
                currency_source=curr_source,  # type: ignore[arg-type]
                assumptions=assumptions,
            ),
            StageUsage(
                stage="interpret",
                model_id=self.model_id,
                latency_ms=int((time.monotonic() - t0) * 1000),
            ),
        )

    async def draft_search_plan(
        self,
        *,
        intent: IntentDecision,
        lookback_days: int,
        target_postings: int,
        page_size: int,
        max_pages_per_round: int,
        max_expansions: int,
        lookback_locked: bool,
    ) -> tuple[SearchPlan, StageUsage]:
        assert intent.normalized_role is not None
        assert intent.location is not None
        assert intent.location.country_code in {"in", "us", "gb", "ca", "au"}

        primary = intent.normalized_role
        if intent.seniority != "any" and intent.seniority not in primary.lower():
            primary_query = f"{intent.seniority.title()} {primary}"
        else:
            primary_query = primary

        variants = [primary_query]
        for alias in intent.role_aliases:
            candidate = (
                f"{intent.seniority.title()} {alias}"
                if intent.seniority != "any" and intent.seniority not in alias.lower()
                else alias
            )
            if candidate.lower() not in {v.lower() for v in variants}:
                variants.append(candidate)

        loc_query = (
            intent.location.city or intent.location.state_or_region or intent.location.country_name
        )
        permitted = []
        if len(variants) > 1:
            permitted.append(f"Expansion 1: equivalent title synonym ({variants[1]})")
        if not lookback_locked and lookback_days < 60:
            permitted.append("Expansion 2: extend default lookback window from 30 to 60 days")
        elif len(variants) > 2:
            permitted.append(f"Expansion 2: additional approved synonym ({variants[2]})")

        plan = SearchPlan(
            primary_query=primary_query,
            title_variants=variants[:4],
            country_code=intent.location.country_code,
            location_display=intent.location.normalized_display,
            location_query=loc_query,
            location_locked=True,
            lookback_days=lookback_days,
            max_lookback_days=lookback_days if lookback_locked else max(60, lookback_days),
            lookback_locked=lookback_locked,
            target_relevant_postings=target_postings,
            page_size=page_size,
            max_pages_per_round=max_pages_per_round,
            max_expansions=max_expansions,
            max_provider_calls=min(12, max(6, max_pages_per_round * (max_expansions + 1))),
            seniority=intent.seniority,
            work_mode=intent.work_mode,
            currency=intent.currency
            or get_market_profile(intent.location.country_code).default_currency,
            permitted_expansions=permitted,
            estimated_call_budget=min(6, max_pages_per_round * (max_expansions + 1)),
            approved=False,
        )
        return plan, StageUsage(stage="draft_plan", model_id=self.model_id, latency_ms=2)

    async def select_search_tool_call(
        self,
        *,
        plan: SearchPlan,
        allowed_variants: list[str],
        effective_lookback_days: int,
        round_index: int,
        attempted_summary: list[dict[str, Any]],
        relevant_so_far: int,
        corrective_feedback: str | None = None,
    ) -> ToolCallProposal:
        usage = StageUsage(
            stage="select_search",
            model_id=self.model_id,
            latency_ms=2,
            retries_used=1 if corrective_feedback else 0,
        )

        # Deterministic fault-injection hooks for verifying server-side tool call validation!
        if self._inject_always_invalid_tool:
            return ToolCallProposal(
                call_id=f"call_bad_{uuid.uuid4().hex[:8]}",
                tool_name="search_jobs",
                args={
                    "country": "gb",  # out of scope!
                    "query": plan.primary_query,
                    "location": "London",
                    "max_days_old": effective_lookback_days,
                    "page": 1,
                    "page_size": plan.page_size,
                },
                usage=usage,
            )

        if self._inject_invalid_tool_once and not self._invalid_tool_fired:
            self._invalid_tool_fired = True
            return ToolCallProposal(
                call_id=f"call_bad_once_{uuid.uuid4().hex[:8]}",
                tool_name="search_jobs",
                args={
                    "country": plan.country_code,
                    "query": "Unapproved Random Title",
                    "location": "Antarctica",
                    "max_days_old": 999,
                    "page": 1,
                    "page_size": plan.page_size,
                },
                usage=usage,
            )

        attempted_keys = {
            (
                str(a.get("query", "")).lower(),
                int(a.get("max_days_old", 0)),
                int(a.get("page", 0)),
            )
            for a in attempted_summary
        }
        exhausted_variant_windows = {
            (str(a.get("query", "")).lower(), int(a.get("max_days_old", 0)))
            for a in attempted_summary
            if a.get("has_more_pages") is False
        }

        # Pick first unattempted valid (variant, page) within allowed_variants & effective lookback
        for variant in allowed_variants:
            if (variant.lower(), effective_lookback_days) in exhausted_variant_windows:
                continue
            for page in range(1, plan.max_pages_per_round + 1):
                if (variant.lower(), effective_lookback_days, page) not in attempted_keys:
                    return ToolCallProposal(
                        call_id=f"call_{uuid.uuid4().hex[:10]}",
                        tool_name="search_jobs",
                        args={
                            "country": plan.country_code,
                            "query": variant,
                            "location": plan.location_query,
                            "max_days_old": effective_lookback_days,
                            "page": page,
                            "page_size": plan.page_size,
                        },
                        usage=usage,
                    )

        # Fallback: no unattempted call exists in this round
        return ToolCallProposal(
            call_id=f"call_done_{uuid.uuid4().hex[:8]}",
            tool_name="__no_more_calls__",
            args={},
            usage=usage,
        )

    async def analyze_batch(
        self,
        *,
        role_criteria: str,
        location_display: str,
        seniority: str,
        work_mode: str,
        postings: list[NormalizedPosting],
    ) -> tuple[BatchResult, StageUsage]:
        rows: list[ExtractionRow] = []
        criteria_l = role_criteria.lower()

        for idx, post in enumerate(postings):
            if self._inject_missing_batch_id_once and not self._missing_id_fired and idx == 0:
                self._missing_id_fired = True
                continue  # Simulate LLM dropping one posting_id to verify missing-ID retry!

            rel, reason, exc_cat = _classify_posting_relevance(
                post=post,
                role_criteria=criteria_l,
                seniority=seniority,
                work_mode=work_mode,
            )
            skills = extract_verified_skills_from_text(post.title_raw, post.snippet_sanitized)
            pay_mention = parse_pay_mention_from_text(f"{post.title_raw} {post.snippet_sanitized}")
            rows.append(
                ExtractionRow(
                    posting_id=post.posting_id,
                    relevance=rel,
                    relevance_reason=reason,
                    exclusion_category=exc_cat,
                    normalized_title_suggestion=post.title_raw,
                    skills=skills,
                    pay_mention=pay_mention,
                    employer_observation=post.employer_raw,
                    date_observation=(
                        post.created_at_utc.date().isoformat() if post.created_at_utc else None
                    ),
                    extraction_status="ok",
                )
            )
        return BatchResult(rows=rows), StageUsage(
            stage="analyze_batch", model_id=self.model_id, latency_ms=5
        )

    async def compose_brief_draft(
        self,
        *,
        facts_summary: dict[str, str],
        outlook_label: str,
        outlook_reason: str,
        scope_summary: dict[str, Any],
        caveats: list[str],
    ) -> tuple[BriefDraft, StageUsage]:
        if self._inject_bad_brief_draft:
            # Fabricated fact_id -> composer MUST reject and use deterministic fallback!
            return (
                BriefDraft(
                    summary_sentences=[
                        "Fabricated sentence with {nonexistent.fact}.",
                        "Second fabricated sentence.",
                    ],
                    referenced_fact_ids=["nonexistent.fact"],
                    outlook_reason=outlook_reason,
                ),
                StageUsage(stage="compose_brief", model_id=self.model_id, latency_ms=1),
            )

        role = scope_summary.get("effective_role", "the requested role")
        loc = scope_summary.get("normalized_location", "the target location")
        fact_ids: list[str] = [
            fid
            for fid in ("demand.relevant_volume", "compensation.median_and_band", "skills.overview")
            if fid in facts_summary
        ]
        s1 = (
            f"For {role} in {loc}, Scout observed {{demand.relevant_volume}} "
            f"within the effective {scope_summary.get('lookback_days_effective', 30)}-day window."
        )
        s2 = "Comparable annual pay: {compensation.median_and_band} (explicit disclosure: {compensation.disclosure_rate})."
        s3 = (
            f"Hiring outlook is {outlook_label} based on trailing 30-day hiring demand and employer activity; "
            "skill frequencies reflect ad snippets rather than full job descriptions."
        )
        return (
            BriefDraft(
                summary_sentences=[s1, s2, s3],
                referenced_fact_ids=fact_ids or list(facts_summary.keys())[:1],
                outlook_reason=outlook_reason,
                priority_caveats=caveats[:4],
            ),
            StageUsage(stage="compose_brief", model_id=self.model_id, latency_ms=2),
        )


def _classify_posting_relevance(
    *,
    post: NormalizedPosting,
    role_criteria: str,
    seniority: str,
    work_mode: str,
) -> tuple[
    Literal["relevant", "excluded", "uncertain"],
    str,
    Literal[
        "none",
        "wrong_role",
        "wrong_seniority",
        "wrong_location",
        "wrong_work_mode",
        "stale_date",
        "spam_or_invalid",
    ],
]:
    """Deterministic relevance classifier modeling strict role discipline separation."""
    title_l = post.title_raw.lower()
    snippet_l = post.snippet_sanitized.lower()
    combined = f"{title_l} {snippet_l}"

    # Clear spam / non-matching titles
    if any(
        bad in title_l
        for bad in (
            "retail store associate",
            "office administrative assistant",
            "front desk",
            "field marketing",
            "payroll specialist",
            "sales operations coordinator",
        )
    ) and not any(
        tok in role_criteria for tok in ("sales", "marketing", "payroll", "admin", "retail")
    ):
        return (
            "excluded",
            f"Title '{post.title_raw}' is outside requested role '{role_criteria}'.",
            "wrong_role",
        )

    # Borderline operations associate mentioning analytics support
    if "operations associate" in title_l and "analyst" in role_criteria:
        return (
            "uncertain",
            "Operations role mentions analytics support tangentially; requires human verification.",
            "none",
        )

    # Strict engineering discipline separation!
    if (
        "software" in role_criteria
        or "backend" in role_criteria
        or "full stack" in role_criteria
        or "frontend" in role_criteria
    ):
        if any(
            other in title_l
            for other in (
                "civil",
                "structural",
                "mechanical",
                "hvac",
                "electrical",
                "substation",
                "stationary",
                "maintenance",
            )
        ):
            return (
                "excluded",
                f"Non-software engineering discipline ('{post.title_raw}') excluded for Software Engineer search.",
                "wrong_role",
            )
        if any(
            sw in combined
            for sw in (
                "software",
                "backend",
                "frontend",
                "full stack",
                "fullstack",
                "developer",
                "platform engineer",
                "python",
                "typescript",
                "java",
                "golang",
                "kubernetes",
                "react",
            )
        ):
            return (
                "relevant",
                f"Matches software engineering criteria ('{post.title_raw}').",
                "none",
            )
        return (
            "excluded",
            f"Posting '{post.title_raw}' lacks software engineering signals.",
            "wrong_role",
        )

    if "data analyst" in role_criteria or "analytics" in role_criteria:
        if any(
            kw in title_l
            for kw in (
                "data analyst",
                "analytics",
                "business intelligence",
                "bi analyst",
                "product analyst",
            )
        ):
            return "relevant", f"Title matches data analytics scope ('{post.title_raw}').", "none"
        return "excluded", f"Title '{post.title_raw}' is not a data analyst role.", "wrong_role"

    # Generic keyword overlap check for arbitrary roles (including niche/custom queries)
    stop_words = {"the", "and", "for", "with", "senior", "junior", "lead", "staff", "mid", "remote"}
    core_tokens = [
        t for t in re.findall(r"[a-z0-9+#]+", role_criteria) if len(t) >= 2 and t not in stop_words
    ]
    if not core_tokens:
        return "relevant", "Matches search query.", "none"
    matches = sum(1 for tok in core_tokens if tok in title_l)
    if matches >= max(1, (len(core_tokens) + 1) // 2):
        return "relevant", f"Title aligns with requested role ('{post.title_raw}').", "none"
    snippet_matches = sum(1 for tok in core_tokens if tok in snippet_l)
    if snippet_matches >= len(core_tokens):
        return "uncertain", "Role keywords appear in snippet only, not title.", "none"
    return "excluded", f"Title '{post.title_raw}' does not match '{role_criteria}'.", "wrong_role"


def _build_optional_fallback_chat(
    primary_provider: str, settings: Settings
) -> tuple[BaseChatModel | None, str | None]:
    """Build an optional fallback chat model for malformed-output recovery."""
    fb_name = settings.scout_fallback_model.strip()
    if fb_name:
        if (
            primary_provider == "anthropic"
            and settings.anthropic_api_key.get_secret_value().strip()
        ):
            return (
                ChatAnthropic(
                    model_name=fb_name,
                    api_key=settings.anthropic_api_key.get_secret_value().strip(),  # type: ignore[arg-type]
                    temperature=0.0,
                    max_tokens_to_sample=8192,
                    timeout=settings.scout_http_read_timeout_sec,
                    stop=None,
                ),
                fb_name,
            )
        if primary_provider == "gemini" and settings.resolved_gemini_api_key:
            return (
                ChatGoogleGenerativeAI(
                    model=fb_name,
                    google_api_key=settings.resolved_gemini_api_key,
                    temperature=0.0,
                    max_output_tokens=_gemini_max_output_tokens(fb_name),
                ),
                fb_name,
            )
        if primary_provider == "openai" and settings.openai_api_key.get_secret_value().strip():
            return (
                ChatOpenAI(
                    model=fb_name,
                    api_key=settings.openai_api_key.get_secret_value().strip(),  # type: ignore[arg-type]
                    temperature=0.0,
                ),
                fb_name,
            )
        if primary_provider == "groq" and settings.groq_api_key.get_secret_value().strip():
            return (
                ChatOpenAI(
                    model=fb_name,
                    api_key=settings.groq_api_key.get_secret_value().strip(),  # type: ignore[arg-type]
                    base_url="https://api.groq.com/openai/v1",
                    temperature=0.0,
                ),
                fb_name,
            )

    # Cross-provider fallback if a second distinct API key is configured
    if primary_provider != "anthropic" and settings.anthropic_api_key.get_secret_value().strip():
        return (
            ChatAnthropic(
                model_name=settings.scout_claude_model,
                api_key=settings.anthropic_api_key.get_secret_value().strip(),  # type: ignore[arg-type]
                temperature=0.0,
                max_tokens_to_sample=8192,
                timeout=settings.scout_http_read_timeout_sec,
                stop=None,
            ),
            settings.scout_claude_model,
        )
    if primary_provider != "openai" and settings.openai_api_key.get_secret_value().strip():
        return (
            ChatOpenAI(
                model=settings.scout_openai_model,
                api_key=settings.openai_api_key.get_secret_value().strip(),  # type: ignore[arg-type]
                temperature=0.0,
            ),
            settings.scout_openai_model,
        )
    if primary_provider != "gemini" and settings.resolved_gemini_api_key:
        return (
            ChatGoogleGenerativeAI(
                model=settings.scout_gemini_model,
                google_api_key=settings.resolved_gemini_api_key,
                temperature=0.0,
                max_output_tokens=_gemini_max_output_tokens(settings.scout_gemini_model),
            ),
            settings.scout_gemini_model,
        )
    return None, None


def build_model_client(mode: str, settings: Settings) -> ScoutModelClient:
    """Explicit mode gate: offline_demo -> ScriptedScoutModel; live_research -> Gemini/Claude/OpenAI/Groq.

    NEVER silently falls back from live_research to offline fixtures!
    """
    if mode == "offline_demo":
        return ScriptedScoutModel()
    if mode == "live_research":
        if not settings.scout_allow_live_research:
            raise ValueError(
                "Live Research mode is disabled in local settings (SCOUT_ALLOW_LIVE_RESEARCH=false)."
            )
        prov = settings.resolved_llm_provider
        fb_chat, fb_id = _build_optional_fallback_chat(prov, settings)
        if prov == "gemini":
            return GeminiScoutModel(settings, fallback_chat=fb_chat, fallback_model_id=fb_id)
        if prov == "openai":
            return OpenAIScoutModel(settings, fallback_chat=fb_chat, fallback_model_id=fb_id)
        if prov == "groq":
            return GroqScoutModel(settings, fallback_chat=fb_chat, fallback_model_id=fb_id)
        return AnthropicScoutModel(settings, fallback_chat=fb_chat, fallback_model_id=fb_id)
    raise ValueError(f"Unsupported execution mode: '{mode}'.")
