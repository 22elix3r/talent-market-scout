"""Pure, independently testable LangGraph conditional edge routing functions."""

from __future__ import annotations

from typing import Any, Literal

from langgraph.types import Send

from scout.graph.state import ScoutState


def route_after_interpret(
    state: ScoutState,
) -> Literal["draft_plan", "clarify_interrupt", "blocked_return"]:
    """Decision 1: Is the request clear enough to plan, does it need clarification, or is it blocked?"""
    intent = state.get("intent") or {}
    status = intent.get("status")
    if status == "clear":
        return "draft_plan"
    if status == "needs_clarification":
        return "clarify_interrupt"
    return "blocked_return"


def route_after_plan(
    state: ScoutState,
) -> Literal["review_interrupt", "select_search"]:
    """Route to the optional Plan Review interrupt when enabled by request or preference."""
    req = state.get("request") or {}
    if req.get("review_plan_before_search"):
        return "review_interrupt"
    return "select_search"


def route_after_review(
    state: ScoutState,
) -> Literal["select_search", "finalize_non_brief"]:
    """Proceed to search when approved, or finish cleanly if cancelled at plan review."""
    if state.get("outcome") == "cancelled":
        return "finalize_non_brief"
    return "select_search"


def route_after_select_search(
    state: ScoutState,
) -> Literal["execute_search", "broaden_scope", "compute_metrics", "finalize_non_brief"]:
    """Dispatch validated search call, handle fatal planning failure, or exit to broaden/metrics."""
    if state.get("outcome") in {"failed", "retryable_error", "cancelled"}:
        return "finalize_non_brief"
    if state.get("pending_tool_call") is not None:
        return "execute_search"
    # Model had no remaining valid calls in this round -> check if broadening is permitted
    next_step = _decide_next_search_or_finish(state)
    if next_step == "select_search":
        return "broaden_scope" if _can_broaden_scope(state) else "compute_metrics"
    return next_step


def route_after_execute_search(
    state: ScoutState,
) -> Literal["normalize_dedupe", "merge_analyses", "finalize_non_brief"]:
    """On total provider failure with zero successful pages -> error; empty page -> skip batching."""
    if state.get("outcome") in {"failed", "retryable_error", "cancelled"}:
        return "finalize_non_brief"
    search_log = state.get("search_log") or []
    if not search_log:
        return "merge_analyses"
    last = search_log[-1]
    if last.get("status") == "empty" or int(last.get("raw_count", 0)) == 0:
        # Empty page bypasses batch dispatch and goes straight to the sufficiency check
        return "merge_analyses"
    return "normalize_dedupe"


def route_after_normalize(
    state: ScoutState,
) -> list[Send] | Literal["analyze_sequential", "merge_analyses"]:
    """Fan out new candidate batches via LangGraph Send API, or run sequentially / bypass if empty."""
    batches = state.get("pending_batches") or []
    if not batches:
        return "merge_analyses"

    req = state.get("request") or {}
    if req.get("sequential_analysis"):
        return "analyze_sequential"

    plan = state.get("plan") or {}
    postings = state.get("postings") or {}
    sends: list[Send] = []
    total_batches = len(batches)
    for idx, batch_ids in enumerate(batches, start=1):
        batch_postings = [postings[pid] for pid in batch_ids if pid in postings]
        if not batch_postings:
            continue
        sends.append(
            Send(
                "analyze_batch",
                {
                    "batch_index": idx,
                    "total_batches": total_batches,
                    "batch_postings": batch_postings,
                    "plan": plan,
                    "mode": state.get("mode", "offline_demo"),
                },
            )
        )
    return sends if sends else "merge_analyses"


def _has_unattempted_call_in_current_round(state: ScoutState) -> bool:
    """Check whether any allowed (variant, page) in the current round has not yet been fetched."""
    plan = state.get("plan") or {}
    allowed_variants: list[str] = list(state.get("allowed_variants") or [])
    effective_lookback = int(state.get("effective_lookback_days") or plan.get("lookback_days", 30))
    max_pages = int(plan.get("max_pages_per_round", 2))
    search_log: list[dict[str, Any]] = list(state.get("search_log") or [])

    attempted_keys = {
        (
            str(entry.get("query", "")).lower(),
            int(entry.get("max_days_old", 0)),
            int(entry.get("page", 0)),
        )
        for entry in search_log
    }
    exhausted_pairs = {
        (str(entry.get("query", "")).lower(), int(entry.get("max_days_old", 0)))
        for entry in search_log
        if entry.get("has_more_pages") is False
    }

    for variant in allowed_variants:
        if (variant.lower(), effective_lookback) in exhausted_pairs:
            continue
        for page in range(1, max_pages + 1):
            if (variant.lower(), effective_lookback, page) not in attempted_keys:
                return True
    return False


def _can_broaden_scope(state: ScoutState) -> bool:
    """Return True iff expansions < max_expansions AND a valid unseen expansion exists."""
    plan = state.get("plan") or {}
    expansions = int(state.get("expansions", 0))
    max_expansions = min(int(plan.get("max_expansions", 2)), 2)
    if expansions >= max_expansions:
        return False

    variants: list[str] = list(plan.get("title_variants") or [])
    allowed: list[str] = list(state.get("allowed_variants") or [])
    allowed_lower = {v.lower() for v in allowed}
    has_unseen_variant = any(v.lower() not in allowed_lower for v in variants)

    effective_lookback = int(state.get("effective_lookback_days") or plan.get("lookback_days", 30))
    max_lookback = int(plan.get("max_lookback_days", 60))
    lookback_locked = bool(plan.get("lookback_locked", False))
    can_extend_window = (not lookback_locked) and (effective_lookback < max_lookback)

    return has_unseen_variant or can_extend_window


def _decide_next_search_or_finish(
    state: ScoutState,
) -> Literal["select_search", "broaden_scope", "compute_metrics", "finalize_non_brief"]:
    """Decision 2: After analyzing new postings, check relevant yield -> paginate / broaden / finish."""
    if state.get("outcome") in {"failed", "retryable_error", "cancelled"}:
        return "finalize_non_brief"

    pages_fetched = int(state.get("pages_fetched", 0))
    failed_pages = int(state.get("failed_pages", 0))
    if pages_fetched == 0 and failed_pages > 0:
        # Total provider failure with zero successful pages -> error state (never zero-demand brief!)
        return "finalize_non_brief"

    plan = state.get("plan") or {}
    target = int(plan.get("target_relevant_postings", 40))
    relevant_count = int(state.get("relevant_count", 0))
    max_calls = int(plan.get("max_provider_calls", 6))
    usage = state.get("usage") or {}
    provider_calls = int(usage.get("provider_calls", 0))
    raw_rows = int(state.get("raw_rows_fetched", 0))
    req = state.get("request") or {}
    max_rows = int(req.get("max_rows_per_run", 300))

    if state.get("search_exhausted"):
        return "compute_metrics"
    if relevant_count >= target:
        return "compute_metrics"
    if provider_calls >= max_calls or raw_rows >= max_rows:
        return "compute_metrics"
    if _has_unattempted_call_in_current_round(state):
        return "select_search"
    if _can_broaden_scope(state):
        return "broaden_scope"
    return "compute_metrics"


def route_after_merge(
    state: ScoutState,
) -> Literal["select_search", "broaden_scope", "compute_metrics", "finalize_non_brief"]:
    """Public conditional edge after merge_analyses."""
    return _decide_next_search_or_finish(state)
