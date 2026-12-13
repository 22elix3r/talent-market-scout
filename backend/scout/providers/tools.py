"""LangChain @tool `search_jobs` and server-side scope/budget validation guardrails."""

from __future__ import annotations

import hashlib
import json

from langchain_core.tools import tool

from scout.contracts.graph_io import SearchPlan, SearchToolArgs


def query_fingerprint(args: SearchToolArgs, provider_id: str | None = None) -> str:
    """Deterministic fingerprint preventing identical repeated search calls (provider-scoped)."""
    payload: dict[str, object] = {
        "country": args.country.lower(),
        "query": args.query.strip().lower(),
        "location": args.location.strip().lower(),
        "max_days_old": args.max_days_old,
        "page": args.page,
        "page_size": args.page_size,
    }
    if provider_id:
        payload["provider"] = provider_id.strip().lower()
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def validate_tool_call_against_plan(
    tool_name: str,
    raw_args: dict[str, object],
    plan: SearchPlan,
    allowed_variants: list[str],
    effective_lookback_days: int,
    attempted_fingerprints: set[str],
    provider_calls_used: int,
    max_provider_calls: int,
    provider_id: str | None = None,
) -> tuple[SearchToolArgs | None, str | None]:
    """Strictly enforce server-owned tool name, country, location, variants, dates & budget."""
    if tool_name != "search_jobs":
        return (
            None,
            f"Invented or unsupported tool '{tool_name}' rejected; only 'search_jobs' is permitted.",
        )

    if provider_calls_used >= max_provider_calls:
        return None, f"Provider call budget exhausted ({provider_calls_used}/{max_provider_calls})."

    try:
        args = SearchToolArgs.model_validate(raw_args)
    except Exception as exc:
        return None, f"Invalid tool arguments schema: {exc}"

    if args.country.lower() != plan.country_code.lower():
        return (
            None,
            f"Out-of-scope country '{args.country}'; approved market is '{plan.country_code}'.",
        )

    approved_loc_tokens = {
        plan.location_query.strip().lower(),
        plan.location_display.strip().lower(),
    }
    if args.location.strip().lower() not in approved_loc_tokens:
        return (
            None,
            f"Out-of-scope location '{args.location}'; approved location is '{plan.location_query}'.",
        )

    allowed_lower = {v.strip().lower() for v in allowed_variants}
    if args.query.strip().lower() not in allowed_lower:
        return (
            None,
            f"Query '{args.query}' is outside approved variants: {sorted(allowed_variants)}.",
        )

    if args.max_days_old > effective_lookback_days:
        return (
            None,
            f"Requested max_days_old={args.max_days_old} exceeds approved window "
            f"({effective_lookback_days} days).",
        )

    if args.page > plan.max_pages_per_round:
        return (
            None,
            f"Requested page={args.page} exceeds max_pages_per_round ({plan.max_pages_per_round}).",
        )

    fp = query_fingerprint(args, provider_id=provider_id)
    if fp in attempted_fingerprints:
        return (
            None,
            f"Duplicate search call rejected (query='{args.query}', page={args.page}, "
            f"max_days_old={args.max_days_old} already attempted).",
        )

    return args, None


@tool("search_jobs", args_schema=SearchToolArgs)
def search_jobs(
    country: str,
    query: str,
    location: str,
    max_days_old: int,
    page: int,
    page_size: int = 50,
) -> str:
    """Search real job postings via the server-managed jobs adapter within the approved scope.

    Parameters must stay inside the approved country, location, title variants, lookback window
    and page budget. Actual HTTP execution is performed server-side by the graph execution node
    after validating every tool call argument.
    """
    return json.dumps(
        {
            "country": country,
            "query": query,
            "location": location,
            "max_days_old": max_days_old,
            "page": page,
            "page_size": page_size,
        }
    )
