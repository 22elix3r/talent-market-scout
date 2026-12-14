"""Revisions, evidence inspection, human corrections, approval, exports and brief comparison."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select

from scout.analysis.compare import compare_brief_revisions
from scout.analysis.integrity import verify_brief_integrity
from scout.analysis.jd_compare import compare_draft_jd_to_brief
from scout.api.deps import (
    AuthContext,
    get_app_db,
    get_app_settings,
    raise_api_error,
    require_auth,
)
from scout.briefs.live_samples import load_live_sample
from scout.briefs.projections import build_export_preview
from scout.briefs.revisions import apply_human_corrections_and_recompute
from scout.contracts.api import (
    ApproveRevisionRequest,
    BriefComparisonResponse,
    CreateCorrectionRevisionRequest,
    DraftJDCompareRequest,
    DraftJDComparisonResponse,
    EvidencePageResponse,
    ExportPreviewResponse,
    IntegrityCheckResult,
    RevisionSummary,
)
from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import ExtractionRow, SearchPlan
from scout.contracts.provider import NormalizedPosting
from scout.exports.json_export import render_brief_json
from scout.exports.markdown_export import render_brief_markdown
from scout.exports.pdf_export import render_brief_pdf
from scout.providers.adzuna import ADZUNA_CONTRACT
from scout.providers.fixtures import FIXTURE_CONTRACT
from scout.providers.headcount_labs import HEADCOUNT_LABS_CONTRACT
from scout.settings import Settings
from scout.storage.database import DatabaseManager
from scout.storage.models import (
    AuditEventRow,
    HumanCorrectionRow,
    PostingExtractionRow,
    SourceObservationRow,
)
from scout.storage.repositories import (
    RepositoryError,
    approve_brief_revision,
    get_brief_revision,
    get_recent_corrections,
    get_run_for_profile,
    invalidate_prior_approvals,
    list_brief_revisions,
    save_brief_revision,
)

router = APIRouter(prefix="/api/v1", tags=["revisions"])


@router.get("/runs/{run_id}/revisions/{rev}", response_model=MarketBrief)
async def get_revision(
    run_id: str,
    rev: int,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> MarketBrief:
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        row = await get_brief_revision(session, run_id, rev)
    if row is None:
        raise_api_error(
            status_code=404, error_code="revision_not_found", message=f"Revision {rev} not found."
        )
        raise AssertionError
    return MarketBrief.model_validate(row.brief_json)


@router.get("/runs/{run_id}/revisions/{rev}/evidence", response_model=EvidencePageResponse)
async def get_revision_evidence(
    run_id: str,
    rev: int,
    fact_id: str | None = Query(default=None),
    status: Literal["all", "included", "excluded", "uncertain", "duplicate", "unprocessed"] = Query(
        default="all"
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> EvidencePageResponse:
    """Serve paged evidence records filtered by fact_id and/or inclusion status."""
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        row = await get_brief_revision(session, run_id, rev)
    if row is None:
        raise_api_error(
            status_code=404, error_code="revision_not_found", message=f"Revision {rev} not found."
        )
        raise AssertionError

    brief = MarketBrief.model_validate(row.brief_json)
    fact_obj = brief.evidence.facts.get(fact_id) if fact_id else None
    if fact_id and fact_obj is None:
        raise_api_error(
            status_code=404,
            error_code="fact_not_found",
            message=f"Evidence fact '{fact_id}' not found in revision {rev}.",
        )

    postings = list(brief.evidence.postings.values())
    if fact_obj is not None:
        supporting = set(fact_obj.supporting_posting_ids)
        eligible = set(fact_obj.eligible_posting_ids) | set(fact_obj.excluded_explanations.keys())
        relevant_set = supporting | eligible
        postings = [p for p in postings if p.posting_id in relevant_set]
        # Sort supporting records first, then excluded/others
        postings.sort(key=lambda p: (0 if p.posting_id in supporting else 1, p.ref_code))
    else:
        postings.sort(key=lambda p: p.ref_code)

    if status != "all":
        postings = [p for p in postings if p.inclusion_status == status]

    total = len(postings)
    page_items = []
    for p in postings[offset : offset + limit]:
        item = p.model_dump(mode="json")
        if fact_obj is not None:
            item["supports_selected_fact"] = p.posting_id in fact_obj.supporting_posting_ids
            item["selected_fact_exclusion"] = fact_obj.excluded_explanations.get(p.posting_id)
        page_items.append(item)

    return EvidencePageResponse(
        run_id=run_id,
        revision_number=rev,
        fact_id=fact_id,
        fact=fact_obj.model_dump(mode="json") if fact_obj is not None else None,
        status_filter=status,
        total_count=total,
        offset=offset,
        limit=limit,
        items=page_items,
    )


@router.post("/runs/{run_id}/revisions", response_model=MarketBrief, status_code=201)
async def create_corrected_revision(
    run_id: str,
    body: CreateCorrectionRevisionRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> MarketBrief:
    """Validate anchored human corrections, recompute deterministically into rev+1 and invalidate prior approvals."""
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
            raise AssertionError

        base_rev = await get_brief_revision(session, run_id, body.base_revision_number)
        if base_rev is None:
            raise_api_error(
                status_code=404,
                error_code="revision_not_found",
                message=f"Base revision {body.base_revision_number} not found.",
            )
            raise AssertionError
        if base_rev.evidence_expired:
            raise_api_error(
                status_code=409,
                error_code="evidence_expired",
                message="Source evidence for this run has expired; exact recomputation is disabled.",
            )

        base_brief = MarketBrief.model_validate(base_rev.brief_json)
        all_revs = await list_brief_revisions(session, run_id)
        next_rev_num = max(r.revision_number for r in all_revs) + 1

        # Load frozen normalized postings & extractions from PostgreSQL (zero provider calls / zero tokens!)
        obs_rows = list(
            (
                await session.execute(
                    select(SourceObservationRow).where(SourceObservationRow.run_id == run_id)
                )
            )
            .scalars()
            .all()
        )
        postings = {
            r.posting_id: NormalizedPosting.model_validate(r.normalized_json) for r in obs_rows
        }
        ext_rows = list(
            (
                await session.execute(
                    select(PostingExtractionRow).where(PostingExtractionRow.run_id == run_id)
                )
            )
            .scalars()
            .all()
        )
        extractions = {
            r.posting_id: ExtractionRow.model_validate(r.extraction_json) for r in ext_rows
        }

        # Reconstruct prior overrides up to base_revision_number
        prior_corrs = await get_recent_corrections(session, run_id)
        existing_overrides: dict[str, dict[str, Any]] = {}
        for c in prior_corrs:
            if c.target_revision_number <= body.base_revision_number:
                existing_overrides[c.posting_id] = dict(c.after_json or {})

        plan = (
            SearchPlan.model_validate(run.proposed_plan_json)
            if run.proposed_plan_json
            else SearchPlan(
                primary_query=base_brief.scope.effective_role,
                title_variants=base_brief.scope.title_variants_searched
                or [base_brief.scope.effective_role],
                country_code=base_brief.scope.country_code,
                location_display=base_brief.scope.normalized_location,
                location_query=base_brief.scope.normalized_location,
                lookback_days=base_brief.scope.lookback_days_effective,
                currency=base_brief.scope.currency,
                include_keywords=list(base_brief.scope.include_keywords),
                exclude_keywords=list(base_brief.scope.exclude_keywords),
                approved=True,
            )
        )
        if run.mode == "live_research":
            provider_id = (
                base_brief.metadata.provider_id
                or str((run.constraints_json or {}).get("live_provider") or "")
            ).strip().lower()
            if (
                provider_id == "headcount_labs"
                or "headcount labs" in base_brief.scope.source_name.lower()
            ):
                contract = HEADCOUNT_LABS_CONTRACT
            else:
                contract = ADZUNA_CONTRACT
        else:
            contract = FIXTURE_CONTRACT

        try:
            new_brief, _merged_ov, audit_records, diff_summary = (
                apply_human_corrections_and_recompute(
                    base_brief=base_brief,
                    postings=postings,
                    duplicate_records=[],
                    extractions=extractions,
                    plan=plan,
                    provider_contract=contract,
                    existing_overrides=existing_overrides,
                    corrections=body.corrections,
                    new_revision_number=next_rev_num,
                    analyst_note=body.analyst_note,
                )
            )
        except ValueError as exc:
            raise_api_error(status_code=400, error_code="invalid_correction", message=str(exc))
            raise

        # Preserve original revision intact; invalidate earlier approvals when evidence changes
        await invalidate_prior_approvals(session, run_id)
        await save_brief_revision(
            session,
            run_id=run_id,
            revision_number=next_rev_num,
            parent_revision_number=body.base_revision_number,
            brief_json=new_brief.model_dump(mode="json"),
            provenance_fingerprint=new_brief.metadata.provenance_fingerprint,
            diff_summary=diff_summary,
        )
        for rec in audit_records:
            session.add(
                HumanCorrectionRow(
                    run_id=run_id,
                    base_revision_number=body.base_revision_number,
                    target_revision_number=next_rev_num,
                    posting_id=str(rec["posting_id"]),
                    before_json=dict(rec["before"]),
                    after_json=dict(rec["after"]),
                    source_reference=str(rec["source_reference"]),
                    reason=str(rec["reason"]),
                    analyst_note=body.analyst_note,
                )
            )
        run.latest_revision_number = next_rev_num
        run.relevant_count = new_brief.demand.relevant_count
        run.hiring_outlook = new_brief.hiring_outlook.label
        run.version += 1
        session.add(
            AuditEventRow(
                profile_id=auth.profile.id,
                run_id=run_id,
                action="revision_corrected",
                detail_json={
                    "base_revision": body.base_revision_number,
                    "new_revision": next_rev_num,
                    "correction_count": len(body.corrections),
                },
            )
        )
        await session.commit()
    return new_brief


@router.post("/runs/{run_id}/revisions/{rev}/approve", response_model=RevisionSummary)
async def approve_revision(
    run_id: str,
    rev: int,
    body: ApproveRevisionRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> RevisionSummary:
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        try:
            row = await approve_brief_revision(
                session, auth.profile.id, run_id, rev, reviewer_note=body.reviewer_note
            )
            await session.commit()
        except RepositoryError as exc:
            await session.rollback()
            raise_api_error(
                status_code=exc.status_code, error_code=exc.error_code, message=exc.message
            )
            raise

    return RevisionSummary(
        revision_number=row.revision_number,
        parent_revision_number=row.parent_revision_number,
        approval_status=row.approval_status,  # type: ignore[arg-type]
        approved_at_utc=row.approved_at,
        created_at_utc=row.created_at,
        diff_summary=list(row.diff_summary_json or []),
    )


@router.get("/runs/{run_id}/revisions/{rev}/export/preview", response_model=ExportPreviewResponse)
async def preview_export(
    run_id: str,
    rev: int,
    audience: Literal["assessment_full", "client_handoff"] = Query(default="assessment_full"),
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> ExportPreviewResponse:
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        row = await get_brief_revision(session, run_id, rev)
    if row is None:
        raise_api_error(
            status_code=404, error_code="revision_not_found", message="Revision not found."
        )
        raise AssertionError
    brief = MarketBrief.model_validate(row.brief_json)
    return build_export_preview(brief, audience=audience)


@router.get("/runs/{run_id}/revisions/{rev}/export")
async def export_revision(
    run_id: str,
    rev: int,
    audience: Literal["assessment_full", "client_handoff"] = Query(default="assessment_full"),
    export_format: Literal["json", "markdown", "pdf"] = Query(alias="format", default="json"),
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> Response:
    """Validate audience & approval gates, then stream JSON, Markdown or print-ready PDF."""
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        row = await get_brief_revision(session, run_id, rev)
        if row is None:
            raise_api_error(
                status_code=404, error_code="revision_not_found", message="Revision not found."
            )
            raise AssertionError

        brief = MarketBrief.model_validate(row.brief_json)
        integrity = verify_brief_integrity(brief)
        if not integrity.passed:
            raise_api_error(
                status_code=409,
                error_code="integrity_check_failed",
                message=(
                    "Pre-export evidence integrity verification failed: "
                    + "; ".join(integrity.discrepancies[:3])
                ),
                recovery_action="Recompute the revision from frozen evidence before exporting.",
            )
        preview = build_export_preview(brief, audience=audience)
        if not preview.allowed:
            raise_api_error(
                status_code=409,
                error_code="export_blocked",
                message=preview.blocking_reason or "Export is not permitted for this revision.",
                recovery_action="Approve this exact revision or ensure evidence is present before exporting.",
            )

        session.add(
            AuditEventRow(
                profile_id=auth.profile.id,
                run_id=run_id,
                action="brief_exported",
                detail_json={
                    "revision_number": rev,
                    "audience": audience,
                    "format": export_format,
                },
            )
        )
        await session.commit()

    safe_slug = f"scout-{run_id}-v{rev}-{audience}"
    if export_format == "json":
        content_str = render_brief_json(brief, audience=audience)
        return Response(
            content=content_str,
            media_type="application/json; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_slug}.json"',
                "Cache-Control": "no-store",
            },
        )
    if export_format == "markdown":
        content_str = render_brief_markdown(brief, audience=audience)
        return Response(
            content=content_str,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_slug}.md"',
                "Cache-Control": "no-store",
            },
        )
    pdf_bytes = render_brief_pdf(brief, audience=audience)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_slug}.pdf"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/runs/{run_id}/revisions/{rev}/integrity", response_model=IntegrityCheckResult)
async def check_revision_integrity(
    run_id: str,
    rev: int,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> IntegrityCheckResult:
    """Independently verify that every brief statistic reconciles with stored evidence."""
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        row = await get_brief_revision(session, run_id, rev)
    if row is None:
        raise_api_error(
            status_code=404, error_code="revision_not_found", message=f"Revision {rev} not found."
        )
        raise AssertionError
    brief = MarketBrief.model_validate(row.brief_json)
    return verify_brief_integrity(brief)


@router.post(
    "/runs/{run_id}/revisions/{rev}/compare-draft-jd",
    response_model=DraftJDComparisonResponse,
)
async def compare_draft_jd(
    run_id: str,
    rev: int,
    body: DraftJDCompareRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> DraftJDComparisonResponse:
    """Compare a client's draft job description against a completed market brief revision."""
    async with db.session() as session:
        run = await get_run_for_profile(session, auth.profile.id, run_id)
        if run is None:
            raise_api_error(status_code=404, error_code="run_not_found", message="Run not found.")
        row = await get_brief_revision(session, run_id, rev)
    if row is None:
        raise_api_error(
            status_code=404, error_code="revision_not_found", message=f"Revision {rev} not found."
        )
        raise AssertionError
    brief = MarketBrief.model_validate(row.brief_json)
    return compare_draft_jd_to_brief(brief, body)


async def _resolve_comparable_brief(
    *,
    run_id_or_sample: str,
    rev: int,
    profile_id: str,
    db: DatabaseManager,
    settings: Settings,
) -> MarketBrief:
    """Load either a profile-owned brief revision or a supplied live sample (`sample:<id>`)."""
    if run_id_or_sample.startswith("sample:"):
        sample_id = run_id_or_sample.removeprefix("sample:")
        loaded = load_live_sample(settings.scout_samples_dir, sample_id)
        if loaded is None:
            raise_api_error(
                status_code=404,
                error_code="sample_not_found",
                message=f"Supplied live sample '{sample_id}' was not found.",
            )
        _req, _qa, sample_brief, _integrity = loaded
        return sample_brief

    async with db.session() as session:
        run = await get_run_for_profile(session, profile_id, run_id_or_sample)
        if run is None:
            raise_api_error(
                status_code=404,
                error_code="run_not_found",
                message="One or both selected runs were not found in your profile.",
            )
        row = await get_brief_revision(session, run_id_or_sample, rev)
    if row is None:
        raise_api_error(
            status_code=404,
            error_code="revision_not_found",
            message="One or both requested brief revisions do not exist.",
        )
        raise AssertionError
    return MarketBrief.model_validate(row.brief_json)


@router.get("/compare", response_model=BriefComparisonResponse)
async def compare_revisions(
    left_run_id: str = Query(...),
    left_rev: int = Query(default=1, ge=1),
    right_run_id: str = Query(...),
    right_rev: int = Query(default=1, ge=1),
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
    settings: Settings = Depends(get_app_settings),
) -> BriefComparisonResponse:
    """Compare two profile-owned saved revisions or supplied live samples with guardrails."""
    left_brief = await _resolve_comparable_brief(
        run_id_or_sample=left_run_id,
        rev=left_rev,
        profile_id=auth.profile.id,
        db=db,
        settings=settings,
    )
    right_brief = await _resolve_comparable_brief(
        run_id_or_sample=right_run_id,
        rev=right_rev,
        profile_id=auth.profile.id,
        db=db,
        settings=settings,
    )
    return compare_brief_revisions(left_brief, right_brief)
