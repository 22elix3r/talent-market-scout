"""Immutable revision creation from anchored human corrections with deterministic recomputation."""

from __future__ import annotations

from typing import Any

from scout.analysis.compensation import format_currency_amount
from scout.analysis.composer import replay_brief_from_records
from scout.contracts.api import CorrectionItem
from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import ExtractionRow, SearchPlan
from scout.contracts.provider import NormalizedPosting, ProviderContract


def compute_revision_diff(before: MarketBrief, after: MarketBrief) -> list[str]:
    """Produce a human-readable revision diff listing every changed finding."""
    diffs: list[str] = []

    if before.demand.relevant_count != after.demand.relevant_count:
        diffs.append(
            f"Relevant postings changed: {before.demand.relevant_count} -> "
            f"{after.demand.relevant_count}"
        )
    if before.compensation.comparable_count != after.compensation.comparable_count:
        diffs.append(
            f"Comparable pay sample changed: {before.compensation.comparable_count} -> "
            f"{after.compensation.comparable_count}"
        )
    if before.compensation.median != after.compensation.median:
        diffs.append(
            f"Pay median changed: "
            f"{format_currency_amount(before.compensation.median, before.compensation.currency)} -> "
            f"{format_currency_amount(after.compensation.median, after.compensation.currency)}"
        )
    if before.compensation.disclosure_rate != after.compensation.disclosure_rate:
        diffs.append(
            f"Pay disclosure changed: {before.compensation.disclosure_rate:.1%} -> "
            f"{after.compensation.disclosure_rate:.1%}"
        )
    if before.hiring_outlook.label != after.hiring_outlook.label:
        diffs.append(
            f"Hiring outlook changed: {before.hiring_outlook.label} -> {after.hiring_outlook.label}"
        )

    before_skills = {s.canonical_skill: s.posting_count for s in before.skills.ranked_skills[:5]}
    after_skills = {s.canonical_skill: s.posting_count for s in after.skills.ranked_skills[:5]}
    if before_skills != after_skills:
        diffs.append(
            "Top 5 skill counts updated: "
            + ", ".join(f"{k} ({v})" for k, v in after_skills.items())
        )

    if before.recommendations.recommended_title != after.recommendations.recommended_title:
        diffs.append(
            f"Recommended title changed: {before.recommendations.recommended_title} -> "
            f"{after.recommendations.recommended_title}"
        )

    if not diffs:
        diffs.append("Evidence annotations updated; headline metrics remained unchanged.")
    return diffs


def apply_human_corrections_and_recompute(
    *,
    base_brief: MarketBrief,
    postings: dict[str, NormalizedPosting],
    duplicate_records: list[NormalizedPosting],
    extractions: dict[str, ExtractionRow],
    plan: SearchPlan,
    provider_contract: ProviderContract,
    existing_overrides: dict[str, dict[str, Any]],
    corrections: list[CorrectionItem],
    new_revision_number: int,
    analyst_note: str | None = None,
) -> tuple[MarketBrief, dict[str, dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Validate anchored corrections, deterministically recompute a new immutable revision.

    Returns (new_brief, merged_overrides, audit_records, diff_summary).
    """
    merged_overrides = {k: dict(v) for k, v in existing_overrides.items()}
    audit_records: list[dict[str, Any]] = []

    for item in corrections:
        if item.posting_id not in postings:
            raise ValueError(f"Correction references unknown posting_id '{item.posting_id}'.")
        before_ev = base_brief.evidence.postings.get(item.posting_id)
        before_snapshot = before_ev.model_dump(mode="json") if before_ev is not None else {}
        override_entry = dict(merged_overrides.get(item.posting_id, {}))
        if item.override_inclusion is not None:
            override_entry["override_inclusion"] = item.override_inclusion
        if item.override_skills_add:
            existing_add = set(override_entry.get("override_skills_add", []))
            existing_add.update(item.override_skills_add)
            override_entry["override_skills_add"] = sorted(existing_add)
        if item.override_skills_remove:
            existing_rem = set(override_entry.get("override_skills_remove", []))
            existing_rem.update(item.override_skills_remove)
            override_entry["override_skills_remove"] = sorted(existing_rem)
        if item.override_annual_pay is not None:
            override_entry["override_annual_pay"] = item.override_annual_pay
            override_entry["override_pay_currency"] = (
                item.override_pay_currency or base_brief.compensation.currency
            )
            override_entry.pop("override_pay_exclude_reason", None)
        if item.override_pay_exclude_reason is not None:
            override_entry["override_pay_exclude_reason"] = item.override_pay_exclude_reason
            override_entry.pop("override_annual_pay", None)

        override_entry["source_reference"] = item.source_reference
        override_entry["reason"] = item.reason
        merged_overrides[item.posting_id] = override_entry

        audit_records.append(
            {
                "posting_id": item.posting_id,
                "before": before_snapshot,
                "after": override_entry,
                "source_reference": item.source_reference,
                "reason": item.reason,
                "analyst_note": analyst_note,
            }
        )

    notes = list(base_brief.run_notes.analyst_notes)
    if analyst_note and analyst_note.strip():
        notes.append(f"[Rev {new_revision_number}] {analyst_note.strip()}")
    for item in corrections:
        notes.append(
            f"[Rev {new_revision_number} · {item.posting_id}] {item.reason} "
            f"(source: {item.source_reference})"
        )

    new_brief = replay_brief_from_records(
        postings=postings,
        duplicate_records=duplicate_records,
        extractions=extractions,
        plan=plan,
        original_request=base_brief.scope.original_request,
        requested_role=base_brief.scope.requested_role,
        requested_location=base_brief.scope.requested_location,
        currency_source=base_brief.scope.currency_source,
        run_id=base_brief.metadata.run_id,
        revision_number=new_revision_number,
        parent_revision_number=base_brief.metadata.revision_number,
        mode=base_brief.metadata.mode,
        model_id=base_brief.metadata.model_id,
        provider_contract=provider_contract,
        as_of=base_brief.scope.collected_at_utc,
        lookback_days_requested=base_brief.scope.lookback_days_requested,
        lookback_days_effective=base_brief.scope.lookback_days_effective,
        raw_rows_fetched=base_brief.run_notes.raw_rows_fetched,
        invalid_rows_dropped=base_brief.run_notes.invalid_rows_dropped,
        duplicate_rows_collapsed=base_brief.run_notes.duplicate_rows_collapsed,
        qa_history=base_brief.run_notes.qa_history,
        expansions_performed=base_brief.run_notes.expansions_performed,
        pages_fetched=base_brief.run_notes.pages_fetched,
        failed_pages=base_brief.run_notes.failed_pages,
        truncated_retrieval=False,
        assumptions=base_brief.run_notes.assumptions,
        warnings=base_brief.run_notes.warnings,
        analyst_overrides=merged_overrides,
        analyst_notes=notes,
        execution_trace=base_brief.run_notes.execution_trace,
        search_attempts=base_brief.run_notes.search_attempts,
    )

    diff_summary = compute_revision_diff(base_brief, new_brief)
    return new_brief, merged_overrides, audit_records, diff_summary
