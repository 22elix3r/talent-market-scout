"""Unit tests for compensation math, skills, confidence, outlook, revisions, exports & security."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from langgraph.checkpoint.memory import MemorySaver

from scout import METHOD_VERSION
from scout.analysis.compare import compare_brief_revisions
from scout.analysis.composer import replay_brief_from_records
from scout.analysis.metrics import compute_market_analysis
from scout.analysis.skills import (
    canonicalize_skill,
    extract_verified_skills_from_text,
    verify_skill_spans,
)
from scout.briefs.projections import build_export_preview, project_brief_for_audience
from scout.briefs.revisions import apply_human_corrections_and_recompute
from scout.contracts.api import CorrectionItem
from scout.contracts.brief import MarketBrief
from scout.contracts.graph_io import ExtractionRow, SearchPlan, SkillSpan
from scout.contracts.provider import NormalizedPosting
from scout.exports.json_export import render_brief_json
from scout.exports.markdown_export import render_brief_markdown
from scout.exports.pdf_export import render_brief_pdf
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.state import GraphRuntimeDeps
from scout.providers.fixtures import FIXTURE_CONTRACT, FixtureJobsProvider
from scout.providers.llm import ScriptedScoutModel
from scout.security import (
    hash_password,
    minimize_outbound_text,
    redact_secrets,
    sanitize_untrusted_ad_text,
    sanitize_url_for_logs,
    validate_external_link,
    verify_password,
)
from scout.settings import Settings


def _make_plan(currency: str = "USD", country: str = "us") -> SearchPlan:
    return SearchPlan(
        primary_query="Software Engineer",
        title_variants=["Software Engineer", "Backend Software Engineer"],
        country_code=country,  # type: ignore[arg-type]
        location_display="Austin, Texas, US" if country == "us" else "Bengaluru, India",
        location_query="Austin" if country == "us" else "Bengaluru",
        lookback_days=30,
        currency=currency,  # type: ignore[arg-type]
        approved=True,
    )


def test_worked_synthetic_pay_calculation_exact_match() -> None:
    """Section 5 exact worked test: 8 ads -> 6/8 disclosed (75%), 5/8 comparable (62.5%), median 100k, IQR 90k-110k."""
    as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    plan = _make_plan("USD", "us")

    specs = [
        ("p1", 80_000.0, 80_000.0, False, "Annual salary $80,000 per year."),
        ("p2", 90_000.0, 90_000.0, False, "Annual salary $90,000 per year."),
        ("p3", 100_000.0, 100_000.0, False, "Annual salary $100,000 per year."),
        ("p4", 110_000.0, 110_000.0, False, "Annual salary $110,000 per year."),
        ("p5", 120_000.0, 120_000.0, False, "Annual salary $120,000 per year."),
        ("p6", 105_000.0, 115_000.0, True, "Competitive compensation."),  # predicted!
        ("p7", None, None, False, "Pay listed as $95,000."),  # disclosed unknown period!
        ("p8", None, None, False, "Salary commensurate with experience."),  # missing!
    ]
    postings: dict[str, NormalizedPosting] = {}
    extractions: dict[str, ExtractionRow] = {}
    for pid, lo, hi, pred, snip in specs:
        postings[pid] = NormalizedPosting(
            posting_id=pid,
            provider="test",
            provider_id=pid,
            title_raw="Software Engineer",
            title_normalized="software engineer",
            employer_raw=f"Corp {pid}",
            employer_normalized=f"corp {pid}",
            location_raw="Austin, TX",
            location_normalized="austin tx",
            country_code="us",
            created_at_utc=as_of - timedelta(days=5),
            snippet_sanitized=snip,
            salary_min=lo,
            salary_max=hi,
            salary_is_predicted=pred,
            currency="USD",
        )
        extractions[pid] = ExtractionRow(
            posting_id=pid, relevance="relevant", relevance_reason="Matches SWE"
        )

    analysis = compute_market_analysis(
        postings=postings,
        duplicate_records=[],
        extractions=extractions,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=8,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        qa_history=[],
        expansions_performed=[],
        pages_fetched=1,
        failed_pages=0,
        truncated_retrieval=False,
        assumptions=[],
        warnings=[],
        method_version=METHOD_VERSION,
    )

    c = analysis.compensation
    assert c.relevant_count == 8
    assert c.disclosed_count == 6
    assert c.disclosure_rate == pytest.approx(0.75)
    assert c.comparable_count == 5
    assert c.comparable_coverage == pytest.approx(0.625)
    assert c.median == pytest.approx(100_000.0)
    assert c.p25 == pytest.approx(90_000.0)
    assert c.p75 == pytest.approx(110_000.0)
    assert c.predicted_excluded_count == 1

    # Clicking median reveals 5 included IDs and explains all 3 exclusions
    pay_fact = analysis.evidence.facts["compensation.median_and_band"]
    assert sorted(pay_fact.supporting_posting_ids) == ["p1", "p2", "p3", "p4", "p5"]
    assert set(pay_fact.excluded_explanations.keys()) == {"p6", "p7", "p8"}
    assert "predicted" in pay_fact.excluded_explanations["p6"].lower()


@pytest.mark.parametrize("sample_n", [0, 1, 4, 5])
def test_edge_sample_sizes_0_1_4_5(sample_n: int) -> None:
    as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    plan = _make_plan("USD", "us")
    postings: dict[str, NormalizedPosting] = {}
    extractions: dict[str, ExtractionRow] = {}
    for i in range(sample_n):
        pid = f"s{i + 1}"
        sal = 100_000.0 + i * 10_000.0
        postings[pid] = NormalizedPosting(
            posting_id=pid,
            provider="test",
            provider_id=pid,
            title_raw="Software Engineer",
            title_normalized="software engineer",
            employer_raw=f"Emp {i + 1}",
            country_code="us",
            created_at_utc=as_of - timedelta(days=3),
            snippet_sanitized=f"Python and PostgreSQL role paying ${int(sal):,} per year.",
            salary_min=sal,
            salary_max=sal,
            salary_is_predicted=False,
            currency="USD",
        )
        extractions[pid] = ExtractionRow(
            posting_id=pid,
            relevance="relevant",
            relevance_reason="Matches",
            skills=extract_verified_skills_from_text(
                "Software Engineer", postings[pid].snippet_sanitized
            ),
        )

    brief = replay_brief_from_records(
        postings=postings,
        duplicate_records=[],
        extractions=extractions,
        plan=plan,
        original_request="Software Engineer, Austin",
        requested_role="Software Engineer",
        requested_location="Austin",
        currency_source="market_default",
        run_id=f"sz_{sample_n}",
        revision_number=1,
        parent_revision_number=None,
        mode="offline_demo",
        model_id="scripted-offline-v1",
        provider_contract=FIXTURE_CONTRACT,
        as_of=as_of,
        lookback_days_requested=30,
        lookback_days_effective=30,
        raw_rows_fetched=sample_n,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        qa_history=[],
        expansions_performed=[],
        pages_fetched=1,
        failed_pages=0,
        truncated_retrieval=False,
        assumptions=[],
        warnings=[],
    )
    if sample_n == 0:
        assert brief.status == "insufficient_evidence"
        assert brief.recommendations.salary_band.available is False
        assert brief.compensation.median is None
    elif sample_n in {1, 4}:
        assert brief.compensation.descriptive_only is True
        assert brief.recommendations.salary_band.available is False
    elif sample_n == 5:
        assert brief.compensation.descriptive_only is False
        assert brief.recommendations.salary_band.available is True


def test_skill_aliases_java_vs_javascript_and_span_verification() -> None:
    assert canonicalize_skill("Postgres") == "PostgreSQL"
    assert canonicalize_skill("k8s") == "Kubernetes"
    assert canonicalize_skill("Java") == "Java"
    assert canonicalize_skill("JavaScript") == "JavaScript"

    # Snippet mentions JavaScript ONLY -> must NOT extract Java!
    js_only = extract_verified_skills_from_text(
        "Frontend Engineer", "Build interfaces with JavaScript, React, Next.js and Postgres."
    )
    names = {s.canonical_skill for s in js_only}
    assert "JavaScript" in names
    assert "PostgreSQL" in names
    assert "Java" not in names

    # Fabricated span rejected by verify_skill_spans
    verified = verify_skill_spans(
        [
            SkillSpan(raw_mention="Rust", quoted_span="Rust", source_field="snippet"),
            SkillSpan(raw_mention="Postgres", quoted_span="Postgres", source_field="snippet"),
        ],
        title="Data Analyst",
        snippet="Work with SQL and Postgres.",
    )
    assert [s.canonical_skill for s in verified] == ["PostgreSQL"]


def test_outlook_favourable_and_instability_downgrade() -> None:
    as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    plan = _make_plan("USD", "us")

    # 12 recent ads, 3 distinct employers, 2 ads in past week, not truncated -> Favourable
    postings: dict[str, NormalizedPosting] = {}
    extractions: dict[str, ExtractionRow] = {}
    for i in range(12):
        pid = f"fav{i}"
        age = 3 if i < 2 else 15
        postings[pid] = NormalizedPosting(
            posting_id=pid,
            provider="test",
            provider_id=pid,
            title_raw="Software Engineer",
            title_normalized="software engineer",
            employer_raw=f"Employer {(i % 3) + 1}",
            country_code="us",
            created_at_utc=as_of - timedelta(days=age),
            snippet_sanitized="Python and SQL.",
        )
        extractions[pid] = ExtractionRow(
            posting_id=pid, relevance="relevant", relevance_reason="Match"
        )
    analysis = compute_market_analysis(
        postings=postings,
        duplicate_records=[],
        extractions=extractions,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=12,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        qa_history=[],
        expansions_performed=[],
        pages_fetched=1,
        failed_pages=0,
        truncated_retrieval=False,
        assumptions=[],
        warnings=[],
        method_version=METHOD_VERSION,
    )
    assert analysis.hiring_outlook.label == "Favourable"

    # Instability check: 2 disjoint query variants with >=10 comparable ads differing >25% in median
    inst_posts: dict[str, NormalizedPosting] = {}
    inst_exts: dict[str, ExtractionRow] = {}
    for i in range(12):
        for variant, sal in (("Software Engineer", 100_000.0), ("Staff Architect", 220_000.0)):
            pid = f"{variant[:3]}_{i}"
            inst_posts[pid] = NormalizedPosting(
                posting_id=pid,
                provider="test",
                provider_id=pid,
                title_raw=variant,
                title_normalized=variant.lower(),
                employer_raw=f"Co {i}",
                country_code="us",
                created_at_utc=as_of - timedelta(days=5),
                snippet_sanitized=f"Salary ${int(sal):,} per year.",
                salary_min=sal,
                salary_max=sal,
                salary_is_predicted=False,
                currency="USD",
                query_variant=variant,
            )
            inst_exts[pid] = ExtractionRow(
                posting_id=pid, relevance="relevant", relevance_reason="Match"
            )
    inst_analysis = compute_market_analysis(
        postings=inst_posts,
        duplicate_records=[],
        extractions=inst_exts,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=24,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        qa_history=[],
        expansions_performed=[],
        pages_fetched=2,
        failed_pages=0,
        truncated_retrieval=False,
        assumptions=[],
        warnings=[],
        method_version=METHOD_VERSION,
    )
    comp_ins = next(
        i for i in inst_analysis.insights if i.insight_id == "insight.compensation_band"
    )
    assert comp_ins.confidence == "Low"
    assert comp_ins.confidence_detail.capped_or_downgraded_reason is not None


@pytest.mark.asyncio
async def test_201_postings_parallel_vs_sequential_parity_and_exports_and_corrections() -> None:
    settings = Settings()
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = GraphRuntimeDeps(
        provider=FixtureJobsProvider(), model=ScriptedScoutModel(), settings=settings
    )

    st_par = make_initial_state(
        run_id="par201",
        profile_id="p1",
        request_text="High Volume 250 Software Engineer, Austin",
        constraints={"target_relevant_postings": 205, "max_pages_per_round": 5},
        sequential_analysis=False,
    )
    st_seq = make_initial_state(
        run_id="par201",
        profile_id="p1",
        request_text="High Volume 250 Software Engineer, Austin",
        constraints={"target_relevant_postings": 205, "max_pages_per_round": 5},
        sequential_analysis=True,
    )
    r_par = await graph.ainvoke(
        st_par, config={"configurable": {"thread_id": "t_p201", "deps": deps}}
    )
    r_seq = await graph.ainvoke(
        st_seq, config={"configurable": {"thread_id": "t_s201", "deps": deps}}
    )

    b_par = MarketBrief.model_validate(r_par["brief"])
    b_seq = MarketBrief.model_validate(r_seq["brief"])
    assert b_par.demand.relevant_count >= 201
    assert b_par.demand.relevant_count == b_seq.demand.relevant_count
    assert b_par.compensation.median == b_seq.compensation.median
    assert b_par.compensation.p25 == b_seq.compensation.p25
    assert b_par.compensation.p75 == b_seq.compensation.p75

    # JSON, Markdown and PDF render from same validated brief with mode & revision
    j_str = render_brief_json(b_par, "assessment_full")
    m_str = render_brief_markdown(b_par, "assessment_full")
    pdf_bytes = render_brief_pdf(b_par, "assessment_full")
    assert json.loads(j_str)["metadata"]["revision_number"] == 1
    assert "Offline Demo" in m_str
    assert pdf_bytes.startswith(b"%PDF-")

    # Client handoff blocked until approved; once approved, omits private Q&A & raw snippets
    preview_unapproved = build_export_preview(b_par, "client_handoff")
    assert preview_unapproved.allowed is False
    approved_brief = b_par.model_copy(
        update={"metadata": b_par.metadata.model_copy(update={"approval_status": "approved"})}
    )
    preview_approved = build_export_preview(approved_brief, "client_handoff")
    assert preview_approved.allowed is True
    client_proj = project_brief_for_audience(approved_brief, "client_handoff")
    assert client_proj.run_notes.qa_history == []
    assert client_proj.run_notes.client_redaction_applied is True
    assert all(p.snippet_excerpt is None for p in client_proj.evidence.postings.values())

    # Human correction recomputes into v2 while preserving v1
    postings_map = {
        pid: NormalizedPosting.model_validate(v) for pid, v in r_par["postings"].items()
    }
    extractions_map = {pid: ExtractionRow.model_validate(v) for pid, v in r_par["analyses"].items()}
    first_pid = sorted(postings_map.keys())[0]
    v2_brief, _ov, _audit, diff = apply_human_corrections_and_recompute(
        base_brief=approved_brief,
        postings=postings_map,
        duplicate_records=[],
        extractions=extractions_map,
        plan=SearchPlan.model_validate(r_par["plan"]),
        provider_contract=FIXTURE_CONTRACT,
        existing_overrides={},
        corrections=[
            CorrectionItem(
                posting_id=first_pid,
                override_inclusion="excluded",
                source_reference="P001",
                reason="Confirmed duplicate contractor posting during client call review.",
            )
        ],
        new_revision_number=2,
        analyst_note="Excluded confirmed staffing repost.",
    )
    assert v2_brief.metadata.revision_number == 2
    assert v2_brief.metadata.approval_status == "unapproved"  # prior approval invalidated!
    assert v2_brief.demand.relevant_count == approved_brief.demand.relevant_count - 1
    assert any("Relevant postings changed" in d for d in diff)

    # Compare incompatible currencies suppresses pay delta
    r_in = await graph.ainvoke(
        make_initial_state(run_id="in_1", profile_id="p1", request_text="Data Analyst, Bangalore"),
        config={"configurable": {"thread_id": "t_cmp_in", "deps": deps}},
    )
    b_in = MarketBrief.model_validate(r_in["brief"])
    cmp_res = compare_brief_revisions(b_in, b_par)
    pay_row = next(m for m in cmp_res.metrics if "median" in m.metric_name.lower())
    assert pay_row.comparable is False
    assert pay_row.delta_display is None


def test_security_and_sanitization_primitives() -> None:
    pw_hash = hash_password("StrongLocalPass!2026")
    assert pw_hash.startswith("$argon2id$")
    assert verify_password("StrongLocalPass!2026", pw_hash) is True
    assert verify_password("WrongPassword", pw_hash) is False

    cleaned_url = sanitize_url_for_logs(
        "https://api.adzuna.com/v1/api/jobs/us/search/1?app_id=myid123&app_key=mysecret456&what=swe"
    )
    assert "myid123" not in cleaned_url
    assert "mysecret456" not in cleaned_url
    assert "what=swe" in cleaned_url

    redacted = redact_secrets(
        "Failed calling sk-ant-api03-supersecretkey12345 with Bearer abcdef123456",
        extra_secrets=["my_private_seed_token"],
    )
    assert "supersecretkey" not in redacted
    assert "abcdef123456" not in redacted

    minimized = minimize_outbound_text("Contact hiring@acme.com or +1 (512) 555-0199 for role.")
    assert "hiring@acme.com" not in minimized
    assert "555-0199" not in minimized

    assert validate_external_link("https://www.adzuna.com/land/ad/123") is not None
    assert validate_external_link("javascript:alert(1)") is None
    assert "<script>" not in sanitize_untrusted_ad_text("<script>alert(1)</script><b>SQL</b>")


@pytest.mark.asyncio
async def test_outlook_discrimination_summary_dedup_and_skills_support_alignment() -> None:
    """Regression guard for outlook reasoning/discrimination, summary wording & skills support fields."""
    import re

    from langgraph.types import Command

    fixed_as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = GraphRuntimeDeps(
        provider=FixtureJobsProvider(),
        model=ScriptedScoutModel(),
        settings=Settings(),
    )

    # Clear sample: Data Analyst, Bangalore
    r_clear = await graph.ainvoke(
        make_initial_state(
            run_id="reg_clear",
            profile_id="p_reg",
            request_text="Data Analyst, Bangalore",
            as_of=fixed_as_of,
        ),
        config={"configurable": {"thread_id": "t_reg_clear", "deps": deps}},
    )
    b_clear = MarketBrief.model_validate(r_clear["brief"])

    # Ambiguous sample: Engineer, Texas -> Software engineering + Austin
    cfg_amb = {"configurable": {"thread_id": "t_reg_amb", "deps": deps}}
    paused = await graph.ainvoke(
        make_initial_state(
            run_id="reg_amb",
            profile_id="p_reg",
            request_text="Engineer, Texas",
            as_of=fixed_as_of,
        ),
        config=cfg_amb,
    )
    assert "__interrupt__" in paused
    r_amb = await graph.ainvoke(
        Command(
            resume={
                "answers": {
                    "role_discipline": "Software engineering",
                    "location_scope": "Austin",
                }
            }
        ),
        config=cfg_amb,
    )
    b_amb = MarketBrief.model_validate(r_amb["brief"])

    # 1. Both samples discriminate cleanly & Hard to fill argues sustained demand (not competition)
    assert b_clear.hiring_outlook.label == "Competitive"
    assert b_amb.hiring_outlook.label == "Hard to fill"
    assert "employer competition" not in b_amb.hiring_outlook.reason.lower()
    assert "sustained high hiring demand" in b_amb.hiring_outlook.reason.lower()

    # 2. Zero duplicated "observed ... observed" or consecutive duplicate words in summary / Markdown
    for brief in (b_clear, b_amb):
        md = render_brief_markdown(brief, audience="assessment_full")
        assert not re.search(r"\bobserved\s+\d+\s+observed\b", brief.summary, re.IGNORECASE)
        assert not re.search(r"\bobserved\s+\d+\s+observed\b", md, re.IGNORECASE)
        assert not re.search(r"\b([A-Za-z]+)\s+\1\b", brief.summary, re.IGNORECASE)

        # 3. Skills insight fields explicitly state top_skill_support_count & analyzed_with_text_count
        sk_ins = next(i for i in brief.insights if i.insight_id == "insight.skills")
        top_sk = brief.skills.ranked_skills[0]
        assert sk_ins.top_skill_support_count == top_sk.posting_count
        assert sk_ins.support_count == top_sk.posting_count
        assert sk_ins.analyzed_with_text_count == brief.skills.analyzed_with_text_count
        assert sk_ins.denominator == brief.skills.analyzed_with_text_count
        assert top_sk.canonical_skill in sk_ins.support_label
        assert f"{top_sk.posting_count}/{top_sk.eligible_denominator}" in sk_ins.finding
        assert (
            f"{brief.skills.analyzed_with_text_count}/{brief.demand.relevant_count}"
            in sk_ins.finding
        )
        assert f"({sk_ins.support_count}/{sk_ins.denominator} {sk_ins.support_label}" in md


@pytest.mark.asyncio
async def test_compare_trailing_30d_guardrail_for_sub_30d_windows() -> None:
    """UI-03: suppress trailing-30d delta when either search covers <30 days, label coverage."""
    from langgraph.types import Command

    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = GraphRuntimeDeps(
        provider=FixtureJobsProvider(),
        model=ScriptedScoutModel(),
        settings=Settings(),
    )

    # 30-day Bengaluru brief
    r_blr = await graph.ainvoke(
        make_initial_state(run_id="cmp_blr_30", profile_id="p_cmp", request_text="Data Analyst, Bangalore"),
        config={"configurable": {"thread_id": "t_cmp_blr_30", "deps": deps}},
    )
    b_blr_30 = MarketBrief.model_validate(r_blr["brief"])
    assert b_blr_30.scope.lookback_days_effective == 30

    # 14-day locked Austin brief via plan review
    cfg_aus14 = {"configurable": {"thread_id": "t_cmp_aus_14", "deps": deps}}
    paused_q = await graph.ainvoke(
        make_initial_state(
            run_id="cmp_aus_14",
            profile_id="p_cmp",
            request_text="Engineer, Texas",
            review_plan_before_search=True,
        ),
        config=cfg_aus14,
    )
    assert "__interrupt__" in paused_q
    paused_plan = await graph.ainvoke(
        Command(
            resume={
                "answers": {
                    "role_discipline": "Software engineering",
                    "location_scope": "Austin, Texas",
                }
            }
        ),
        config=cfg_aus14,
    )
    assert "__interrupt__" in paused_plan
    r_aus14 = await graph.ainvoke(
        Command(
            resume={
                "plan_edit": {
                    "action": "edit_and_approve",
                    "lookback_days": 14,
                    "lock_lookback": True,
                }
            }
        ),
        config=cfg_aus14,
    )
    b_aus_14 = MarketBrief.model_validate(r_aus14["brief"])
    assert b_aus_14.scope.lookback_days_effective == 14

    # 1. Locked 14d Austin vs 30d Bengaluru must suppress both volume and trailing-30d deltas
    cmp_14_30 = compare_brief_revisions(b_aus_14, b_blr_30)
    assert any("14d vs 30d" in w and "volume deltas suppressed" in w for w in cmp_14_30.compatibility_warnings)
    vol_row = next(m for m in cmp_14_30.metrics if m.metric_name == "Observed relevant postings")
    rec30_row = next(m for m in cmp_14_30.metrics if m.metric_name == "Trailing 30-day ads")
    assert vol_row.comparable is False
    assert vol_row.delta_display is None
    assert rec30_row.comparable is False
    assert rec30_row.delta_display is None
    assert "(14d window)" in rec30_row.left_display
    assert "window)" not in rec30_row.right_display
    assert rec30_row.suppression_reason and "fewer than 30 days" in rec30_row.suppression_reason

    # 2. Reversed 30d Bengaluru vs 14d Austin labels the right side's 14d coverage
    cmp_30_14 = compare_brief_revisions(b_blr_30, b_aus_14)
    rev_rec30 = next(m for m in cmp_30_14.metrics if m.metric_name == "Trailing 30-day ads")
    assert rev_rec30.comparable is False
    assert rev_rec30.delta_display is None
    assert "window)" not in rev_rec30.left_display
    assert "(14d window)" in rev_rec30.right_display

    # 3. 14d vs 14d permits total volume delta (same window) but still suppresses trailing-30d delta
    cmp_14_14 = compare_brief_revisions(b_aus_14, b_aus_14)
    vol_14_14 = next(m for m in cmp_14_14.metrics if m.metric_name == "Observed relevant postings")
    rec30_14_14 = next(m for m in cmp_14_14.metrics if m.metric_name == "Trailing 30-day ads")
    assert vol_14_14.comparable is True
    assert rec30_14_14.comparable is False
    assert rec30_14_14.delta_display is None
    assert "(14d window)" in rec30_14_14.left_display
    assert "(14d window)" in rec30_14_14.right_display

    # 4. Equivalent 30-day coverage still permits both deltas cleanly
    cfg_aus30 = {"configurable": {"thread_id": "t_cmp_aus_30", "deps": deps}}
    await graph.ainvoke(
        make_initial_state(run_id="cmp_aus_30", profile_id="p_cmp", request_text="Engineer, Texas"),
        config=cfg_aus30,
    )
    r_aus30 = await graph.ainvoke(
        Command(
            resume={
                "answers": {
                    "role_discipline": "Software engineering",
                    "location_scope": "Austin, Texas",
                }
            }
        ),
        config=cfg_aus30,
    )
    b_aus_30 = MarketBrief.model_validate(r_aus30["brief"])
    assert b_aus_30.scope.lookback_days_effective == 30

    cmp_30_30 = compare_brief_revisions(b_aus_30, b_blr_30)
    vol_30_30 = next(m for m in cmp_30_30.metrics if m.metric_name == "Observed relevant postings")
    rec30_30_30 = next(m for m in cmp_30_30.metrics if m.metric_name == "Trailing 30-day ads")
    assert vol_30_30.comparable is True
    assert vol_30_30.delta_display is not None
    assert rec30_30_30.comparable is True
    assert rec30_30_30.delta_display is not None
    assert "window)" not in rec30_30_30.left_display
    assert "window)" not in rec30_30_30.right_display


def test_compensation_regex_ignores_prose_substrings_and_parses_real_formats() -> None:
    """Prose like 'doctors, patients' ('rs, pa') or '5 credits' must never crash or match pay."""
    from scout.analysis.compensation import parse_pay_mention_from_text

    non_pay_texts = [
        "Labcorp is a global leader in laboratory services for doctors, patients and hospitals.",
        "Collaborate with partners, parents, and 5 critical engineering teams across 3 years.",
        "Earn 10 credits per semester while working with 2 cross-functional squads.",
        "Manage vendorrs, pm tools, and 4 years 5 months of experience in analytics.",
        "Requires 2-3 years of SQL and Python experience with stakeholders, partners.",
    ]
    for sample in non_pay_texts:
        assert parse_pay_mention_from_text(sample) is None, f"False pay match on: {sample!r}"

    # Verify legitimate INR & USD formats continue to parse accurately
    inr_ann = parse_pay_mention_from_text("Compensation: Rs. 12,00,000 - 18,00,000 p.a.")
    assert inr_ann is not None and inr_ann.currency == "INR" and inr_ann.period == "annual"
    assert inr_ann.amount_min == 1_200_000.0 and inr_ann.amount_max == 1_800_000.0

    inr_lpa = parse_pay_mention_from_text("Package: ₹10 to 14 LPA annual base")
    assert inr_lpa is not None and inr_lpa.amount_min == 1_000_000.0 and inr_lpa.amount_max == 1_400_000.0

    inr_mo = parse_pay_mention_from_text("Stipend Rs. 80,000 per month")
    assert inr_mo is not None and inr_mo.period == "monthly" and inr_mo.amount_min == 80_000.0

    usd_yr = parse_pay_mention_from_text("Base salary: $130k - $160k per year")
    assert usd_yr is not None and usd_yr.currency == "USD" and usd_yr.amount_min == 130_000.0 and usd_yr.amount_max == 160_000.0


def test_partial_confidence_cap_applies_to_all_findings_skills_and_outlook() -> None:
    """Bug 2: Partial briefs (unprocessed rows or failed pages) must never carry High tags."""
    as_of = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    plan = _make_plan("USD", "us")

    postings: dict[str, NormalizedPosting] = {}
    extractions: dict[str, ExtractionRow] = {}
    for i in range(42):
        pid = f"p_{i:02d}"
        postings[pid] = NormalizedPosting(
            posting_id=pid,
            provider="test",
            provider_id=pid,
            title_raw="Software Engineer",
            title_normalized="software engineer",
            employer_raw=f"Employer {i}",
            country_code="us",
            created_at_utc=as_of - timedelta(days=(i % 20) + 1),
            snippet_sanitized="Python and SQL. Salary $150,000 - $170,000 per year.",
            salary_min=150_000.0,
            salary_max=170_000.0,
            salary_is_predicted=False,
            currency="USD",
        )
        if i == 41:
            extractions[pid] = ExtractionRow(
                posting_id=pid,
                relevance="uncertain",
                relevance_reason="Could not be analyzed automatically after retry; excluded from metrics.",
                extraction_status="unprocessed",
            )
        else:
            extractions[pid] = ExtractionRow(
                posting_id=pid,
                relevance="relevant",
                relevance_reason="Matches Software Engineer.",
                skills=[
                    SkillSpan(
                        raw_mention="Python",
                        quoted_span="Python",
                        source_field="snippet",
                        canonical_skill="Python",
                        verified_in_source=True,
                    )
                ],
            )

    analysis = compute_market_analysis(
        postings=postings,
        duplicate_records=[],
        extractions=extractions,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=42,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        qa_history=[],
        expansions_performed=[],
        pages_fetched=1,
        failed_pages=0,
        truncated_retrieval=False,
        assumptions=[],
        warnings=[],
        method_version=METHOD_VERSION,
    )
    assert analysis.status == "partial"
    assert analysis.run_notes.unprocessed_count == 1
    assert analysis.hiring_outlook.confidence != "High"
    for ins in analysis.insights:
        assert ins.confidence != "High", f"{ins.insight_id} leaked High confidence on partial brief"
        assert ins.confidence_detail.level != "High"
    for sk in analysis.skills.ranked_skills:
        assert sk.confidence != "High"
    for rec_sk in analysis.recommendations.top_skills:
        assert rec_sk.confidence != "High"


def test_outlook_label_deterministic_and_stable_for_near_identical_inputs() -> None:
    """Bug 3: Near-identical weekly evidence (e.g. 41/37/14 vs 43/37/17) must keep one label."""
    from scout.analysis.metrics import classify_hiring_outlook, compute_demand_pressure_score

    # Reported real-world instability pair: same role, same source, same week
    case_a = classify_hiring_outlook(
        n_rel=41,
        n_30d=41,
        n_7d=14,
        emp_30d_count=37,
        employer_coverage=1.0,
        date_coverage=1.0,
        demand_coverage=1.0,
        failed_pages=0,
        unprocessed_count=0,
        truncated_retrieval=False,
    )
    case_b = classify_hiring_outlook(
        n_rel=43,
        n_30d=43,
        n_7d=17,
        emp_30d_count=37,
        employer_coverage=1.0,
        date_coverage=1.0,
        demand_coverage=1.0,
        failed_pages=0,
        unprocessed_count=0,
        truncated_retrieval=False,
    )
    assert case_a[0] == case_b[0] == "Hard to fill"
    # Repeatability / determinism check
    assert (
        classify_hiring_outlook(
            n_rel=41,
            n_30d=41,
            n_7d=14,
            emp_30d_count=37,
            employer_coverage=1.0,
            date_coverage=1.0,
            demand_coverage=1.0,
            failed_pages=0,
            unprocessed_count=0,
            truncated_retrieval=False,
        )
        == case_a
    )

    # Weekly +/-3 posting jitter around each established regime stays on the same label
    for n30, emp, n7 in [(39, 35, 12), (41, 37, 14), (43, 37, 17), (45, 39, 18)]:
        lbl, *_ = classify_hiring_outlook(
            n_rel=n30,
            n_30d=n30,
            n_7d=n7,
            emp_30d_count=emp,
            employer_coverage=1.0,
            date_coverage=1.0,
            demand_coverage=1.0,
            failed_pages=0,
            unprocessed_count=0,
            truncated_retrieval=False,
        )
        assert lbl == "Hard to fill"

    for n30, emp, n7 in [(24, 11, 5), (26, 12, 7), (28, 13, 8)]:
        lbl, *_ = classify_hiring_outlook(
            n_rel=n30,
            n_30d=n30,
            n_7d=n7,
            emp_30d_count=emp,
            employer_coverage=1.0,
            date_coverage=1.0,
            demand_coverage=1.0,
            failed_pages=0,
            unprocessed_count=0,
            truncated_retrieval=False,
        )
        assert lbl == "Competitive"

    for n30, emp, n7 in [(12, 3, 2), (14, 4, 3), (15, 4, 4)]:
        lbl, *_ = classify_hiring_outlook(
            n_rel=n30,
            n_30d=n30,
            n_7d=n7,
            emp_30d_count=emp,
            employer_coverage=1.0,
            date_coverage=1.0,
            demand_coverage=1.0,
            failed_pages=0,
            unprocessed_count=0,
            truncated_retrieval=False,
        )
        assert lbl == "Favourable"

    assert compute_demand_pressure_score(41, 37, 14) >= 75.0
    assert compute_demand_pressure_score(43, 37, 17) >= 75.0


def test_currency_half_up_rounding_and_strict_30d_window_consistency() -> None:
    """Bug 4 & 5: Half-dollar values round half-up, 30d window never splits counts, stiff prose blocked."""
    from scout.analysis.compensation import format_currency_amount, round_half_up
    from scout.analysis.composer import compose_market_brief
    from scout.analysis.normalize import normalize_and_deduplicate
    from scout.contracts.graph_io import BriefDraft
    from scout.contracts.provider import RawPosting
    from scout.providers.fixtures import FIXTURE_CONTRACT

    # Half-up matches JS Math.round: 202482.5 -> $202,483 (never $202,482)
    assert round_half_up(202482.5) == 202483
    assert format_currency_amount(202482.5, "USD") == "$202,483"
    assert format_currency_amount(1_475_000.0, "INR") == "₹14.8 LPA (₹1,475,000)"
    assert format_currency_amount(1_425_000.0, "INR") == "₹14.3 LPA (₹1,425,000)"

    # Posting 30.03 days old on a 30-day search is excluded up front as stale_date
    as_of = datetime(2026, 12, 13, 20, 0, 0, tzinfo=UTC)
    plan = _make_plan("USD", "us")
    raw_rows = [
        RawPosting(
            provider="headcount_labs",
            provider_id="fresh_1",
            title="Software Engineer",
            company_display_name="Acme Corp",
            location_display_name="Austin, TX",
            created_at=as_of - timedelta(days=5),
            description_snippet="Python and Go software engineering role.",
            salary_min=200_000.0,
            salary_max=204_965.0,  # midpoint 202,482.5
            currency="USD",
            pay_period="annual",
        ),
        RawPosting(
            provider="headcount_labs",
            provider_id="edge_stale_30d",
            title="Software Engineer",
            company_display_name="Sustainment",
            location_display_name="Austin, TX",
            created_at=as_of - timedelta(days=30, minutes=38),
            description_snippet="Python software engineering role.",
        ),
    ]
    merged, new_ids, _inv, _dup, dups = normalize_and_deduplicate(
        raw_postings=raw_rows,
        existing_postings={},
        plan=plan,
        as_of=as_of,
        effective_lookback_days=30,
        query_round=0,
    )
    assert merged["headcount_labs:edge_stale_30d"].hard_filter_status == "excluded"
    assert merged["headcount_labs:edge_stale_30d"].hard_filter_reason == "stale_date"
    assert new_ids == ["headcount_labs:fresh_1"]

    extractions = {
        "headcount_labs:fresh_1": ExtractionRow(
            posting_id="headcount_labs:fresh_1",
            relevance="relevant",
            relevance_reason="Matches Software Engineer.",
        )
    }
    analysis = compute_market_analysis(
        postings=merged,
        duplicate_records=dups,
        extractions=extractions,
        plan=plan,
        as_of=as_of,
        raw_rows_fetched=2,
        invalid_rows_dropped=0,
        duplicate_rows_collapsed=0,
        qa_history=[],
        expansions_performed=[],
        pages_fetched=1,
        failed_pages=0,
        truncated_retrieval=False,
        assumptions=[],
        warnings=[],
        method_version=METHOD_VERSION,
    )
    assert analysis.demand.relevant_count == analysis.demand.posted_last_30_days == 1
    assert analysis.demand.distinct_known_employers == 1
    assert "$202,483" in analysis.evidence.facts["compensation.median_and_band"].value_display

    # Bug 5: Stiff academic phrasing in LLM draft is rejected in favor of direct server summary
    stiff_draft = BriefDraft(
        summary_sentences=[
            "The Software Engineer market recorded {demand.relevant_volume}.",
            "However, observe that pay disclosure stands at {compensation.disclosure_rate}.",
        ],
        referenced_fact_ids=["demand.relevant_volume", "compensation.disclosure_rate"],
        outlook_reason="Active competition.",
    )
    brief = compose_market_brief(
        analysis=analysis,
        plan=plan,
        original_request="Software Engineer, Austin",
        requested_role="Software Engineer",
        requested_location="Austin",
        currency_source="market_default",
        run_id="prose_test",
        revision_number=1,
        parent_revision_number=None,
        mode="live_research",
        model_id="test-model",
        provider_contract=FIXTURE_CONTRACT,
        as_of=as_of,
        lookback_days_requested=30,
        lookback_days_effective=30,
        posting_hashes=[p.content_hash for p in merged.values()],
        draft=stiff_draft,
    )
    assert "however, observe that" not in brief.summary.lower()
    assert "$202,483" in brief.summary



