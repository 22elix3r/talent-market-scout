"""Audience-specific projections and export gating (assessment_full vs client_handoff)."""

from __future__ import annotations

from typing import Literal

from scout.contracts.api import ExportPreviewResponse
from scout.contracts.brief import MarketBrief


def build_export_preview(
    brief: MarketBrief,
    audience: Literal["assessment_full", "client_handoff"],
) -> ExportPreviewResponse:
    """Evaluate export eligibility, redactions and attribution before downloading."""
    redactions: list[str] = []
    warnings: list[str] = []
    allowed = True
    blocking_reason: str | None = None

    if brief.metadata.evidence_expired:
        warnings.append(
            "Source snippets for this run have expired under retention rules; exact replay is disabled."
        )

    if audience == "client_handoff":
        redactions.extend(
            [
                "Omitted private clarification Q&A transcripts",
                "Omitted internal search diagnostics, quota telemetry and exclusion breakdowns",
                "Omitted employer-owned raw job description and snippet excerpts",
            ]
        )
        if brief.hiring_outlook.suppressed_in_client_view:
            redactions.append("Suppressed Low-confidence planning-default hiring outlook")

        if brief.status == "insufficient_evidence":
            allowed = False
            blocking_reason = (
                "Client handoff is blocked because zero relevant postings were observed. "
                "Gather market evidence before sharing a recommendation brief with a client."
            )
        elif brief.metadata.evidence_expired:
            allowed = False
            blocking_reason = (
                "Client handoff export is blocked because underlying source evidence has expired."
            )
        elif brief.metadata.approval_status != "approved":
            allowed = False
            blocking_reason = (
                f"Revision {brief.metadata.revision_number} is '{brief.metadata.approval_status}'. "
                "Explicitly approve this exact revision before generating a client handoff."
            )
    else:
        if brief.metadata.mode == "offline_demo":
            warnings.append(
                "Generated in Offline Demo mode using deterministic synthetic fixtures."
            )

    return ExportPreviewResponse(
        run_id=brief.metadata.run_id,
        revision_number=brief.metadata.revision_number,
        audience=audience,
        allowed=allowed,
        blocking_reason=blocking_reason,
        approval_status=brief.metadata.approval_status,
        mode=brief.metadata.mode,
        attribution=f"{brief.metadata.provider_attribution} ({brief.metadata.provider_attribution_url})",
        redactions_applied=redactions,
        warnings=warnings,
    )


def project_brief_for_audience(
    brief: MarketBrief,
    audience: Literal["assessment_full", "client_handoff"],
) -> MarketBrief:
    """Project one validated MarketBrief for the requested audience without mutating the original."""
    if audience == "assessment_full":
        return brief.model_copy(
            update={"metadata": brief.metadata.model_copy(update={"audience": "assessment_full"})}
        )

    # Client handoff: redact private Q&A, raw snippet excerpts and internal notes while retaining
    # full traceability to facts, citations, caveats, revision ID, mode and provider attribution.
    redacted_postings = {
        pid: p.model_copy(
            update={
                "snippet_excerpt": None,
                "analyst_override_note": (
                    "Verified by analyst review" if p.analyst_overridden else None
                ),
            }
        )
        for pid, p in brief.evidence.postings.items()
        if p.inclusion_status == "included"
    }

    # Trim fact references to included postings only for clean client citations
    redacted_facts = {
        fid: f.model_copy(
            update={
                "supporting_posting_ids": [
                    pid for pid in f.supporting_posting_ids if pid in redacted_postings
                ],
                "eligible_posting_ids": [
                    pid for pid in f.eligible_posting_ids if pid in redacted_postings
                ],
                "excluded_explanations": {},
            }
        )
        for fid, f in brief.evidence.facts.items()
    }

    redacted_run_notes = brief.run_notes.model_copy(
        update={
            "qa_history": [],
            "exclusion_breakdown": {},
            "execution_trace": [],
            "search_attempts": [],
            "provider_quota_telemetry": None,
            "client_redaction_applied": True,
        }
    )

    return brief.model_copy(
        update={
            "metadata": brief.metadata.model_copy(update={"audience": "client_handoff"}),
            "run_notes": redacted_run_notes,
            "evidence": brief.evidence.model_copy(
                update={"facts": redacted_facts, "postings": redacted_postings}
            ),
        }
    )
