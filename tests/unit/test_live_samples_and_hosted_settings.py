"""Unit tests validating genuine live sample artifacts and hosted deployment settings."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from scout.analysis.integrity import verify_brief_integrity
from scout.briefs.live_samples import list_live_samples, load_live_sample, page_brief_evidence
from scout.contracts.brief import MarketBrief
from scout.exports.json_export import render_brief_json
from scout.exports.markdown_export import render_brief_markdown
from scout.exports.pdf_export import render_brief_pdf
from scout.settings import Settings

_SAMPLES_ROOT = Path(__file__).resolve().parents[2] / "samples"
_SECRET_OR_TRACKING_RE = re.compile(
    r"(?:AIza[0-9A-Za-z\-_]{25,}|sk-(?:ant-|proj-)?[A-Za-z0-9\-_]{20,}|"
    r"gsk_[A-Za-z0-9]{20,}|(?:jc|ar)_live_[A-Za-z0-9._\-]{10,}|"
    r"utm_source=|app_id=|app_key=|api_key=)"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


@pytest.mark.parametrize("sample_id", ["clear", "ambiguous"])
def test_live_sample_folder_integrity_exports_and_public_hygiene(sample_id: str) -> None:
    folder = _SAMPLES_ROOT / "live" / sample_id
    assert folder.is_dir(), f"Missing live sample directory {folder}"
    for name in ("request.json", "qa.json", "brief.json", "brief.md"):
        assert (folder / name).is_file(), f"Missing {name} in {folder}"

    req = json.loads((folder / "request.json").read_text(encoding="utf-8"))
    qa = json.loads((folder / "qa.json").read_text(encoding="utf-8"))
    brief = MarketBrief.model_validate_json((folder / "brief.json").read_text(encoding="utf-8"))
    md_disk = (folder / "brief.md").read_text(encoding="utf-8")

    assert req["mode"] == "live_research"
    assert brief.metadata.mode == "live_research"
    assert brief.demand.relevant_count > 0
    assert brief.metadata.provider_attribution
    assert brief.metadata.provider_attribution_url.startswith("https://")
    if sample_id == "clear":
        assert qa == []
        assert brief.run_notes.qa_history == []
    else:
        assert len(qa) >= 1
        assert len(brief.run_notes.qa_history) == len(qa)

    # Independent integrity gate passes 100%
    integrity = verify_brief_integrity(brief)
    assert integrity.passed, f"{sample_id} integrity discrepancies: {integrity.discrepancies}"
    assert len(integrity.checks_run) == 7

    # No raw exception class names or stiff filler prose leaked into published samples
    for warning in brief.run_notes.warnings:
        assert "ValueError" not in warning
        assert "RuntimeError" not in warning
    assert "however, observe that" not in brief.summary.lower()
    assert "however, observe that" not in md_disk.lower()

    # Public repository hygiene: zero raw descriptions, zero credentials, zero emails
    for p in brief.evidence.postings.values():
        assert p.snippet_excerpt is None, f"Raw description leaked in {sample_id}:{p.posting_id}"
    for name in ("request.json", "qa.json", "brief.json", "brief.md"):
        text = (folder / name).read_text(encoding="utf-8")
        assert not _SECRET_OR_TRACKING_RE.search(text), f"Sensitive pattern in {sample_id}/{name}"
        assert not _EMAIL_RE.search(text), f"Email leaked in {sample_id}/{name}"

    # All three deterministic exporters render cleanly from the saved sample brief
    rendered_json = render_brief_json(brief, audience="assessment_full")
    rendered_md = render_brief_markdown(brief, audience="assessment_full")
    rendered_pdf = render_brief_pdf(brief, audience="assessment_full")
    assert MarketBrief.model_validate_json(rendered_json).metadata.run_id == brief.metadata.run_id
    assert brief.scope.source_name in rendered_md
    assert brief.scope.source_name in md_disk
    assert rendered_pdf.startswith(b"%PDF")
    assert len(rendered_pdf) > 2000

    approved_brief = brief.model_copy(
        update={"metadata": brief.metadata.model_copy(update={"approval_status": "approved"})}
    )
    client_pdf = render_brief_pdf(approved_brief, audience="client_handoff")
    assert client_pdf.startswith(b"%PDF")


def test_live_samples_loader_and_path_traversal_guard() -> None:
    summaries = list_live_samples(_SAMPLES_ROOT)
    ids = {s.sample_id for s in summaries}
    assert {"clear", "ambiguous"}.issubset(ids)
    # At least one live sample uses Adzuna and one uses Headcount Labs
    providers = {s.live_provider for s in summaries}
    assert "adzuna" in providers
    assert "headcount_labs" in providers

    assert load_live_sample(_SAMPLES_ROOT, "../clear") is None
    assert load_live_sample(_SAMPLES_ROOT, "does_not_exist") is None

    loaded = load_live_sample(_SAMPLES_ROOT, "ambiguous")
    assert loaded is not None
    _req, qa, brief, integrity = loaded
    assert len(qa) >= 1
    assert integrity.passed
    ev_page = page_brief_evidence(
        run_id=brief.metadata.run_id,
        revision_number=brief.metadata.revision_number,
        brief=brief,
        fact_id="demand.relevant_volume",
        status="included",
    )
    assert ev_page is not None
    assert ev_page.total_count == brief.demand.relevant_count
    assert len(ev_page.items) > 0


def test_hosted_settings_preserve_local_defaults_and_parse_csv_hosts() -> None:
    local_cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert local_cfg.scout_reviewer_invites_enabled is False
    assert local_cfg.scout_cookie_secure is False
    assert local_cfg.scout_default_mode == "offline_demo"
    assert "127.0.0.1" in local_cfg.effective_allowed_hosts

    hosted_cfg = Settings(  # type: ignore[call-arg]
        _env_file=None,
        scout_public_base_url="https://scout.example.com/",
        scout_allowed_hosts="127.0.0.1, localhost",  # type: ignore[arg-type]
        scout_cookie_secure=True,
        scout_reviewer_invites_enabled=True,
    )
    assert hosted_cfg.public_base_url_clean == "https://scout.example.com"
    assert hosted_cfg.effective_allowed_hosts == {"127.0.0.1", "localhost", "scout.example.com"}
    assert hosted_cfg.scout_cookie_secure is True
    assert hosted_cfg.scout_reviewer_invites_enabled is True


def test_unlimited_reviewer_invite_summary_and_request_contract() -> None:
    from datetime import UTC, datetime, timedelta

    from scout.api.routes.auth import _build_auth_status
    from scout.api.routes.reviewer import _to_invite_item
    from scout.contracts.api import CreateReviewerInviteRequest
    from scout.storage.models import ProfileRow, ReviewerInviteRow

    req = CreateReviewerInviteRequest(label="Unlimited review", max_live_runs=0)
    assert req.max_live_runs == 0

    now = datetime.now(UTC)
    invite = ReviewerInviteRow(
        id="inv_unlimited",
        label="Unlimited review",
        token_hash="hash",
        max_live_runs=0,
        live_runs_used=12,
        max_sessions=200,
        sessions_created=4,
        expires_at=now + timedelta(days=7),
        created_at=now,
    )
    profile = ProfileRow(
        id="rev_1",
        username="reviewer-1",
        password_hash="x",
        is_owner=False,
        invite_id=invite.id,
    )

    auth_status = _build_auth_status(
        owner_initialized=True,
        profile=profile,
        csrf_token="csrf",
        invite=invite,
    )
    assert auth_status.reviewer_invite is not None
    assert auth_status.reviewer_invite.max_live_runs == 0
    assert auth_status.reviewer_invite.live_runs_used == 12
    assert auth_status.reviewer_invite.remaining_live_runs > 0

    item = _to_invite_item(invite, now=now)
    assert item.max_live_runs == 0
    assert item.remaining_live_runs > 0
