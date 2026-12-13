"""Unit tests for Pre-Export Evidence Integrity Verifier and Client Draft JD Comparator."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import MemorySaver

from scout.analysis.integrity import verify_brief_integrity
from scout.analysis.jd_compare import compare_draft_jd_to_brief
from scout.contracts.api import DraftJDCompareRequest
from scout.contracts.brief import MarketBrief
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.state import GraphRuntimeDeps
from scout.providers.fixtures import FixtureJobsProvider
from scout.providers.llm import ScriptedScoutModel
from scout.settings import Settings


async def _run_brief(prompt: str, run_id: str) -> MarketBrief:
    graph = build_scout_graph(checkpointer=MemorySaver())
    deps = GraphRuntimeDeps(
        provider=FixtureJobsProvider(),
        model=ScriptedScoutModel(),
        settings=Settings(),
    )
    res = await graph.ainvoke(
        make_initial_state(run_id=run_id, profile_id="p_int", request_text=prompt),
        config={"configurable": {"thread_id": f"thr_{run_id}", "deps": deps}},
    )
    return MarketBrief.model_validate(res["brief"])


@pytest.mark.asyncio
async def test_integrity_verifier_passes_valid_briefs_and_catches_tampering() -> None:
    brief = await _run_brief("Data Analyst, Bangalore", "int_ok_1")
    check = verify_brief_integrity(brief)
    assert check.passed is True
    assert check.discrepancies == []
    assert check.verified_counts["relevant_postings"] == brief.demand.relevant_count
    assert check.verified_counts["comparable_pay_postings"] == brief.compensation.comparable_count

    # 1. Tampered compensation median must fail integrity gate
    tampered_median = brief.model_copy(
        update={
            "compensation": brief.compensation.model_copy(
                update={"median": (brief.compensation.median or 0.0) + 500_000.0}
            )
        }
    )
    bad_med = verify_brief_integrity(tampered_median)
    assert bad_med.passed is False
    assert any("median mismatch" in d.lower() for d in bad_med.discrepancies)

    # 2. Tampered skill posting_count must fail integrity gate
    assert brief.skills.ranked_skills
    first_sk = brief.skills.ranked_skills[0]
    tampered_skills = brief.model_copy(
        update={
            "skills": brief.skills.model_copy(
                update={
                    "ranked_skills": [
                        first_sk.model_copy(update={"posting_count": first_sk.posting_count + 3}),
                        *brief.skills.ranked_skills[1:],
                    ]
                }
            )
        }
    )
    bad_sk = verify_brief_integrity(tampered_skills)
    assert bad_sk.passed is False
    assert any("count mismatch" in d.lower() for d in bad_sk.discrepancies)

    # 3. Sparse (<5 comparable) brief passes cleanly and blocks tampered salary_band.available=True
    sparse = await _run_brief("Zero Results Underwater Basket Engineer, Austin", "int_sparse_1")
    assert verify_brief_integrity(sparse).passed is True
    tampered_sparse = sparse.model_copy(
        update={
            "recommendations": sparse.recommendations.model_copy(
                update={
                    "salary_band": sparse.recommendations.salary_band.model_copy(
                        update={"available": True}
                    )
                }
            )
        }
    )
    bad_sparse = verify_brief_integrity(tampered_sparse)
    assert bad_sparse.passed is False
    assert any("<5" in d for d in bad_sparse.discrepancies)


@pytest.mark.asyncio
async def test_draft_jd_comparator_title_pay_skills_and_guardrails() -> None:
    brief = await _run_brief("Data Analyst, Bangalore", "jd_blr_1")

    # 1. Below-P25 pay + jargon title + missing key market skills
    res_gap = compare_draft_jd_to_brief(
        brief,
        DraftJDCompareRequest(
            draft_title="Analytics Ninja Level IV",
            draft_text="Build spreadsheet reports in Excel and coordinate weekly business meetings.",
            offered_pay_min=400_000,
            offered_pay_max=600_000,
            offered_currency="INR",
            offered_period="annual",
        ),
    )
    assert res_gap.title_assessment["alignment"] in {"partial_match", "mismatch"}
    assert res_gap.title_assessment["jargon_detected"]
    assert res_gap.pay_assessment["position"] == "below_p25"
    assert len(res_gap.skills_assessment["missing_skills"]) >= 2  # type: ignore[arg-type]
    assert any("compensation gap" in item.lower() for item in res_gap.rewrite_checklist)

    # 2. Competitive pay auto-parsed from draft text (no explicit numeric fields needed!)
    res_parsed = compare_draft_jd_to_brief(
        brief,
        DraftJDCompareRequest(
            draft_title=brief.recommendations.recommended_title or "Data Analyst",
            draft_text=(
                "We are hiring a Data Analyst skilled in SQL, Python, Power BI, Tableau, and Excel. "
                "Compensation: ₹12-16 LPA annual base."
            ),
        ),
    )
    assert res_parsed.title_assessment["alignment"] == "exact_match"
    assert res_parsed.pay_assessment["position"] in {"competitive_band", "above_p75"}
    assert res_parsed.pay_assessment["client_annual_midpoint"] == 1_400_000.0
    assert float(res_parsed.skills_assessment["top5_coverage_ratio"]) >= 0.6  # type: ignore[arg-type]

    # 3. Currency mismatch suppressed cleanly
    res_curr = compare_draft_jd_to_brief(
        brief,
        DraftJDCompareRequest(
            draft_title="Data Analyst",
            draft_text="Own SQL dashboards and Python analytics pipelines.",
            offered_pay_min=90_000,
            offered_pay_max=110_000,
            offered_currency="USD",
            offered_period="annual",
        ),
    )
    assert res_curr.pay_assessment["position"] == "currency_mismatch"

    # 4. Sparse brief (<5 comparable pay) respects no_market_benchmark guardrail
    sparse = await _run_brief("Zero Results Underwater Basket Engineer, Austin", "jd_sparse_1")
    res_sparse = compare_draft_jd_to_brief(
        sparse,
        DraftJDCompareRequest(
            draft_title="Underwater Basket Engineer",
            draft_text="Design custom woven underwater structures with CAD.",
            offered_pay_min=100_000,
            offered_pay_max=120_000,
            offered_currency="USD",
            offered_period="annual",
        ),
    )
    assert res_sparse.pay_assessment["position"] == "no_market_benchmark"
