"""Read-only loader and evidence projector for bundled genuine live sample briefs."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from scout.analysis.integrity import verify_brief_integrity
from scout.contracts.api import (
    EvidencePageResponse,
    IntegrityCheckResult,
    LiveSampleSummary,
)
from scout.contracts.brief import MarketBrief
from scout.contracts.provider import LiveJobsProviderId

_SAMPLE_ID_RE = re.compile(r"^[a-z0-9_-]{1,48}$")
_SAMPLE_ORDER = ("ambiguous", "clear")
_SAMPLE_LABELS = {
    "clear": "Clear live intake",
    "ambiguous": "Clarification pause & resume (live)",
}


def _resolve_live_provider(brief: MarketBrief, req: dict[str, Any]) -> LiveJobsProviderId | None:
    raw = req.get("live_provider")
    if raw == "adzuna":
        return "adzuna"
    if raw == "headcount_labs":
        return "headcount_labs"
    src = brief.scope.source_name.lower()
    if "headcount" in src:
        return "headcount_labs"
    if "adzuna" in src:
        return "adzuna"
    return None


def _sample_dir(samples_root: Path, sample_id: str) -> Path | None:
    if not _SAMPLE_ID_RE.match(sample_id):
        return None
    live_root = (samples_root / "live").resolve()
    candidate = (live_root / sample_id).resolve()
    try:
        candidate.relative_to(live_root)
    except ValueError:
        return None
    if not candidate.is_dir() or not (candidate / "brief.json").is_file():
        return None
    return candidate


def load_live_sample(
    samples_root: Path,
    sample_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], MarketBrief, IntegrityCheckResult] | None:
    """Load and validate one genuine live sample folder from `samples/live/<sample_id>`."""
    folder = _sample_dir(samples_root, sample_id)
    if folder is None:
        return None

    brief = MarketBrief.model_validate_json((folder / "brief.json").read_text(encoding="utf-8"))
    req_path = folder / "request.json"
    req_data: dict[str, Any] = (
        json.loads(req_path.read_text(encoding="utf-8")) if req_path.is_file() else {}
    )
    qa_path = folder / "qa.json"
    qa_data: list[dict[str, Any]] = (
        json.loads(qa_path.read_text(encoding="utf-8")) if qa_path.is_file() else []
    )
    integrity = verify_brief_integrity(brief)
    return req_data, qa_data, brief, integrity


def list_live_samples(samples_root: Path) -> list[LiveSampleSummary]:
    """List validated live sample summaries ordered with featured samples first."""
    live_root = samples_root / "live"
    if not live_root.is_dir():
        return []

    raw_ids = [
        p.name
        for p in live_root.iterdir()
        if p.is_dir() and _SAMPLE_ID_RE.match(p.name) and (p / "brief.json").is_file()
    ]
    ordered = [sid for sid in _SAMPLE_ORDER if sid in raw_ids] + sorted(
        sid for sid in raw_ids if sid not in _SAMPLE_ORDER
    )

    items: list[LiveSampleSummary] = []
    for sid in ordered:
        loaded = load_live_sample(samples_root, sid)
        if loaded is None:
            continue
        req_data, qa_data, brief, _integrity = loaded
        items.append(
            LiveSampleSummary(
                sample_id=sid,
                label=_SAMPLE_LABELS.get(sid, sid.replace("_", " ").title()),
                title=f"{brief.scope.effective_role} — {brief.scope.normalized_location}",
                request_text=str(req_data.get("request_text") or brief.scope.original_request),
                effective_role=brief.scope.effective_role,
                normalized_location=brief.scope.normalized_location,
                country_code=brief.scope.country_code,
                live_provider=_resolve_live_provider(brief, req_data),
                source_name=brief.scope.source_name,
                collected_at_utc=brief.scope.collected_at_utc,
                relevant_count=brief.demand.relevant_count,
                comparable_pay_count=brief.compensation.comparable_count,
                hiring_outlook=brief.hiring_outlook.label,
                qa_count=len(qa_data),
                summary=brief.summary,
            )
        )
    return items


def page_brief_evidence(
    *,
    run_id: str,
    revision_number: int,
    brief: MarketBrief,
    fact_id: str | None = None,
    status: str = "all",
    offset: int = 0,
    limit: int = 50,
) -> EvidencePageResponse | None:
    """Filter and paginate EvidencePosting rows for a validated MarketBrief."""
    fact_obj = brief.evidence.facts.get(fact_id) if fact_id else None
    if fact_id and fact_obj is None:
        return None

    postings = list(brief.evidence.postings.values())
    if fact_obj is not None:
        supporting = set(fact_obj.supporting_posting_ids)
        eligible = set(fact_obj.eligible_posting_ids) | set(fact_obj.excluded_explanations.keys())
        relevant_set = supporting | eligible
        postings = [p for p in postings if p.posting_id in relevant_set]
        postings.sort(key=lambda p: (0 if p.posting_id in supporting else 1, p.ref_code))
    else:
        postings.sort(key=lambda p: p.ref_code)

    if status != "all":
        postings = [p for p in postings if p.inclusion_status == status]

    total = len(postings)
    page_rows = postings[offset : offset + limit]

    items: list[dict[str, Any]] = []
    for p in page_rows:
        d = p.model_dump(mode="json")
        if fact_obj is not None:
            d["supports_fact"] = p.posting_id in fact_obj.supporting_posting_ids
            d["fact_exclusion_reason"] = fact_obj.excluded_explanations.get(p.posting_id)
        items.append(d)

    return EvidencePageResponse(
        run_id=run_id,
        revision_number=revision_number,
        fact_id=fact_id,
        fact=fact_obj.model_dump(mode="json") if fact_obj is not None else None,
        status_filter=status,
        total_count=total,
        offset=offset,
        limit=limit,
        items=items,
    )
