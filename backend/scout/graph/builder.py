"""LangGraph StateGraph assembly supporting MemorySaver (tests) & AsyncPostgresSaver (app)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.base import BaseStore

from scout import GRAPH_VERSION
from scout.graph.nodes import (
    analyze_batch_node,
    analyze_sequential_node,
    blocked_return_node,
    broaden_scope_node,
    clarify_interrupt_node,
    compose_brief_node,
    compute_metrics_node,
    draft_plan_node,
    execute_search_node,
    finalize_non_brief_node,
    interpret_request_node,
    merge_analyses_node,
    normalize_dedupe_node,
    render_outputs_node,
    review_interrupt_node,
    select_search_node,
)
from scout.graph.routing import (
    route_after_execute_search,
    route_after_interpret,
    route_after_merge,
    route_after_normalize,
    route_after_plan,
    route_after_review,
    route_after_select_search,
)
from scout.graph.state import ScoutState


def build_scout_graph(
    *,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    store: BaseStore | None = None,
) -> Any:
    """Compile the Talent Market Scout LangGraph StateGraph with explicit nodes and edges."""
    builder = StateGraph(ScoutState)

    # Register every focused node (preserve stable node names for checkpoint backward compatibility)
    builder.add_node("interpret_request", interpret_request_node)
    builder.add_node("clarify_interrupt", clarify_interrupt_node)
    builder.add_node("blocked_return", blocked_return_node)
    builder.add_node("draft_plan", draft_plan_node)
    builder.add_node("review_interrupt", review_interrupt_node)
    builder.add_node("select_search", select_search_node)
    builder.add_node("execute_search", execute_search_node)
    builder.add_node("normalize_dedupe", normalize_dedupe_node)
    builder.add_node("analyze_batch", analyze_batch_node)  # type: ignore[arg-type]
    builder.add_node("analyze_sequential", analyze_sequential_node)
    builder.add_node("merge_analyses", merge_analyses_node)
    builder.add_node("broaden_scope", broaden_scope_node)
    builder.add_node("compute_metrics", compute_metrics_node)
    builder.add_node("compose_brief", compose_brief_node)
    builder.add_node("render_outputs", render_outputs_node)
    builder.add_node("finalize_non_brief", finalize_non_brief_node)

    # Entry edge
    builder.add_edge(START, "interpret_request")

    # Conditional edge 1: Clear enough? -> draft_plan | clarify_interrupt | blocked_return
    builder.add_conditional_edges(
        "interpret_request",
        route_after_interpret,
        {
            "draft_plan": "draft_plan",
            "clarify_interrupt": "clarify_interrupt",
            "blocked_return": "blocked_return",
        },
    )
    builder.add_edge("clarify_interrupt", "interpret_request")
    builder.add_edge("blocked_return", END)

    # Conditional edge 2: Review plan enabled? -> review_interrupt | select_search
    builder.add_conditional_edges(
        "draft_plan",
        route_after_plan,
        {
            "review_interrupt": "review_interrupt",
            "select_search": "select_search",
        },
    )
    builder.add_conditional_edges(
        "review_interrupt",
        route_after_review,
        {
            "select_search": "select_search",
            "finalize_non_brief": "finalize_non_brief",
        },
    )

    # Search selection -> execution
    builder.add_conditional_edges(
        "select_search",
        route_after_select_search,
        {
            "execute_search": "execute_search",
            "broaden_scope": "broaden_scope",
            "compute_metrics": "compute_metrics",
            "finalize_non_brief": "finalize_non_brief",
        },
    )
    builder.add_conditional_edges(
        "execute_search",
        route_after_execute_search,
        {
            "normalize_dedupe": "normalize_dedupe",
            "merge_analyses": "merge_analyses",
            "finalize_non_brief": "finalize_non_brief",
        },
    )

    # Normalize -> Parallel LangGraph Send("analyze_batch") | analyze_sequential | merge_analyses
    builder.add_conditional_edges(
        "normalize_dedupe",
        route_after_normalize,
        ["analyze_batch", "analyze_sequential", "merge_analyses"],
    )
    builder.add_edge("analyze_batch", "merge_analyses")
    builder.add_edge("analyze_sequential", "merge_analyses")

    # Conditional edge 3: Enough relevant postings? -> paginate | broaden_scope | compute_metrics
    builder.add_conditional_edges(
        "merge_analyses",
        route_after_merge,
        {
            "select_search": "select_search",
            "broaden_scope": "broaden_scope",
            "compute_metrics": "compute_metrics",
            "finalize_non_brief": "finalize_non_brief",
        },
    )
    builder.add_edge("broaden_scope", "select_search")

    # Aggregation -> Composition -> Deterministic Renderers -> End
    builder.add_edge("compute_metrics", "compose_brief")
    builder.add_edge("compose_brief", "render_outputs")
    builder.add_edge("render_outputs", END)
    builder.add_edge("finalize_non_brief", END)

    return builder.compile(checkpointer=checkpointer, store=store)


def make_initial_state(
    *,
    run_id: str,
    profile_id: str,
    request_text: str,
    mode: str = "offline_demo",
    constraints: dict[str, Any] | None = None,
    saved_preferences: dict[str, Any] | None = None,
    review_plan_before_search: bool = False,
    sequential_analysis: bool = False,
    max_rows_per_run: int = 300,
    as_of: datetime | None = None,
) -> ScoutState:
    """Explicitly initialize every state channel with deterministic defaults."""
    now = as_of or datetime.now(UTC)
    return ScoutState(
        run_id=run_id,
        profile_id=profile_id,
        mode=mode,
        graph_version=GRAPH_VERSION,
        request={
            "request_text": request_text,
            "constraints": dict(constraints or {}),
            "saved_preferences": dict(saved_preferences or {}),
            "review_plan_before_search": review_plan_before_search,
            "sequential_analysis": sequential_analysis,
            "max_rows_per_run": max_rows_per_run,
        },
        as_of=now.isoformat(),
        intent=None,
        questions=[],
        pending_interrupt_id=None,
        pending_interrupt_kind=None,
        clarification_round=0,
        qa=[],
        plan=None,
        expansions=0,
        expansions_performed=[],
        allowed_variants=[],
        effective_lookback_days=30,
        lookback_days_requested=30,
        search_exhausted=False,
        pending_tool_call=None,
        search_log=[],
        attempted_fingerprints=[],
        pages_fetched=0,
        failed_pages=0,
        raw_rows_fetched=0,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        truncated_retrieval=False,
        last_page_has_more=False,
        last_search_error=None,
        postings={},
        duplicate_records=[],
        new_ids=[],
        pending_batches=[],
        analyses={},
        relevant_count=0,
        assumptions=[],
        warnings=[],
        usage={
            "provider_calls": 0,
            "model_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "estimated_cost_usd": 0.0,
            "retries_used": 0,
            "schema_failures": 0,
            "total_latency_ms": 0,
            "stage_latencies": [],
        },
        computed_analysis=None,
        brief=None,
        rendered_json=None,
        rendered_markdown=None,
        outcome="running",
        outcome_detail=None,
        last_applied_command_id=None,
        node_trace=[],
    )
