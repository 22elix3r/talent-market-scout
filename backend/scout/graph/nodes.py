"""Focused LangGraph nodes implementing the full Talent Market Scout execution lifecycle."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from scout import METHOD_VERSION
from scout.analysis.composer import compose_market_brief
from scout.analysis.metrics import compute_market_analysis
from scout.analysis.normalize import normalize_and_deduplicate
from scout.contracts.brief import MarketBrief, RunMode
from scout.contracts.graph_io import (
    ClarifyingQuestion,
    ExtractionRow,
    IntentDecision,
    PlanEdit,
    QARecord,
    SearchPlan,
    SearchToolArgs,
)
from scout.contracts.provider import NormalizedPosting, QueryAttemptRecord, RawPosting
from scout.exports.json_export import render_brief_json
from scout.exports.markdown_export import render_brief_markdown
from scout.graph.state import GraphRuntimeDeps, ScoutState, pack_analysis_batches
from scout.providers.base import (
    ProviderAuthError,
    ProviderCircuitOpenError,
    ProviderOutageError,
    ProviderQuotaExceededError,
    ProviderRateLimitError,
)
from scout.providers.llm import StageUsage
from scout.providers.markets import get_market_profile, resolve_location
from scout.providers.tools import query_fingerprint, validate_tool_call_against_plan

log = structlog.get_logger(__name__)


def _get_deps(config: RunnableConfig) -> GraphRuntimeDeps:
    deps = (config.get("configurable") or {}).get("deps")
    if isinstance(deps, GraphRuntimeDeps):
        return deps
    # LangGraph Studio / direct invocation fallback: construct safe offline_demo deps
    from scout.providers.fixtures import FixtureJobsProvider
    from scout.providers.llm import ScriptedScoutModel
    from scout.settings import get_settings

    settings = get_settings()
    return GraphRuntimeDeps(
        provider=FixtureJobsProvider(),
        model=ScriptedScoutModel(),
        settings=settings,
        sequential_analysis=settings.scout_sequential_analysis,
    )


async def _emit(
    deps: GraphRuntimeDeps,
    stage: str,
    message: str,
    detail: dict[str, Any] | None = None,
) -> None:
    if deps.emit_event is not None:
        await deps.emit_event(stage, message, detail or {})


async def _record_usage(
    deps: GraphRuntimeDeps,
    usage: StageUsage,
    provider_calls: int = 0,
    model_calls: int = 1,
) -> dict[str, Any]:
    entry = {
        "stage": usage.stage,
        "model_id": usage.model_id,
        "provider_calls": provider_calls,
        "model_calls": model_calls,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "estimated_cost_usd": usage.estimated_cost_usd,
        "latency_ms": usage.latency_ms,
        "schema_failed": usage.schema_failed,
        "retries_used": usage.retries_used,
    }
    if deps.persist_usage is not None:
        await deps.persist_usage(entry)
    return {
        "provider_calls": provider_calls,
        "model_calls": model_calls,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "estimated_cost_usd": usage.estimated_cost_usd,
        "retries_used": usage.retries_used,
        "schema_failures": 1 if usage.schema_failed else 0,
        "total_latency_ms": usage.latency_ms,
        "stage_latencies": [{"stage": usage.stage, "latency_ms": usage.latency_ms}],
    }


def _check_live_budget(state: ScoutState, deps: GraphRuntimeDeps) -> str | None:
    """Enforce per-run model call ceiling, per-run cost ceiling, and daily live spend ceiling."""
    if state.get("mode") != "live_research":
        return None
    usage = state.get("usage") or {}
    model_calls = int(usage.get("model_calls", 0))
    if model_calls >= deps.settings.scout_max_model_calls_per_run:
        return (
            f"Stopped before exceeding configured model call ceiling "
            f"({model_calls}/{deps.settings.scout_max_model_calls_per_run})."
        )
    run_cost = usage.get("estimated_cost_usd")
    if isinstance(run_cost, (int, float)):
        if run_cost >= deps.settings.scout_max_run_cost_usd:
            return (
                f"Stopped before exceeding per-run spend ceiling "
                f"(${run_cost:.2f}/${deps.settings.scout_max_run_cost_usd:.2f})."
            )
        if (deps.daily_live_spend_usd + run_cost) >= deps.settings.scout_max_daily_cost_usd:
            return (
                f"Stopped before exceeding daily live spend ceiling "
                f"(${deps.daily_live_spend_usd + run_cost:.2f}/"
                f"${deps.settings.scout_max_daily_cost_usd:.2f})."
            )
    return None


# ---------------------------------------------------------------------------
# Node 1: Interpret Request & Answers
# ---------------------------------------------------------------------------


async def interpret_request_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    await _emit(deps, "interpret", "Interpreting hiring request and scope constraints.")

    req = state.get("request") or {}
    qa_rows = [QARecord.model_validate(q) for q in (state.get("qa") or [])]
    clarification_round = int(state.get("clarification_round", 0))

    decision, usage = await deps.model.interpret_request(
        request_text=str(req.get("request_text", "")),
        constraints=dict(req.get("constraints") or {}),
        qa_history=qa_rows,
        clarification_round=clarification_round,
    )
    usage_delta = await _record_usage(deps, usage, provider_calls=0, model_calls=1)

    # Enforce precedence against explicit constraints: explicit > saved > market default
    if decision.status == "clear" and decision.location is not None:
        explicit_curr = (req.get("constraints") or {}).get("currency")
        saved_curr = (req.get("saved_preferences") or {}).get("default_currency")
        market = get_market_profile(decision.location.country_code)
        if explicit_curr in {"INR", "USD", "GBP", "CAD", "AUD"}:
            decision = decision.model_copy(
                update={"currency": explicit_curr, "currency_source": "explicit_request"}
            )
        elif saved_curr in {"INR", "USD", "GBP", "CAD", "AUD"}:
            decision = decision.model_copy(
                update={"currency": saved_curr, "currency_source": "saved_preference"}
            )
        else:
            decision = decision.model_copy(
                update={"currency": market.default_currency, "currency_source": "market_default"}
            )

        explicit_sen = (req.get("constraints") or {}).get("seniority")
        if explicit_sen and explicit_sen != "any":
            decision = decision.model_copy(update={"seniority": explicit_sen})
        explicit_wm = (req.get("constraints") or {}).get("work_mode")
        if explicit_wm and explicit_wm != "any":
            decision = decision.model_copy(update={"work_mode": explicit_wm})

    update: dict[str, Any] = {
        "intent": decision.model_dump(mode="json"),
        "assumptions": list(decision.assumptions),
        "usage": usage_delta,
        "node_trace": ["interpret_request"],
    }

    if decision.status == "needs_clarification":
        # Persist pending questions BEFORE entering the interrupt node!
        interrupt_id = f"clarify_{clarification_round + 1}_{uuid.uuid4().hex[:8]}"
        update["questions"] = [q.model_dump(mode="json") for q in decision.questions]
        update["pending_interrupt_id"] = interrupt_id
        update["pending_interrupt_kind"] = "clarification"
        update["outcome"] = "awaiting_answers"
        await _emit(
            deps,
            "awaiting_answers",
            f"Waiting for clarification ({len(decision.questions)} question(s)).",
            {"interrupt_id": interrupt_id, "question_count": len(decision.questions)},
        )
    elif decision.status in {"blocked_unsupported", "still_ambiguous"}:
        update["questions"] = []
        update["pending_interrupt_id"] = None
        update["pending_interrupt_kind"] = None
        update["outcome"] = "blocked_request"
        update["outcome_detail"] = decision.blocking_reason
        await _emit(
            deps,
            "blocked_request",
            decision.blocking_reason or "Request requires revision before searching.",
        )
    else:
        update["questions"] = []
        update["pending_interrupt_id"] = None
        update["pending_interrupt_kind"] = None
        loc_disp = decision.location.normalized_display if decision.location else ""
        await _emit(
            deps,
            "interpret",
            f"Resolved scope: {decision.normalized_role} in {loc_disp} ({decision.currency}).",
            {
                "role": decision.normalized_role,
                "location": loc_disp,
                "currency": decision.currency,
            },
        )

    return update


# ---------------------------------------------------------------------------
# Node 2: Clarification Interrupt (zero side effects before interrupt!)
# ---------------------------------------------------------------------------


async def clarify_interrupt_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    """Pause the graph cleanly using LangGraph interrupt() and resume with validated answers."""
    questions_raw = list(state.get("questions") or [])
    interrupt_id = state.get("pending_interrupt_id") or f"clarify_{uuid.uuid4().hex[:8]}"
    round_num = int(state.get("clarification_round", 0)) + 1

    # Pause execution here — on resume via Command(resume=answers), this returns `answers`
    resumed_payload = interrupt(
        {
            "kind": "clarification",
            "interrupt_id": interrupt_id,
            "round": round_num,
            "questions": questions_raw,
        }
    )

    answers_map: dict[str, str] = {}
    if isinstance(resumed_payload, dict):
        raw_ans = resumed_payload.get("answers", resumed_payload)
        if isinstance(raw_ans, dict):
            answers_map = {str(k): str(v).strip() for k, v in raw_ans.items()}

    existing_qa = list(state.get("qa") or [])
    valid_qids = {str(q.get("question_id")): q for q in questions_raw}

    # Validate question IDs and append answered records in order
    for q_dict in questions_raw:
        q = ClarifyingQuestion.model_validate(q_dict)
        ans = answers_map.get(q.question_id, "").strip()
        existing_qa.append(
            QARecord(
                round_number=round_num,
                question_id=q.question_id,
                prompt=q.prompt,
                answer=ans,
                accepted=bool(ans),
            ).model_dump(mode="json")
        )

    # Preserve any free-form answer keyed by field_name if caller used field_name
    for key, val in answers_map.items():
        if key not in valid_qids and val:
            existing_qa.append(
                QARecord(
                    round_number=round_num,
                    question_id=key,
                    prompt=f"Additional clarification ({key})",
                    answer=val,
                    accepted=True,
                ).model_dump(mode="json")
            )

    return {
        "qa": existing_qa,
        "clarification_round": round_num,
        "questions": [],
        "pending_interrupt_id": None,
        "pending_interrupt_kind": None,
        "outcome": "running",
        "node_trace": ["clarify_interrupt"],
    }


# ---------------------------------------------------------------------------
# Node 3: Blocked Request Return
# ---------------------------------------------------------------------------


async def blocked_return_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    detail = state.get("outcome_detail") or "Please refine your hiring request and try again."
    await _emit(deps, "blocked_request", detail)
    return {
        "outcome": "blocked_request",
        "outcome_detail": detail,
        "node_trace": ["blocked_return"],
    }


# ---------------------------------------------------------------------------
# Node 4: Draft Bounded Search Plan
# ---------------------------------------------------------------------------


async def draft_plan_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    intent = IntentDecision.model_validate(state["intent"])
    req = state.get("request") or {}
    constraints = req.get("constraints") or {}
    saved_prefs = req.get("saved_preferences") or {}

    explicit_lookback = constraints.get("lookback_days")
    saved_lookback = saved_prefs.get("default_lookback_days")
    if explicit_lookback is not None:
        lookback_days = int(explicit_lookback)
        lookback_locked = True
    elif saved_lookback is not None:
        lookback_days = int(saved_lookback)
        lookback_locked = False
    else:
        lookback_days = deps.settings.scout_default_lookback_days
        lookback_locked = False

    target_postings = int(
        constraints.get("target_relevant_postings") or deps.settings.scout_default_target_postings
    )
    max_pages_per_round = int(
        constraints.get("max_pages_per_round") or deps.settings.scout_max_pages_per_round
    )

    plan, usage = await deps.model.draft_search_plan(
        intent=intent,
        lookback_days=lookback_days,
        target_postings=target_postings,
        page_size=deps.settings.scout_default_page_size,
        max_pages_per_round=max_pages_per_round,
        max_expansions=deps.settings.scout_max_expansions,
        lookback_locked=lookback_locked,
    )
    usage_delta = await _record_usage(deps, usage, provider_calls=0, model_calls=1)

    include_kws = [
        str(k).strip() for k in (constraints.get("include_keywords") or []) if str(k).strip()
    ][:10]
    exclude_kws = [
        str(k).strip() for k in (constraints.get("exclude_keywords") or []) if str(k).strip()
    ][:10]
    plan_updates: dict[str, Any] = {
        "include_keywords": include_kws,
        "exclude_keywords": exclude_kws,
    }
    review_enabled = bool(req.get("review_plan_before_search", False))
    if not review_enabled:
        plan_updates["approved"] = True
    plan = plan.model_copy(update=plan_updates)

    plan_assumptions: list[str] = []
    if include_kws:
        plan_assumptions.append(
            f"Local keyword filter: required at least one of ({', '.join(include_kws)}) in posting title or snippet."
        )
    if exclude_kws:
        plan_assumptions.append(
            f"Local keyword filter: excluded postings matching ({', '.join(exclude_kws)}) in title or snippet."
        )

    out: dict[str, Any] = {
        "plan": plan.model_dump(mode="json"),
        "expansions": 0,
        "expansions_performed": [],
        "allowed_variants": [plan.primary_query],
        "effective_lookback_days": plan.lookback_days,
        "lookback_days_requested": plan.lookback_days,
        "search_exhausted": False,
        "assumptions": plan_assumptions,
        "usage": usage_delta,
        "node_trace": ["draft_plan"],
    }

    if review_enabled:
        interrupt_id = f"review_{uuid.uuid4().hex[:8]}"
        out["pending_interrupt_id"] = interrupt_id
        out["pending_interrupt_kind"] = "plan_review"
        out["outcome"] = "awaiting_approval"
        await _emit(
            deps,
            "awaiting_approval",
            f"Search plan ready for review: {plan.primary_query} in {plan.location_display} "
            f"(target {plan.target_relevant_postings} ads, {plan.lookback_days}d window).",
            {"interrupt_id": interrupt_id},
        )
    else:
        await _emit(
            deps,
            "draft_plan",
            f"Drafted search plan: {plan.primary_query} in {plan.location_display} "
            f"({plan.lookback_days}d window, target {plan.target_relevant_postings} relevant ads).",
        )
    return out


# ---------------------------------------------------------------------------
# Node 5: Plan Review Interrupt (Second HITL Pause)
# ---------------------------------------------------------------------------


async def review_interrupt_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    """Second LangGraph interrupt() allowing user approval, inline edits or cancellation."""
    plan = SearchPlan.model_validate(state["plan"])
    interrupt_id = state.get("pending_interrupt_id") or f"review_{uuid.uuid4().hex[:8]}"

    resumed_payload = interrupt(
        {
            "kind": "plan_review",
            "interrupt_id": interrupt_id,
            "plan": plan.model_dump(mode="json"),
        }
    )

    raw_edit = (
        resumed_payload.get("plan_edit", resumed_payload)
        if isinstance(resumed_payload, dict)
        else {"action": "approve"}
    )
    edit = PlanEdit.model_validate(raw_edit or {"action": "approve"})

    if edit.action == "cancel":
        return {
            "pending_interrupt_id": None,
            "pending_interrupt_kind": None,
            "outcome": "cancelled",
            "outcome_detail": "Search cancelled during plan review.",
            "node_trace": ["review_interrupt"],
        }

    edits_applied: list[str] = []
    updates: dict[str, Any] = {"approved": True}
    invalidate_queries = False

    if edit.primary_query and edit.primary_query.strip() != plan.primary_query:
        new_primary = edit.primary_query.strip()
        updates["primary_query"] = new_primary
        variants = [new_primary] + [
            v
            for v in (edit.title_variants or plan.title_variants)
            if v.lower() != new_primary.lower()
        ]
        updates["title_variants"] = variants[:5]
        edits_applied.append(f"Changed primary query: '{plan.primary_query}' -> '{new_primary}'")
        invalidate_queries = True

    if edit.title_variants is not None:
        cleaned_variants = [v.strip() for v in edit.title_variants if v.strip()]
        if cleaned_variants and cleaned_variants != plan.title_variants:
            updates["title_variants"] = cleaned_variants[:5]
            if "primary_query" not in updates:
                updates["primary_query"] = cleaned_variants[0]
            edits_applied.append(f"Updated title variants: {', '.join(cleaned_variants[:5])}")

    if edit.location_display and edit.location_display.strip() != plan.location_display:
        loc_obj, _choices = resolve_location(edit.location_display.strip(), allow_state_wide=True)
        if loc_obj is None or loc_obj.country_code == "unsupported":
            raise ValueError(
                f"Edited location '{edit.location_display}' is unsupported or unrecognized. "
                "Specify a valid India, US, UK, Canada, or Australia city/region."
            )
        new_loc_query = loc_obj.city or loc_obj.state_or_region or loc_obj.country_name
        updates["country_code"] = loc_obj.country_code
        updates["location_display"] = loc_obj.normalized_display
        updates["location_query"] = new_loc_query
        updates["currency"] = get_market_profile(loc_obj.country_code).default_currency
        edits_applied.append(
            f"Changed location: '{plan.location_display}' -> '{loc_obj.normalized_display}' "
            "(dependent queries reset)"
        )
        invalidate_queries = True

    if edit.lookback_days is not None and edit.lookback_days != plan.lookback_days:
        updates["lookback_days"] = edit.lookback_days
        updates["max_lookback_days"] = (
            edit.lookback_days if edit.lock_lookback else max(60, edit.lookback_days)
        )
        edits_applied.append(
            f"Changed lookback window: {plan.lookback_days}d -> {edit.lookback_days}d"
        )

    if edit.lock_lookback is not None:
        updates["lookback_locked"] = edit.lock_lookback
        if edit.lock_lookback:
            updates["max_lookback_days"] = updates.get("lookback_days", plan.lookback_days)
            edits_applied.append("Locked lookback window against automatic expansion")

    if (
        edit.target_relevant_postings is not None
        and edit.target_relevant_postings != plan.target_relevant_postings
    ):
        updates["target_relevant_postings"] = edit.target_relevant_postings
        edits_applied.append(
            f"Changed target postings: {plan.target_relevant_postings} -> "
            f"{edit.target_relevant_postings}"
        )

    if edit.max_provider_calls is not None and edit.max_provider_calls != plan.max_provider_calls:
        updates["max_provider_calls"] = edit.max_provider_calls
        updates["estimated_call_budget"] = edit.max_provider_calls
        edits_applied.append(
            f"Changed provider call budget: {plan.max_provider_calls} -> {edit.max_provider_calls}"
        )

    if edit.include_keywords is not None:
        cleaned_inc = [k.strip() for k in edit.include_keywords if k.strip()][:10]
        if cleaned_inc != plan.include_keywords:
            updates["include_keywords"] = cleaned_inc
            edits_applied.append(
                "Updated required local keywords: "
                + (", ".join(cleaned_inc) if cleaned_inc else "none")
            )

    if edit.exclude_keywords is not None:
        cleaned_exc = [k.strip() for k in edit.exclude_keywords if k.strip()][:10]
        if cleaned_exc != plan.exclude_keywords:
            updates["exclude_keywords"] = cleaned_exc
            edits_applied.append(
                "Updated excluded local keywords: "
                + (", ".join(cleaned_exc) if cleaned_exc else "none")
            )

    updates["user_edits_applied"] = list(plan.user_edits_applied) + edits_applied
    updated_plan = plan.model_copy(update=updates)

    result: dict[str, Any] = {
        "plan": updated_plan.model_dump(mode="json"),
        "allowed_variants": [updated_plan.primary_query],
        "effective_lookback_days": updated_plan.lookback_days,
        "lookback_days_requested": updated_plan.lookback_days,
        "pending_interrupt_id": None,
        "pending_interrupt_kind": None,
        "outcome": "running",
        "node_trace": ["review_interrupt"],
    }
    if invalidate_queries:
        result["attempted_fingerprints"] = []
        result["search_log"] = []
    return result


# ---------------------------------------------------------------------------
# Node 6: Model Selects Search Tool Call (with 1 corrective turn)
# ---------------------------------------------------------------------------


async def select_search_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    if deps.is_cancelled is not None and await deps.is_cancelled():
        return {"outcome": "cancelled", "pending_tool_call": None, "node_trace": ["select_search"]}

    budget_stop = _check_live_budget(state, deps)
    if budget_stop:
        await _emit(deps, "budget_stop", budget_stop)
        return {
            "pending_tool_call": None,
            "search_exhausted": True,
            "warnings": [budget_stop],
            "node_trace": ["select_search"],
        }

    plan = SearchPlan.model_validate(state["plan"])
    allowed_variants = list(state.get("allowed_variants") or [plan.primary_query])
    effective_lookback = int(state.get("effective_lookback_days") or plan.lookback_days)
    round_index = int(state.get("expansions", 0))
    attempted_fps = set(state.get("attempted_fingerprints") or [])
    usage_now = state.get("usage") or {}
    provider_calls_used = int(usage_now.get("provider_calls", 0))
    relevant_so_far = int(state.get("relevant_count", 0))

    # Provide compact query outcomes ONLY (never raw descriptions!)
    attempted_summary = [
        {
            "query": entry.get("query"),
            "location": entry.get("location"),
            "max_days_old": entry.get("max_days_old"),
            "page": entry.get("page"),
            "status": entry.get("status"),
            "new_unique_count": entry.get("new_unique_count", 0),
            "has_more_pages": entry.get("has_more_pages", False),
        }
        for entry in (state.get("search_log") or [])
    ]

    feedback: str | None = None
    total_usage_updates: list[dict[str, Any]] = []

    for attempt in range(2):
        proposal = await deps.model.select_search_tool_call(
            plan=plan,
            allowed_variants=allowed_variants,
            effective_lookback_days=effective_lookback,
            round_index=round_index,
            attempted_summary=attempted_summary,
            relevant_so_far=relevant_so_far,
            corrective_feedback=feedback,
        )
        u_delta = await _record_usage(deps, proposal.usage, provider_calls=0, model_calls=1)
        total_usage_updates.append(u_delta)

        if proposal.tool_name == "__no_more_calls__":
            return {
                "pending_tool_call": None,
                "usage": _sum_usage_deltas(total_usage_updates),
                "node_trace": ["select_search"],
            }

        provider_id = deps.provider.contract.provider_id
        validated_args, rejection_reason = validate_tool_call_against_plan(
            tool_name=proposal.tool_name,
            raw_args=proposal.args,
            plan=plan,
            allowed_variants=allowed_variants,
            effective_lookback_days=effective_lookback,
            attempted_fingerprints=attempted_fps,
            provider_calls_used=provider_calls_used,
            max_provider_calls=plan.max_provider_calls,
            provider_id=provider_id,
        )
        if validated_args is not None:
            fp = query_fingerprint(validated_args, provider_id=provider_id)
            return {
                "pending_tool_call": {
                    "call_id": proposal.call_id,
                    "tool_name": "search_jobs",
                    "fingerprint": fp,
                    "args": validated_args.model_dump(mode="json"),
                },
                "usage": _sum_usage_deltas(total_usage_updates),
                "node_trace": ["select_search"],
            }

        feedback = (
            f"Your tool call was rejected by server policy: {rejection_reason}. "
            f"Choose a valid unattempted `search_jobs` call inside country='{plan.country_code}', "
            f"location='{plan.location_query}', allowed variants={allowed_variants}, "
            f"max_days_old<={effective_lookback}, page<={plan.max_pages_per_round}."
        )
        await _emit(
            deps,
            "select_search",
            f"Rejected invalid tool call on attempt {attempt + 1}: {rejection_reason}",
            {"rejected_tool": proposal.tool_name},
        )

    # Still invalid after corrective turn -> surface explicit planning failure, never fabricate search!
    return {
        "pending_tool_call": None,
        "outcome": "failed",
        "outcome_detail": f"Model failed to produce a valid in-scope search tool call after correction: {feedback}",
        "usage": _sum_usage_deltas(total_usage_updates),
        "warnings": [f"Search planning failed: {feedback}"],
        "node_trace": ["select_search"],
    }


def _sum_usage_deltas(deltas: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "provider_calls": 0,
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_usd": 0.0,
        "retries_used": 0,
        "schema_failures": 0,
        "total_latency_ms": 0,
        "stage_latencies": [],
    }
    for d in deltas:
        for k in (
            "provider_calls",
            "model_calls",
            "input_tokens",
            "output_tokens",
            "retries_used",
            "schema_failures",
            "total_latency_ms",
        ):
            out[k] += int(d.get(k, 0))
        if out["estimated_cost_usd"] is None or d.get("estimated_cost_usd") is None:
            out["estimated_cost_usd"] = None
        else:
            out["estimated_cost_usd"] = round(
                float(out["estimated_cost_usd"]) + float(d.get("estimated_cost_usd", 0.0)), 6
            )
        out["stage_latencies"].extend(d.get("stage_latencies", []))
    return out


# ---------------------------------------------------------------------------
# Node 7: Validate & Execute Search Tool Call
# ---------------------------------------------------------------------------


async def execute_search_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    if deps.is_cancelled is not None and await deps.is_cancelled():
        return {"outcome": "cancelled", "pending_tool_call": None, "node_trace": ["execute_search"]}

    pending = state.get("pending_tool_call")
    if not pending:
        return {"pending_tool_call": None, "node_trace": ["execute_search"]}

    call_id = str(pending["call_id"])
    fp = str(pending["fingerprint"])
    args = SearchToolArgs.model_validate(pending["args"])
    round_index = int(state.get("expansions", 0))
    provider_id = deps.provider.contract.provider_id
    as_of = datetime.fromisoformat(state["as_of"]) if state.get("as_of") else datetime.now(UTC)

    # Idempotency check across crash/restart: never reissue a recorded successful live search call!
    cached_attempt = (
        await deps.lookup_search_attempt(fp) if deps.lookup_search_attempt is not None else None
    )
    if cached_attempt is not None:
        await _emit(
            deps,
            "execute_search",
            f"Reused persisted search result for '{args.query}' page {args.page} (no duplicate call).",
        )
        search_log = list(state.get("search_log") or [])
        search_log.append(cached_attempt["attempt_record"])
        attempted_fps = list(state.get("attempted_fingerprints") or [])
        if fp not in attempted_fps:
            attempted_fps.append(fp)
        return {
            "pending_tool_call": None,
            "search_log": search_log,
            "attempted_fingerprints": attempted_fps,
            "last_page_has_more": bool(
                cached_attempt["attempt_record"].get("has_more_pages", False)
            ),
            "node_trace": ["execute_search"],
        }

    # Respect approved max_rows_per_run bound even across retries/resumes
    req = state.get("request") or {}
    max_rows = int(req.get("max_rows_per_run") or deps.settings.scout_max_rows_per_run)
    raw_rows_so_far = int(state.get("raw_rows_fetched", 0))
    remaining_rows = max(0, max_rows - raw_rows_so_far)
    if remaining_rows == 0:
        await _emit(
            deps,
            "execute_search",
            f"Row cap reached ({raw_rows_so_far}/{max_rows}); skipping additional provider fetch.",
        )
        return {
            "pending_tool_call": None,
            "search_exhausted": True,
            "last_page_has_more": False,
            "node_trace": ["execute_search"],
        }
    effective_page_size = min(args.page_size, remaining_rows)

    search_log = list(state.get("search_log") or [])
    attempted_fps = list(state.get("attempted_fingerprints") or [])
    if fp not in attempted_fps:
        attempted_fps.append(fp)

    # Resolve cursor from prior page in search_log for cursor-paginated providers (e.g. Headcount Labs)
    prior_cursor: str | None = None
    if args.page > 1:
        for entry in reversed(search_log):
            entry_provider = str(entry.get("provider") or provider_id)
            if (
                entry_provider == provider_id
                and str(entry.get("query", "")).strip().lower() == args.query.strip().lower()
                and int(entry.get("max_days_old", 0)) == args.max_days_old
                and int(entry.get("page", 0)) == args.page - 1
                and entry.get("status") == "ok"
            ):
                nc = entry.get("next_cursor")
                if isinstance(nc, str) and nc.strip():
                    prior_cursor = nc.strip()
                break

    await _emit(
        deps,
        "execute_search",
        f"Searching {args.location} via {deps.provider.contract.display_name} for '{args.query}' "
        f"(page {args.page}, last {args.max_days_old}d)…",
        {
            "provider": provider_id,
            "query": args.query,
            "location": args.location,
            "page": args.page,
        },
    )

    pages_fetched = int(state.get("pages_fetched", 0))
    failed_pages = int(state.get("failed_pages", 0))

    try:
        page_result = await deps.provider.search_page(
            country=args.country,
            query=args.query,
            location=args.location,
            max_days_old=args.max_days_old,
            page=args.page,
            page_size=effective_page_size,
            query_fingerprint=fp,
            cursor=prior_cursor,
            as_of=as_of,
        )
    except ProviderAuthError as exc:
        failed_pages += 1
        attempt_rec = QueryAttemptRecord(
            call_id=call_id,
            fingerprint=fp,
            provider=provider_id,
            round_index=round_index,
            country=args.country,
            query=args.query,
            location=args.location,
            max_days_old=args.max_days_old,
            page=args.page,
            page_size=effective_page_size,
            status="fatal_error",
            cursor_used=prior_cursor,
            error_detail=exc.message,
        )
        search_log.append(attempt_rec.model_dump(mode="json"))
        await _emit(deps, "error", exc.message, {"error_code": exc.error_code, "provider": provider_id})
        return {
            "pending_tool_call": None,
            "search_log": search_log,
            "attempted_fingerprints": attempted_fps,
            "failed_pages": failed_pages,
            "outcome": "failed",
            "outcome_detail": exc.message,
            "last_search_error": {"error_code": exc.error_code, "message": exc.message},
            "usage": {"provider_calls": 1},
            "node_trace": ["execute_search"],
        }
    except ProviderQuotaExceededError as exc:
        failed_pages += 1
        attempt_rec = QueryAttemptRecord(
            call_id=call_id,
            fingerprint=fp,
            provider=provider_id,
            round_index=round_index,
            country=args.country,
            query=args.query,
            location=args.location,
            max_days_old=args.max_days_old,
            page=args.page,
            page_size=effective_page_size,
            status="fatal_error",
            cursor_used=prior_cursor,
            quota_telemetry=dict(exc.quota_telemetry),
            error_detail=exc.message,
        )
        search_log.append(attempt_rec.model_dump(mode="json"))
        if pages_fetched == 0:
            await _emit(
                deps,
                "error",
                exc.message,
                {"error_code": exc.error_code, "provider": provider_id},
            )
            return {
                "pending_tool_call": None,
                "search_log": search_log,
                "attempted_fingerprints": attempted_fps,
                "failed_pages": failed_pages,
                "outcome": "failed",
                "outcome_detail": exc.message,
                "last_search_error": {"error_code": exc.error_code, "message": exc.message},
                "usage": {"provider_calls": 1},
                "node_trace": ["execute_search"],
            }
        warn = (
            f"Search page {args.page} for '{args.query}' stopped because "
            f"{deps.provider.contract.display_name} quota was exhausted ({exc.message}); "
            "continuing with previously verified postings (no automatic source switch)."
        )
        await _emit(deps, "execute_search", warn, {"error_code": exc.error_code, "provider": provider_id})
        return {
            "pending_tool_call": None,
            "search_log": search_log,
            "attempted_fingerprints": attempted_fps,
            "failed_pages": failed_pages,
            "search_exhausted": True,
            "last_page_has_more": False,
            "warnings": [warn],
            "usage": {"provider_calls": 1},
            "node_trace": ["execute_search"],
        }
    except (ProviderRateLimitError, ProviderOutageError, ProviderCircuitOpenError) as exc:
        failed_pages += 1
        attempt_rec = QueryAttemptRecord(
            call_id=call_id,
            fingerprint=fp,
            provider=provider_id,
            round_index=round_index,
            country=args.country,
            query=args.query,
            location=args.location,
            max_days_old=args.max_days_old,
            page=args.page,
            page_size=effective_page_size,
            status="retryable_error",
            cursor_used=prior_cursor,
            error_detail=exc.message,
        )
        search_log.append(attempt_rec.model_dump(mode="json"))
        if pages_fetched == 0:
            # Total provider failure: exit to recoverable error state (NEVER empty-market brief!)
            await _emit(
                deps,
                "retryable_error",
                exc.message,
                {"error_code": exc.error_code, "provider": provider_id},
            )
            return {
                "pending_tool_call": None,
                "search_log": search_log,
                "attempted_fingerprints": attempted_fps,
                "failed_pages": failed_pages,
                "outcome": "retryable_error",
                "outcome_detail": exc.message,
                "last_search_error": {"error_code": exc.error_code, "message": exc.message},
                "usage": {"provider_calls": 1, "retries_used": 1},
                "node_trace": ["execute_search"],
            }
        # Partial fetch: preserve already-collected pages and record explicit warning
        warn = (
            f"Search page {args.page} for '{args.query}' failed ({exc.error_code}: {exc.message}); "
            "continuing with previously verified postings."
        )
        await _emit(deps, "execute_search", warn)
        return {
            "pending_tool_call": None,
            "search_log": search_log,
            "attempted_fingerprints": attempted_fps,
            "failed_pages": failed_pages,
            "last_page_has_more": False,
            "warnings": [warn],
            "usage": {"provider_calls": 1, "retries_used": 1},
            "node_trace": ["execute_search"],
        }

    # Successful page fetch
    pages_fetched += 1
    raw_count = len(page_result.raw_postings)
    status_str = "ok" if raw_count > 0 else "empty"
    attempt_rec = QueryAttemptRecord(
        call_id=call_id,
        fingerprint=fp,
        provider=provider_id,
        round_index=round_index,
        country=args.country,
        query=args.query,
        location=args.location,
        max_days_old=args.max_days_old,
        page=args.page,
        page_size=effective_page_size,
        status=status_str,  # type: ignore[arg-type]
        raw_count=raw_count,
        invalid_count=page_result.invalid_row_count,
        total_reported_count=page_result.total_reported_count,
        has_more_pages=page_result.has_more_pages,
        cursor_used=prior_cursor,
        next_cursor=page_result.next_cursor,
        snapshot_watermark=page_result.snapshot_watermark,
        quota_telemetry=dict(page_result.quota_telemetry),
        latency_ms=page_result.latency_ms,
        retries_used=page_result.retries_used,
    )
    attempt_dict = attempt_rec.model_dump(mode="json")
    search_log.append(attempt_dict)

    if deps.save_search_attempt is not None:
        await deps.save_search_attempt(call_id, fp, {"attempt_record": attempt_dict})

    warnings_out: list[str] = []
    if page_result.quarantined_fields:
        warnings_out.append(
            f"Provider schema quarantine: ignored unrecognized fields "
            f"{', '.join(page_result.quarantined_fields[:6])}."
        )

    usage_delta = await _record_usage(
        deps,
        StageUsage(
            stage="execute_search",
            model_id="provider",
            latency_ms=page_result.latency_ms,
            estimated_cost_usd=0.0,
            retries_used=page_result.retries_used,
        ),
        provider_calls=1,
        model_calls=0,
    )

    # Pass raw rows transiently on pending_tool_call payload for normalize_dedupe, which clears it
    return {
        "pending_tool_call": {
            "call_id": call_id,
            "raw_postings": [r.model_dump(mode="json") for r in page_result.raw_postings],
            "invalid_row_count": page_result.invalid_row_count,
        },
        "search_log": search_log,
        "attempted_fingerprints": attempted_fps,
        "pages_fetched": pages_fetched,
        "raw_rows_fetched": int(state.get("raw_rows_fetched", 0))
        + raw_count
        + page_result.invalid_row_count,
        "invalid_rows_dropped": int(state.get("invalid_rows_dropped", 0))
        + page_result.invalid_row_count,
        "truncated_retrieval": bool(
            state.get("truncated_retrieval", False) or page_result.truncated_or_capped
        ),
        "last_page_has_more": page_result.has_more_pages,
        "warnings": warnings_out,
        "usage": usage_delta,
        "node_trace": ["execute_search"],
    }


# ---------------------------------------------------------------------------
# Node 8: Normalize, Deduplicate & Pack Token-Budgeted Batches
# ---------------------------------------------------------------------------


async def normalize_dedupe_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    pending = state.get("pending_tool_call") or {}
    raw_dicts = pending.get("raw_postings") or []
    raw_postings = [RawPosting.model_validate(r) for r in raw_dicts]

    plan = SearchPlan.model_validate(state["plan"])
    as_of = datetime.fromisoformat(state["as_of"]) if state.get("as_of") else datetime.now(UTC)
    effective_lookback = int(state.get("effective_lookback_days") or plan.lookback_days)
    round_index = int(state.get("expansions", 0))

    existing_postings = {
        pid: NormalizedPosting.model_validate(p) for pid, p in (state.get("postings") or {}).items()
    }

    merged_postings, new_candidate_ids, invalid_extra, dup_count, dup_records = (
        normalize_and_deduplicate(
            raw_postings=raw_postings,
            existing_postings=existing_postings,
            plan=plan,
            as_of=as_of,
            effective_lookback_days=effective_lookback,
            query_round=round_index,
        )
    )

    # Persist newly added normalized observations outside graph checkpoint if DB callback attached
    if deps.persist_observations is not None and new_candidate_ids:
        await deps.persist_observations([merged_postings[pid] for pid in new_candidate_ids])

    # Update latest search_log entry with duplicate/unique counts
    search_log = list(state.get("search_log") or [])
    if search_log:
        last_entry = dict(search_log[-1])
        last_entry["duplicate_count"] = dup_count
        last_entry["new_unique_count"] = len(new_candidate_ids)
        last_entry["invalid_count"] = int(last_entry.get("invalid_count", 0)) + invalid_extra
        search_log[-1] = last_entry

    # Pack new candidates into token-budgeted batches (<=25 per batch)
    batches = pack_analysis_batches(
        new_candidate_ids,
        merged_postings,
        max_batch_size=deps.settings.scout_batch_size,
        token_budget=deps.settings.scout_batch_token_budget,
    )

    all_dups = list(state.get("duplicate_records") or [])
    all_dups.extend(d.model_dump(mode="json") for d in dup_records)

    await _emit(
        deps,
        "normalize_dedupe",
        f"Searching {plan.location_display} · {len(merged_postings)} unique ads "
        f"({len(new_candidate_ids)} new to analyze in {len(batches)} batch(es), "
        f"{dup_count} duplicate(s) collapsed).",
        {
            "unique_total": len(merged_postings),
            "new_candidates": len(new_candidate_ids),
            "batch_count": len(batches),
        },
    )

    return {
        "pending_tool_call": None,
        "postings": {pid: p.model_dump(mode="json") for pid, p in merged_postings.items()},
        "duplicate_records": all_dups,
        "new_ids": new_candidate_ids,
        "pending_batches": batches,
        "search_log": search_log,
        "invalid_rows_dropped": int(state.get("invalid_rows_dropped", 0)) + invalid_extra,
        "duplicate_rows_collapsed": int(state.get("duplicate_rows_collapsed", 0)) + dup_count,
        "node_trace": ["normalize_dedupe"],
    }


# ---------------------------------------------------------------------------
# Node 9a: Parallel Batch Analysis Worker (invoked via LangGraph Send API)
# ---------------------------------------------------------------------------


async def _run_one_batch(
    deps: GraphRuntimeDeps,
    plan: SearchPlan,
    batch_postings: list[NormalizedPosting],
    batch_index: int,
    total_batches: int,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], list[str]]:
    """Analyze one batch, verify IDs, split-retry failures gracefully and never leak raw exceptions."""
    expected_ids = [p.posting_id for p in batch_postings]
    posting_by_id = {p.posting_id: p for p in batch_postings}
    warnings_out: list[str] = []
    usage_deltas: list[dict[str, Any]] = []
    collected: dict[str, ExtractionRow] = {}
    initial_failed = False

    await _emit(
        deps,
        "analyze_batch",
        f"Checking skills & pay · batch {batch_index} of {total_batches} ({len(batch_postings)} ads).",
        {"batch_index": batch_index, "total_batches": total_batches, "count": len(batch_postings)},
    )

    async with deps.batch_semaphore:
        try:
            batch_res, u1 = await deps.model.analyze_batch(
                role_criteria=plan.primary_query,
                location_display=plan.location_display,
                seniority=plan.seniority,
                work_mode=plan.work_mode,
                postings=batch_postings,
            )
            usage_deltas.append(await _record_usage(deps, u1, model_calls=1))
            for row in batch_res.rows:
                if row.posting_id in posting_by_id and row.posting_id not in collected:
                    collected[row.posting_id] = row
        except Exception as exc:
            initial_failed = True
            log.warning(
                "batch_extraction_failed",
                batch_index=batch_index,
                total_batches=total_batches,
                batch_size=len(batch_postings),
                error_type=type(exc).__name__,
                error=str(exc)[:500],
            )
            usage_deltas.append(
                await _record_usage(
                    deps,
                    StageUsage(
                        stage="analyze_batch",
                        model_id=deps.model.model_id,
                        schema_failed=True,
                    ),
                    model_calls=1,
                )
            )

        # Retry missing IDs gracefully. When the initial call failed on a multi-row batch
        # (for example due to output-length truncation or one malformed row), split into
        # smaller sub-batches so valid rows are recovered cleanly.
        missing_ids = [pid for pid in expected_ids if pid not in collected]
        if missing_ids:
            missing_postings = [posting_by_id[pid] for pid in missing_ids]
            retry_queue: list[list[NormalizedPosting]]
            if initial_failed and len(missing_postings) > 1:
                mid = (len(missing_postings) + 1) // 2
                retry_queue = [missing_postings[:mid], missing_postings[mid:]]
            else:
                retry_queue = [missing_postings]

            max_retry_calls = 4
            retry_calls_used = 0
            while retry_queue and retry_calls_used < max_retry_calls:
                chunk = retry_queue.pop(0)
                chunk = [p for p in chunk if p.posting_id not in collected]
                if not chunk:
                    continue
                retry_calls_used += 1
                try:
                    retry_res, u2 = await deps.model.analyze_batch(
                        role_criteria=plan.primary_query,
                        location_display=plan.location_display,
                        seniority=plan.seniority,
                        work_mode=plan.work_mode,
                        postings=chunk,
                    )
                    u2.retries_used += 1
                    usage_deltas.append(await _record_usage(deps, u2, model_calls=1))
                    for row in retry_res.rows:
                        if row.posting_id in posting_by_id and row.posting_id not in collected:
                            collected[row.posting_id] = row.model_copy(
                                update={"extraction_status": "repaired"}
                            )
                except Exception as exc:
                    log.warning(
                        "batch_extraction_retry_failed",
                        batch_index=batch_index,
                        chunk_size=len(chunk),
                        retry_calls_used=retry_calls_used,
                        error_type=type(exc).__name__,
                        error=str(exc)[:500],
                    )
                    usage_deltas.append(
                        await _record_usage(
                            deps,
                            StageUsage(
                                stage="analyze_batch",
                                model_id=deps.model.model_id,
                                retries_used=1,
                                schema_failed=True,
                            ),
                            model_calls=1,
                        )
                    )
                    # Bisect failing multi-row chunks while retry budget remains
                    if len(chunk) > 1 and (retry_calls_used + len(retry_queue) + 1) <= max_retry_calls:
                        mid = (len(chunk) + 1) // 2
                        retry_queue.append(chunk[:mid])
                        retry_queue.append(chunk[mid:])

    # Explicitly account for any still-unprocessed rows with plain-language messaging
    still_missing = [pid for pid in expected_ids if pid not in collected]
    for pid in still_missing:
        collected[pid] = ExtractionRow(
            posting_id=pid,
            relevance="uncertain",
            relevance_reason="Could not be analyzed automatically after retry; excluded from metrics.",
            exclusion_category="none",
            extraction_status="unprocessed",
            extraction_warnings=["Automatic analysis did not complete for this posting."],
        )
    if still_missing:
        warnings_out.append(
            f"{len(still_missing)} posting(s) could not be analyzed after automatic retry and "
            "were left unprocessed; high confidence is capped at Medium."
        )

    serialized = {pid: row.model_dump(mode="json") for pid, row in collected.items()}
    if deps.persist_extractions is not None and serialized:
        await deps.persist_extractions(list(serialized.values()))

    return serialized, _sum_usage_deltas(usage_deltas), warnings_out


async def analyze_batch_node(batch_input: dict[str, Any], config: RunnableConfig) -> dict[str, Any]:
    """Worker node targeted by LangGraph Send API for bounded parallel extraction."""
    deps = _get_deps(config)
    plan = SearchPlan.model_validate(batch_input["plan"])
    postings = [NormalizedPosting.model_validate(p) for p in batch_input["batch_postings"]]
    batch_index = int(batch_input.get("batch_index", 1))
    total_batches = int(batch_input.get("total_batches", 1))

    analyses_map, usage_delta, batch_warnings = await _run_one_batch(
        deps, plan, postings, batch_index, total_batches
    )
    return {
        "analyses": analyses_map,
        "usage": usage_delta,
        "warnings": batch_warnings,
        "node_trace": [f"analyze_batch:{batch_index}/{total_batches}"],
    }


# ---------------------------------------------------------------------------
# Node 9b: Sequential Batch Analysis Fallback (for parity tests & low-RAM hosts)
# ---------------------------------------------------------------------------


async def analyze_sequential_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    plan = SearchPlan.model_validate(state["plan"])
    postings_map = state.get("postings") or {}
    batches = list(state.get("pending_batches") or [])
    total = len(batches)

    merged_analyses: dict[str, dict[str, Any]] = {}
    usage_deltas: list[dict[str, Any]] = []
    warnings_out: list[str] = []

    for idx, batch_ids in enumerate(batches, start=1):
        batch_postings = [
            NormalizedPosting.model_validate(postings_map[pid])
            for pid in batch_ids
            if pid in postings_map
        ]
        if not batch_postings:
            continue
        res_map, u_delta, b_warn = await _run_one_batch(deps, plan, batch_postings, idx, total)
        merged_analyses.update(res_map)
        usage_deltas.append(u_delta)
        warnings_out.extend(b_warn)

    return {
        "analyses": merged_analyses,
        "usage": _sum_usage_deltas(usage_deltas),
        "warnings": warnings_out,
        "node_trace": ["analyze_sequential"],
    }


# ---------------------------------------------------------------------------
# Node 10: Merge Results & Reconcile Cumulative Relevant Count
# ---------------------------------------------------------------------------


async def merge_analyses_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    analyses = state.get("analyses") or {}
    postings = state.get("postings") or {}

    relevant_count = 0
    for pid, row in analyses.items():
        post = postings.get(pid)
        if post and post.get("hard_filter_status") == "excluded":
            continue
        if row.get("extraction_status") != "unprocessed" and row.get("relevance") == "relevant":
            relevant_count += 1

    plan = SearchPlan.model_validate(state["plan"])
    await _emit(
        deps,
        "merge_analyses",
        f"Evaluated {len(analyses)} ads · {relevant_count} confirmed relevant "
        f"(target {plan.target_relevant_postings}).",
        {"relevant_count": relevant_count, "analyzed_count": len(analyses)},
    )
    return {
        "relevant_count": relevant_count,
        "pending_batches": [],
        "new_ids": [],
        "node_trace": ["merge_analyses"],
    }


# ---------------------------------------------------------------------------
# Node 11: Broaden Scope (Strictly Bounded to at most 2 Expansions)
# ---------------------------------------------------------------------------


async def broaden_scope_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    plan = SearchPlan.model_validate(state["plan"])
    expansions = int(state.get("expansions", 0))
    performed = list(state.get("expansions_performed") or [])
    allowed_variants = list(state.get("allowed_variants") or [plan.primary_query])
    effective_lookback = int(state.get("effective_lookback_days") or plan.lookback_days)
    relevant_count = int(state.get("relevant_count", 0))

    if expansions >= min(plan.max_expansions, 2):
        return {"search_exhausted": True, "node_trace": ["broaden_scope"]}

    allowed_lower = {v.lower() for v in allowed_variants}
    unseen_variants = [v for v in plan.title_variants if v.lower() not in allowed_lower]
    can_extend_window = (not plan.lookback_locked) and (effective_lookback < plan.max_lookback_days)

    next_expansion_num = expansions + 1
    reason = ""

    if next_expansion_num == 1 and unseen_variants:
        # Expansion 1: equivalent title synonym preserving seniority, work mode, location & dates
        added = unseen_variants[0]
        allowed_variants.append(added)
        reason = (
            f"Expansion 1: added equivalent title synonym '{added}' "
            f"(only {relevant_count}/{plan.target_relevant_postings} relevant ads after initial round; "
            "preserved location, seniority, work mode and date window)."
        )
    elif can_extend_window:
        # Expansion 2 (or fallback when no synonyms exist): extend default window to 60 days
        old_days = effective_lookback
        effective_lookback = plan.max_lookback_days
        reason = (
            f"Expansion {next_expansion_num}: extended lookback window from {old_days} to "
            f"{effective_lookback} days (only {relevant_count}/{plan.target_relevant_postings} "
            "relevant ads found; hiring outlook still uses trailing 30 days)."
        )
    elif unseen_variants:
        added = unseen_variants[0]
        allowed_variants.append(added)
        reason = (
            f"Expansion {next_expansion_num}: added permitted title alias '{added}' "
            f"(date window locked at {effective_lookback} days)."
        )
    else:
        return {
            "search_exhausted": True,
            "warnings": [
                "No further valid search expansions remained within approved constraints; "
                f"proceeding with {relevant_count} relevant postings."
            ],
            "node_trace": ["broaden_scope"],
        }

    performed.append(reason)
    await _emit(
        deps,
        "broaden_scope",
        reason,
        {"expansion_number": next_expansion_num, "effective_lookback_days": effective_lookback},
    )

    return {
        "expansions": next_expansion_num,
        "expansions_performed": performed,
        "allowed_variants": allowed_variants,
        "effective_lookback_days": effective_lookback,
        "node_trace": ["broaden_scope"],
    }


# ---------------------------------------------------------------------------
# Node 12: Compute Metrics & Evidence in Pure Python
# ---------------------------------------------------------------------------


async def compute_metrics_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    await _emit(
        deps,
        "compute_metrics",
        "Computing deterministic demand, pay, skill and outlook statistics.",
    )

    plan = SearchPlan.model_validate(state["plan"])
    as_of = datetime.fromisoformat(state["as_of"]) if state.get("as_of") else datetime.now(UTC)
    postings = {
        pid: NormalizedPosting.model_validate(p) for pid, p in (state.get("postings") or {}).items()
    }
    dup_records = [
        NormalizedPosting.model_validate(d) for d in (state.get("duplicate_records") or [])
    ]
    extractions = {
        pid: ExtractionRow.model_validate(row) for pid, row in (state.get("analyses") or {}).items()
    }

    analysis = compute_market_analysis(
        postings=postings,
        duplicate_records=dup_records,
        extractions=extractions,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=int(state.get("raw_rows_fetched", 0)),
        invalid_rows_dropped=int(state.get("invalid_rows_dropped", 0)),
        duplicate_rows_collapsed=int(state.get("duplicate_rows_collapsed", 0)),
        qa_history=list(state.get("qa") or []),
        expansions_performed=list(state.get("expansions_performed") or []),
        pages_fetched=int(state.get("pages_fetched", 0)),
        failed_pages=int(state.get("failed_pages", 0)),
        truncated_retrieval=bool(state.get("truncated_retrieval", False)),
        assumptions=list(state.get("assumptions") or []),
        warnings=list(state.get("warnings") or []),
        method_version=METHOD_VERSION,
        execution_trace=list(state.get("node_trace") or []),
        search_attempts=list(state.get("search_log") or []),
    )

    return {
        "computed_analysis": {
            "status": analysis.status,
            "demand": analysis.demand.model_dump(mode="json"),
            "compensation": analysis.compensation.model_dump(mode="json"),
            "skills": analysis.skills.model_dump(mode="json"),
            "recommendations": analysis.recommendations.model_dump(mode="json"),
            "hiring_outlook": analysis.hiring_outlook.model_dump(mode="json"),
            "insights": [i.model_dump(mode="json") for i in analysis.insights],
            "run_notes": analysis.run_notes.model_dump(mode="json"),
            "evidence": analysis.evidence.model_dump(mode="json"),
        },
        "node_trace": ["compute_metrics"],
    }


# ---------------------------------------------------------------------------
# Node 13: Compose & Validate MarketBrief (with deterministic fallback)
# ---------------------------------------------------------------------------


async def compose_brief_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    await _emit(deps, "compose_brief", "Composing and validating traceable market brief.")

    plan = SearchPlan.model_validate(state["plan"])
    intent = IntentDecision.model_validate(state["intent"])
    req = state.get("request") or {}
    as_of = datetime.fromisoformat(state["as_of"]) if state.get("as_of") else datetime.now(UTC)
    postings = {
        pid: NormalizedPosting.model_validate(p) for pid, p in (state.get("postings") or {}).items()
    }
    dup_records = [
        NormalizedPosting.model_validate(d) for d in (state.get("duplicate_records") or [])
    ]
    extractions = {
        pid: ExtractionRow.model_validate(row) for pid, row in (state.get("analyses") or {}).items()
    }

    analysis = compute_market_analysis(
        postings=postings,
        duplicate_records=dup_records,
        extractions=extractions,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=int(state.get("raw_rows_fetched", 0)),
        invalid_rows_dropped=int(state.get("invalid_rows_dropped", 0)),
        duplicate_rows_collapsed=int(state.get("duplicate_rows_collapsed", 0)),
        qa_history=list(state.get("qa") or []),
        expansions_performed=list(state.get("expansions_performed") or []),
        pages_fetched=int(state.get("pages_fetched", 0)),
        failed_pages=int(state.get("failed_pages", 0)),
        truncated_retrieval=bool(state.get("truncated_retrieval", False)),
        assumptions=list(state.get("assumptions") or []),
        warnings=list(state.get("warnings") or []),
        method_version=METHOD_VERSION,
        execution_trace=list(state.get("node_trace") or []) + ["compose_brief"],
        search_attempts=list(state.get("search_log") or []),
    )

    facts_summary = {
        fid: f"{f.label}: {f.value_display}" for fid, f in analysis.evidence.facts.items()
    }
    draft = None
    usage_delta: dict[str, Any] = {}
    extra_warnings: list[str] = []

    if _check_live_budget(state, deps) is None:
        try:
            draft, usage = await deps.model.compose_brief_draft(
                facts_summary=facts_summary,
                outlook_label=analysis.hiring_outlook.label,
                outlook_reason=analysis.hiring_outlook.reason,
                scope_summary={
                    "effective_role": plan.primary_query,
                    "normalized_location": plan.location_display,
                    "lookback_days_effective": int(
                        state.get("effective_lookback_days") or plan.lookback_days
                    ),
                },
                caveats=analysis.run_notes.warnings,
            )
            usage_delta = await _record_usage(deps, usage, model_calls=1)
        except Exception as exc:
            log.warning(
                "compose_brief_draft_failed",
                error_type=type(exc).__name__,
                error=str(exc)[:500],
            )
            extra_warnings.append(
                "Executive summary used the standard structured template because the narrative draft could not be validated."
            )
            usage_delta = await _record_usage(
                deps,
                StageUsage(
                    stage="compose_brief",
                    model_id=deps.model.model_id,
                    schema_failed=True,
                ),
                model_calls=1,
            )

    requested_loc = (
        intent.location.original_text if intent.location is not None else plan.location_display
    )
    mode_val: RunMode = "live_research" if state.get("mode") == "live_research" else "offline_demo"

    market_hint_raw = (req.get("constraints") or {}).get("market_country")
    market_hint_val = (
        str(market_hint_raw) if market_hint_raw in {"in", "us", "gb", "ca", "au"} else None
    )

    brief = compose_market_brief(
        analysis=analysis,
        plan=plan,
        original_request=str(req.get("request_text", "")),
        requested_role=str((req.get("constraints") or {}).get("role") or intent.normalized_role or plan.primary_query),
        requested_location=str((req.get("constraints") or {}).get("location") or requested_loc),
        market_country_hint=market_hint_val,
        currency_source=intent.currency_source,
        run_id=str(state.get("run_id", "local-run")),
        revision_number=1,
        parent_revision_number=None,
        mode=mode_val,
        model_id=deps.model.model_id,
        provider_contract=deps.provider.contract,
        as_of=as_of,
        lookback_days_requested=int(state.get("lookback_days_requested") or plan.lookback_days),
        lookback_days_effective=int(state.get("effective_lookback_days") or plan.lookback_days),
        posting_hashes=[p.content_hash for p in postings.values()],
        draft=draft,
        snippet_retention_days=deps.settings.scout_snippet_retention_days,
        run_retention_days=deps.settings.scout_run_retention_days,
    )

    return {
        "brief": brief.model_dump(mode="json"),
        "outcome": brief.status,
        "warnings": extra_warnings,
        "usage": usage_delta,
        "node_trace": ["compose_brief"],
    }


# ---------------------------------------------------------------------------
# Node 14: Render JSON & Markdown Deterministically from Validated Brief
# ---------------------------------------------------------------------------


async def render_outputs_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    brief = MarketBrief.model_validate(state["brief"])
    rendered_json = render_brief_json(brief, audience="assessment_full")
    rendered_md = render_brief_markdown(brief, audience="assessment_full")
    await _emit(
        deps,
        "completed",
        f"Brief ready ({brief.demand.relevant_count} relevant ads, outlook: {brief.hiring_outlook.label}).",
        {"status": brief.status, "revision_number": brief.metadata.revision_number},
    )
    return {
        "rendered_json": rendered_json,
        "rendered_markdown": rendered_md,
        "outcome": brief.status,
        "node_trace": ["render_outputs"],
    }


# ---------------------------------------------------------------------------
# Node 15: Finalize Non-Brief Terminal States (Cancelled / Error / Outage)
# ---------------------------------------------------------------------------


async def finalize_non_brief_node(state: ScoutState, config: RunnableConfig) -> dict[str, Any]:
    deps = _get_deps(config)
    outcome = state.get("outcome") or "failed"
    detail = state.get("outcome_detail") or "Run ended before producing a brief."
    await _emit(deps, outcome, detail)
    return {
        "outcome": outcome,
        "outcome_detail": detail,
        "node_trace": ["finalize_non_brief"],
    }
