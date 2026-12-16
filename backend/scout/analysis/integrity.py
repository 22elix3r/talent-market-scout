"""Independent pre-export evidence integrity verifier for MarketBrief payloads."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from scout.analysis.compensation import linear_percentile
from scout.contracts.api import IntegrityCheckResult
from scout.contracts.brief import MarketBrief


def verify_brief_integrity(brief: MarketBrief) -> IntegrityCheckResult:
    """Re-derive headline counts, pay quartiles, skill counts & fact links from stored evidence.

    Acts as an independent server-side verification gate before any export is produced:
    if any summary statistic diverges from `brief.evidence.postings`, export is blocked.
    """
    checks_run: list[str] = []
    discrepancies: list[str] = []

    rn = brief.run_notes
    postings = brief.evidence.postings
    facts = brief.evidence.facts

    # 1. Sample reconciliation ledger
    checks_run.append("reconciliation_ledger")
    expected_raw = rn.invalid_rows_dropped + rn.duplicate_rows_collapsed + rn.unique_candidates
    if rn.raw_rows_fetched != expected_raw:
        discrepancies.append(
            f"Raw rows reconciliation mismatch: raw_rows_fetched={rn.raw_rows_fetched} != "
            f"invalid({rn.invalid_rows_dropped}) + dup({rn.duplicate_rows_collapsed}) + "
            f"unique({rn.unique_candidates}) = {expected_raw}."
        )
    expected_unique = (
        rn.relevant_count + rn.excluded_count + rn.uncertain_count + rn.unprocessed_count
    )
    if rn.unique_candidates != expected_unique:
        discrepancies.append(
            f"Unique candidate partition mismatch: unique_candidates={rn.unique_candidates} != "
            f"relevant+excluded+uncertain+unprocessed ({expected_unique})."
        )
    if not (
        brief.demand.relevant_count
        == rn.relevant_count
        == brief.compensation.relevant_count
        == brief.skills.relevant_count
    ):
        discrepancies.append(
            "Cross-section relevant_count mismatch across demand, compensation, skills, and run_notes."
        )

    # 2. Included postings count against EvidenceStore
    checks_run.append("included_postings_count")
    included_postings = [p for p in postings.values() if p.inclusion_status == "included"]
    if len(included_postings) != brief.demand.relevant_count:
        discrepancies.append(
            f"Included evidence postings ({len(included_postings)}) != "
            f"demand.relevant_count ({brief.demand.relevant_count})."
        )

    # 3. Compensation counts, quartiles & <5 recommendation guardrail
    checks_run.append("compensation_quartiles_and_counts")
    recomputed_disclosed = [
        p for p in included_postings if p.pay_status in {"comparable", "disclosed_non_comparable"}
    ]
    recomputed_comparable = [
        p
        for p in included_postings
        if p.pay_status == "comparable" and p.normalized_annual_pay is not None
    ]
    recomputed_predicted = [p for p in included_postings if p.pay_status == "predicted_excluded"]

    if len(recomputed_disclosed) != brief.compensation.disclosed_count:
        discrepancies.append(
            f"Disclosed pay count mismatch: evidence={len(recomputed_disclosed)} != "
            f"compensation.disclosed_count={brief.compensation.disclosed_count}."
        )
    if len(recomputed_comparable) != brief.compensation.comparable_count:
        discrepancies.append(
            f"Comparable pay count mismatch: evidence={len(recomputed_comparable)} != "
            f"compensation.comparable_count={brief.compensation.comparable_count}."
        )
    if len(recomputed_predicted) != brief.compensation.predicted_excluded_count:
        discrepancies.append(
            f"Predicted-excluded count mismatch: evidence={len(recomputed_predicted)} != "
            f"compensation.predicted_excluded_count={brief.compensation.predicted_excluded_count}."
        )

    comp_vals = sorted(
        float(p.normalized_annual_pay)
        for p in recomputed_comparable
        if p.normalized_annual_pay is not None
    )
    if comp_vals:
        expected_stats = {
            "min_value": comp_vals[0],
            "p25": linear_percentile(comp_vals, 0.25),
            "median": linear_percentile(comp_vals, 0.50),
            "p75": linear_percentile(comp_vals, 0.75),
            "max_value": comp_vals[-1],
        }
        for field_name, exp_val in expected_stats.items():
            actual_val = getattr(brief.compensation, field_name)
            if actual_val is None or abs(float(actual_val) - exp_val) > 1e-3:
                discrepancies.append(
                    f"Compensation {field_name} mismatch: brief={actual_val} vs recomputed={exp_val:.4f}."
                )
    else:
        if brief.compensation.median is not None:
            discrepancies.append(
                f"Compensation median is {brief.compensation.median} despite 0 comparable postings."
            )

    if len(comp_vals) < 5 and brief.recommendations.salary_band.available:
        discrepancies.append(
            f"Salary band recommendation marked available with only {len(comp_vals)} comparable postings (<5)."
        )

    # 4. Canonical skill counts against included evidence postings
    checks_run.append("skills_counts")
    recomputed_skill_counts: Counter[str] = Counter()
    for p in included_postings:
        for skill in set(p.extracted_skills):
            recomputed_skill_counts[skill] += 1

    for row in brief.skills.ranked_skills:
        actual_skill_cnt = recomputed_skill_counts.get(row.canonical_skill, 0)
        if row.posting_count != actual_skill_cnt:
            discrepancies.append(
                f"Skill '{row.canonical_skill}' count mismatch: brief={row.posting_count} "
                f"vs evidence={actual_skill_cnt}."
            )
        if row.posting_count > row.eligible_denominator:
            discrepancies.append(
                f"Skill '{row.canonical_skill}' count ({row.posting_count}) exceeds "
                f"eligible_denominator ({row.eligible_denominator})."
            )

    for ins in brief.insights:
        if ins.insight_id == "insight.skills":
            expected_top = (
                brief.skills.ranked_skills[0].posting_count if brief.skills.ranked_skills else 0
            )
            if (
                ins.top_skill_support_count is not None
                and ins.top_skill_support_count != expected_top
            ):
                discrepancies.append(
                    f"Skills insight top_skill_support_count ({ins.top_skill_support_count}) != "
                    f"top ranked skill count ({expected_top})."
                )
            if (
                ins.analyzed_with_text_count is not None
                and ins.analyzed_with_text_count != brief.skills.analyzed_with_text_count
            ):
                discrepancies.append(
                    f"Skills insight analyzed_with_text_count ({ins.analyzed_with_text_count}) != "
                    f"skills.analyzed_with_text_count ({brief.skills.analyzed_with_text_count})."
                )

    # 5. Fact-ID & supporting posting traceability
    checks_run.append("fact_traceability")
    required_fact_keys: list[str] = [ins.evidence_key for ins in brief.insights]
    required_fact_keys.extend(emp.evidence_key for emp in brief.demand.top_employers)
    required_fact_keys.extend(sk.evidence_key for sk in brief.skills.ranked_skills)
    required_fact_keys.append(brief.recommendations.salary_band.evidence_key)
    if brief.recommendations.title_evidence_key:
        required_fact_keys.append(brief.recommendations.title_evidence_key)

    for fk in required_fact_keys:
        if fk not in facts:
            discrepancies.append(f"Missing referenced EvidenceFact '{fk}'.")

    for fid, fact in facts.items():
        missing_pids = [pid for pid in fact.supporting_posting_ids if pid not in postings]
        if missing_pids:
            discrepancies.append(
                f"Fact '{fid}' references {len(missing_pids)} unknown posting_id(s)."
            )

    # 6. Partial-data confidence cap (no High tags on partial briefs)
    checks_run.append("partial_confidence_cap")
    if brief.status == "partial":
        if brief.hiring_outlook.confidence == "High":
            discrepancies.append(
                "Partial brief carries High confidence on hiring_outlook (must be capped at Medium)."
            )
        for ins in brief.insights:
            if ins.confidence == "High" or ins.confidence_detail.level == "High":
                discrepancies.append(
                    f"Partial brief carries High confidence on insight '{ins.insight_id}' "
                    "(must be capped at Medium)."
                )
        for row in brief.skills.ranked_skills:
            if row.confidence == "High":
                discrepancies.append(
                    f"Partial brief carries High confidence on skill '{row.canonical_skill}' "
                    "(must be capped at Medium)."
                )
        for rec_sk in brief.recommendations.top_skills:
            if rec_sk.confidence == "High":
                discrepancies.append(
                    f"Partial brief carries High confidence on recommended skill "
                    f"'{rec_sk.canonical_skill}' (must be capped at Medium)."
                )

    # 7. Lookback window consistency (no split 30d counts on a <=30d search window)
    checks_run.append("lookback_window_consistency")
    if (
        brief.scope.lookback_days_effective <= 30
        and brief.demand.posted_last_30_days != brief.demand.valid_date_denominator
    ):
        discrepancies.append(
            f"Effective {brief.scope.lookback_days_effective}d window has "
            f"posted_last_30_days={brief.demand.posted_last_30_days} != "
            f"valid_date_denominator={brief.demand.valid_date_denominator}."
        )

    return IntegrityCheckResult(
        passed=len(discrepancies) == 0,
        checked_at_utc=datetime.now(UTC),
        checks_run=checks_run,
        discrepancies=discrepancies,
        verified_counts={
            "relevant_postings": len(included_postings),
            "disclosed_pay_postings": len(recomputed_disclosed),
            "comparable_pay_postings": len(recomputed_comparable),
            "verified_facts": len(facts),
            "ranked_skills_checked": len(brief.skills.ranked_skills),
        },
    )
