"""Brief composer resolving BriefDraft fact IDs server-side + deterministic fallback & replay."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any

from scout import (
    CALCULATOR_VERSION,
    GRAPH_VERSION,
    METHOD_VERSION,
    PROMPT_VERSION,
    RENDERER_VERSION,
    SCHEMA_VERSION,
    TAXONOMY_VERSION,
)
from scout.analysis.compensation import format_currency_amount
from scout.analysis.metrics import ComputedMarketAnalysis, compute_market_analysis
from scout.contracts.brief import BriefMetadata, BriefScope, MarketBrief, RunMode
from scout.contracts.graph_io import BriefDraft, ExtractionRow, SearchPlan
from scout.contracts.provider import NormalizedPosting, ProviderContract

_STIFF_PROSE_RE = re.compile(
    r"\b(?:however,\s*observe\s+that|observe\s+that|it\s+is\s+worth\s+noting(?:\s+that)?|"
    r"notably,|moreover,|furthermore,)\b",
    re.IGNORECASE,
)
_AWKWARD_PLACEHOLDER_RE = re.compile(
    r"(?:\bmedian\b.{0,24}\bMedian\b|"
    r"\b(?:with|at)\s+(?:a|an)\s+\d+/\d+|"
    r"\bis\s+Median\s+[$₹£]|"
    r"\bwith\s+(?:Competitive|Hard\s+to\s+fill|Favourable)\s*\()",
)
_DUP_WORD_RE = re.compile(r"\b([A-Za-z]+)\s+\1\b", re.IGNORECASE)


def compute_provenance_fingerprint(
    *,
    run_id: str,
    revision_number: int,
    model_id: str,
    provider_contract_version: str,
    posting_hashes: list[str],
    overrides_payload: dict[str, Any] | None = None,
) -> str:
    """Deterministic SHA-256 fingerprint of versions + frozen inputs for reproducible replay."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "method_version": METHOD_VERSION,
        "graph_version": GRAPH_VERSION,
        "prompt_version": PROMPT_VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "provider_contract_version": provider_contract_version,
        "calculator_version": CALCULATOR_VERSION,
        "renderer_version": RENDERER_VERSION,
        "model_id": model_id,
        "run_id": run_id,
        "revision_number": revision_number,
        "posting_hashes": sorted(posting_hashes),
        "overrides": overrides_payload or {},
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def build_deterministic_summary(
    analysis: ComputedMarketAnalysis,
    scope: BriefScope,
) -> str:
    """Deterministic 2-3 sentence summary grounded strictly in computed Python facts."""
    n = analysis.demand.relevant_count
    if n == 0:
        return (
            f"No relevant {scope.effective_role} postings were observed in {scope.normalized_location} "
            f"within the {scope.lookback_days_effective}-day window after bounded search expansion. "
            "Pay and skill recommendations are withheld until additional market evidence is gathered."
        )

    sent1 = (
        f"Observed {n} unique relevant {scope.effective_role} postings in "
        f"{scope.normalized_location} over the effective {scope.lookback_days_effective}-day "
        f"window ({analysis.demand.posted_last_7_days} in the past 7 days across "
        f"{analysis.demand.distinct_known_employers} known employers)."
    )

    comp = analysis.compensation
    if comp.comparable_count >= 5:
        sent2 = (
            f"Comparable annual pay was available in {comp.comparable_count} of {n} postings "
            f"({comp.comparable_coverage:.0%}), with a median of "
            f"{format_currency_amount(comp.median, comp.currency)} and middle 50% spanning "
            f"{format_currency_amount(comp.p25, comp.currency)}–"
            f"{format_currency_amount(comp.p75, comp.currency)}."
        )
    elif comp.comparable_count > 0:
        sent2 = (
            f"Only {comp.comparable_count} of {n} postings reported comparable annual "
            f"{comp.currency} pay (descriptive median "
            f"{format_currency_amount(comp.median, comp.currency)}), below the five-posting "
            "threshold for a recommended band."
        )
    else:
        sent2 = (
            f"No comparable annual {comp.currency} pay was disclosed across the {n} observed "
            f"postings ({comp.disclosed_count} disclosed non-comparable terms and "
            f"{comp.predicted_excluded_count} provider-predicted estimates were excluded)."
        )

    top_skills = ", ".join(s.canonical_skill for s in analysis.skills.ranked_skills[:3])
    caveat_parts: list[str] = []
    if analysis.run_notes.partial_search:
        caveat_parts.append("one or more search pages failed")
    if analysis.run_notes.unprocessed_count > 0:
        caveat_parts.append(f"{analysis.run_notes.unprocessed_count} posting(s) remained unprocessed")
    if comp.predicted_excluded_count > 0:
        caveat_parts.append(
            f"{comp.predicted_excluded_count} provider-predicted pay rows were excluded"
        )
    caveat_parts.append("skill shares reflect ad snippets rather than full job descriptions")
    sent3 = (
        f"Leading skills in ad snippets include {top_skills}; {'; '.join(caveat_parts)}."
        if top_skills
        else f"Evidence caveats: {'; '.join(caveat_parts)}."
    )
    return f"{sent1} {sent2} {sent3}"


def compose_market_brief(
    *,
    analysis: ComputedMarketAnalysis,
    plan: SearchPlan,
    original_request: str,
    requested_role: str,
    requested_location: str,
    market_country_hint: str | None = None,
    currency_source: str,
    run_id: str,
    revision_number: int,
    parent_revision_number: int | None,
    mode: RunMode,
    model_id: str,
    provider_contract: ProviderContract,
    as_of: datetime,
    lookback_days_requested: int,
    lookback_days_effective: int,
    posting_hashes: list[str],
    draft: BriefDraft | None = None,
    snippet_retention_days: int = 7,
    run_retention_days: int = 30,
    overrides_payload: dict[str, Any] | None = None,
) -> MarketBrief:
    """Validate optional LLM BriefDraft against server facts, or render deterministically."""
    scope = BriefScope(
        original_request=original_request,
        requested_role=requested_role,
        effective_role=plan.primary_query,
        title_variants_searched=list(plan.title_variants),
        requested_location=requested_location,
        normalized_location=plan.location_display,
        country_code=plan.country_code,
        seniority=plan.seniority,
        work_mode=plan.work_mode,
        market_country_hint=market_country_hint,  # type: ignore[arg-type]
        include_keywords=list(plan.include_keywords),
        exclude_keywords=list(plan.exclude_keywords),
        currency=plan.currency,
        currency_source=currency_source,  # type: ignore[arg-type]
        source_name=provider_contract.display_name,
        collected_at_utc=as_of,
        lookback_days_requested=lookback_days_requested,
        lookback_days_effective=lookback_days_effective,
        window_start_utc=as_of - timedelta(days=lookback_days_effective),
        window_end_utc=as_of,
        sort_order=provider_contract.default_sort_order,
    )

    # Validate BriefDraft references strictly against computed server fact IDs
    summary_text = build_deterministic_summary(analysis, scope)
    hiring_outlook = analysis.hiring_outlook
    recommendations = analysis.recommendations

    if draft is not None:
        valid_fact_ids = set(analysis.evidence.facts.keys())
        all_ids_valid = all(fid in valid_fact_ids for fid in draft.referenced_fact_ids)
        if all_ids_valid:
            # Substitute server-verified fact values if template placeholders like {fact_id} appear
            rendered_sentences: list[str] = []
            unknown_placeholder = False
            for sentence in draft.summary_sentences:
                text = sentence.strip()
                for fid, fact in analysis.evidence.facts.items():
                    text = text.replace(f"{{{fid}}}", fact.value_display)
                if "{" in text and "}" in text:
                    unknown_placeholder = True
                    break
                if text and text[-1] not in ".!?":
                    text = f"{text}."
                rendered_sentences.append(text)
            if not unknown_placeholder and 2 <= len(rendered_sentences) <= 3:
                candidate_summary = " ".join(rendered_sentences)
                if (
                    not _STIFF_PROSE_RE.search(candidate_summary)
                    and not _AWKWARD_PLACEHOLDER_RE.search(candidate_summary)
                    and not _DUP_WORD_RE.search(candidate_summary)
                ):
                    summary_text = candidate_summary

    fingerprint = compute_provenance_fingerprint(
        run_id=run_id,
        revision_number=revision_number,
        model_id=model_id,
        provider_contract_version=provider_contract.contract_version,
        posting_hashes=posting_hashes,
        overrides_payload=overrides_payload,
    )

    metadata = BriefMetadata(
        schema_version=SCHEMA_VERSION,
        method_version=METHOD_VERSION,
        graph_version=GRAPH_VERSION,
        prompt_version=PROMPT_VERSION,
        model_id=model_id,
        taxonomy_version=TAXONOMY_VERSION,
        provider_id=provider_contract.provider_id,
        provider_contract_version=provider_contract.contract_version,
        calculator_version=CALCULATOR_VERSION,
        renderer_version=RENDERER_VERSION,
        run_id=run_id,
        revision_number=revision_number,
        parent_revision_number=parent_revision_number,
        mode=mode,
        audience="assessment_full",
        approval_status="unapproved",
        generated_at_utc=as_of,
        snippet_expires_at_utc=as_of + timedelta(days=snippet_retention_days),
        run_expires_at_utc=as_of + timedelta(days=run_retention_days),
        evidence_expired=False,
        provenance_fingerprint=fingerprint,
        provider_attribution=provider_contract.attribution_text,
        provider_attribution_url=provider_contract.attribution_url,
        replayable=True,
    )

    return MarketBrief(
        status=analysis.status,  # type: ignore[arg-type]
        metadata=metadata,
        scope=scope,
        summary=summary_text,
        insights=analysis.insights,
        demand=analysis.demand,
        compensation=analysis.compensation,
        skills=analysis.skills,
        recommendations=recommendations,
        hiring_outlook=hiring_outlook,
        run_notes=analysis.run_notes,
        evidence=analysis.evidence,
    )


def replay_brief_from_records(
    *,
    postings: dict[str, NormalizedPosting],
    duplicate_records: list[NormalizedPosting],
    extractions: dict[str, ExtractionRow],
    plan: SearchPlan,
    original_request: str,
    requested_role: str,
    requested_location: str,
    currency_source: str,
    run_id: str,
    revision_number: int,
    parent_revision_number: int | None,
    mode: RunMode,
    model_id: str,
    provider_contract: ProviderContract,
    as_of: datetime,
    lookback_days_requested: int,
    lookback_days_effective: int,
    raw_rows_fetched: int,
    invalid_rows_dropped: int,
    duplicate_rows_collapsed: int,
    qa_history: list[dict[str, object]],
    expansions_performed: list[str],
    pages_fetched: int,
    failed_pages: int,
    truncated_retrieval: bool,
    assumptions: list[str],
    warnings: list[str],
    analyst_overrides: dict[str, dict[str, object]] | None = None,
    analyst_notes: list[str] | None = None,
    execution_trace: list[str] | None = None,
    search_attempts: list[dict[str, object]] | None = None,
) -> MarketBrief:
    """Deterministically rebuild a complete validated MarketBrief from frozen records (0 tokens)."""
    analysis = compute_market_analysis(
        postings=postings,
        duplicate_records=duplicate_records,
        extractions=extractions,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=raw_rows_fetched,
        invalid_rows_dropped=invalid_rows_dropped,
        duplicate_rows_collapsed=duplicate_rows_collapsed,
        qa_history=qa_history,
        expansions_performed=expansions_performed,
        pages_fetched=pages_fetched,
        failed_pages=failed_pages,
        truncated_retrieval=truncated_retrieval,
        assumptions=assumptions,
        warnings=warnings,
        method_version=METHOD_VERSION,
        analyst_overrides=analyst_overrides,
        analyst_notes=analyst_notes,
        execution_trace=execution_trace,
        search_attempts=search_attempts,
    )
    return compose_market_brief(
        analysis=analysis,
        plan=plan,
        original_request=original_request,
        requested_role=requested_role,
        requested_location=requested_location,
        currency_source=currency_source,
        run_id=run_id,
        revision_number=revision_number,
        parent_revision_number=parent_revision_number,
        mode=mode,
        model_id=model_id,
        provider_contract=provider_contract,
        as_of=as_of,
        lookback_days_requested=lookback_days_requested,
        lookback_days_effective=lookback_days_effective,
        posting_hashes=[p.content_hash for p in postings.values()],
        draft=None,
        overrides_payload=analyst_overrides,
    )
