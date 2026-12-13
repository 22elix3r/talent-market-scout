"""Typed ScoutState, keyed reducers, batch packer and runtime dependency container."""

from __future__ import annotations

import asyncio
import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from scout.contracts.provider import NormalizedPosting
from scout.providers.base import JobsProvider
from scout.providers.llm import ScoutModelClient
from scout.settings import Settings


def merge_analyses_reducer(
    existing: dict[str, dict[str, Any]] | None,
    update: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Keyed reducer for parallel LangGraph Send batch workers.

    - Merges extraction records by posting_id.
    - Ignores identical replays idempotently.
    - Rejects conflicting duplicates for the same posting_id (unless upgrading an unprocessed row).
    """
    merged = dict(existing or {})
    if not update:
        return merged

    for pid, row in update.items():
        if pid not in merged:
            merged[pid] = row
            continue
        prev = merged[pid]
        if prev == row:
            continue
        # Allow a retry to replace an earlier 'unprocessed' or 'failed' placeholder
        if prev.get("extraction_status") in {"unprocessed", "failed"}:
            merged[pid] = row
            continue
        raise ValueError(
            f"Conflicting duplicate extraction result for posting_id='{pid}' during batch merge."
        )
    return merged


def merge_usage_reducer(
    existing: dict[str, Any] | None,
    update: dict[str, Any] | None,
) -> dict[str, Any]:
    """Accumulate provider calls, model calls, tokens, cost and latencies across parallel nodes."""
    base = dict(existing or {})
    if not update:
        return base

    int_keys = (
        "provider_calls",
        "model_calls",
        "input_tokens",
        "output_tokens",
        "retries_used",
        "schema_failures",
        "total_latency_ms",
    )
    for key in int_keys:
        base[key] = int(base.get(key, 0)) + int(update.get(key, 0))

    # Cost: None means unknown pricing -> propagate None if any live model cost was unknown
    prev_cost = base.get("estimated_cost_usd", 0.0)
    add_cost = update.get("estimated_cost_usd", 0.0)
    if prev_cost is None or add_cost is None:
        base["estimated_cost_usd"] = None
    else:
        base["estimated_cost_usd"] = round(float(prev_cost) + float(add_cost), 6)

    # Merge stage latencies list
    stage_lat = list(base.get("stage_latencies", []))
    stage_lat.extend(update.get("stage_latencies", []))
    base["stage_latencies"] = stage_lat
    return base


def append_unique_strings(
    existing: list[str] | None,
    update: list[str] | None,
) -> list[str]:
    """Append unique warning/assumption strings preserving order."""
    out = list(existing or [])
    seen = set(out)
    for item in update or []:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


class ScoutState(TypedDict, total=False):
    """Typed LangGraph state schema (all fields JSON-serializable for PostgresSaver checkpoints)."""

    # Intake
    run_id: str
    profile_id: str
    mode: str  # offline_demo | live_research
    graph_version: str
    request: dict[str, Any]  # original text, optional constraints, review flag, saved prefs
    as_of: str  # fixed ISO UTC reference timestamp for all batches

    # Interpret & Clarify
    intent: dict[str, Any] | None
    questions: list[dict[str, Any]]
    pending_interrupt_id: str | None
    pending_interrupt_kind: str | None
    clarification_round: int
    qa: list[dict[str, Any]]

    # Plan, Review & Expansions
    plan: dict[str, Any] | None
    expansions: int
    expansions_performed: list[str]
    allowed_variants: list[str]
    effective_lookback_days: int
    lookback_days_requested: int
    search_exhausted: bool

    # Tool calling & Search Execution
    pending_tool_call: dict[str, Any] | None
    search_log: list[dict[str, Any]]
    attempted_fingerprints: list[str]
    pages_fetched: int
    failed_pages: int
    raw_rows_fetched: int
    invalid_rows_dropped: int
    duplicate_rows_collapsed: int
    truncated_retrieval: bool
    last_page_has_more: bool
    last_search_error: dict[str, Any] | None

    # Normalized Evidence & Batched Analyses
    postings: dict[str, dict[str, Any]]
    duplicate_records: list[dict[str, Any]]
    new_ids: list[str]
    pending_batches: list[list[str]]
    analyses: Annotated[dict[str, dict[str, Any]], merge_analyses_reducer]
    relevant_count: int

    # Aggregation, Narrative & Outputs
    assumptions: Annotated[list[str], append_unique_strings]
    warnings: Annotated[list[str], append_unique_strings]
    usage: Annotated[dict[str, Any], merge_usage_reducer]
    computed_analysis: dict[str, Any] | None
    brief: dict[str, Any] | None
    rendered_json: str | None
    rendered_markdown: str | None
    outcome: str  # running | awaiting_answers | awaiting_approval | completed | partial | insufficient_evidence | blocked_request | cancelled | retryable_error | failed
    outcome_detail: str | None

    # Traceability & command reconciliation
    last_applied_command_id: str | None
    node_trace: Annotated[list[str], operator.add]


EventCallback = Callable[[str, str, dict[str, Any]], Awaitable[None]]
CancelCheckCallback = Callable[[], Awaitable[bool]]
SearchCacheLookup = Callable[[str], Awaitable[dict[str, Any] | None]]
SearchCacheSave = Callable[[str, str, dict[str, Any]], Awaitable[None]]
ObservationPersistCallback = Callable[[list[NormalizedPosting]], Awaitable[None]]
ExtractionPersistCallback = Callable[[list[dict[str, Any]]], Awaitable[None]]
UsagePersistCallback = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass
class GraphRuntimeDeps:
    """Non-serializable runtime clients & callbacks passed via RunnableConfig['configurable']."""

    provider: JobsProvider
    model: ScoutModelClient
    settings: Settings
    sequential_analysis: bool = False
    daily_live_spend_usd: float = 0.0
    emit_event: EventCallback | None = None
    is_cancelled: CancelCheckCallback | None = None
    lookup_search_attempt: SearchCacheLookup | None = None
    save_search_attempt: SearchCacheSave | None = None
    persist_observations: ObservationPersistCallback | None = None
    persist_extractions: ExtractionPersistCallback | None = None
    persist_usage: UsagePersistCallback | None = None
    batch_semaphore: asyncio.Semaphore = field(init=False)

    def __post_init__(self) -> None:
        self.batch_semaphore = asyncio.Semaphore(max(1, self.settings.scout_batch_concurrency))


def estimate_posting_tokens(posting: NormalizedPosting) -> int:
    """Conservative token estimate (~3.5 chars/token + fixed structural overhead)."""
    chars = (
        len(posting.title_raw) + len(posting.snippet_sanitized) + len(posting.employer_raw or "")
    )
    return (chars // 3) + 65


def pack_analysis_batches(
    posting_ids: list[str],
    postings_map: dict[str, NormalizedPosting],
    *,
    max_batch_size: int = 25,
    token_budget: int = 12_000,
    output_headroom_tokens: int = 3_000,
) -> list[list[str]]:
    """Pack up to 25 postings per batch, splitting earlier against a token budget with output headroom."""
    if not posting_ids:
        return []
    effective_input_budget = max(1_500, token_budget - output_headroom_tokens)
    batches: list[list[str]] = []
    current: list[str] = []
    current_tokens = 0

    for pid in posting_ids:
        post = postings_map.get(pid)
        if post is None:
            continue
        est = estimate_posting_tokens(post)
        if current and (
            len(current) >= max_batch_size or (current_tokens + est) > effective_input_budget
        ):
            batches.append(current)
            current = [pid]
            current_tokens = est
        else:
            current.append(pid)
            current_tokens += est

    if current:
        batches.append(current)
    return batches
