"""Deterministic Markdown renderer consuming one validated MarketBrief (zero LLM calls)."""

from __future__ import annotations

from typing import Literal

from scout.analysis.compensation import format_currency_amount, format_pct_half_up
from scout.analysis.integrity import verify_brief_integrity
from scout.briefs.projections import project_brief_for_audience
from scout.contracts.brief import MarketBrief


def render_brief_markdown(
    brief: MarketBrief,
    audience: Literal["assessment_full", "client_handoff"] = "assessment_full",
) -> str:
    """Render readable Markdown with compact reference keys, caveats and sources."""
    integrity = verify_brief_integrity(brief)
    b = project_brief_for_audience(brief, audience)
    mode_label = (
        "Offline Demo (Synthetic Fixtures)"
        if b.metadata.mode == "offline_demo"
        else "Live Research"
    )
    audience_label = "Client Handoff" if audience == "client_handoff" else "Full Assessment Brief"

    lines: list[str] = [
        f"# Talent Market Brief: {b.scope.effective_role} — {b.scope.normalized_location}",
        "",
        f"> **{mode_label}** · **{audience_label}** · Revision `v{b.metadata.revision_number}` · "
        f"Approval: `{b.metadata.approval_status}` · Collected: `{b.scope.collected_at_utc.strftime('%Y-%m-%d %H:%M UTC')}`",
        "",
        f"- **Source:** {b.scope.source_name}",
        f"- **Original request:** {b.scope.original_request}",
        f"- **Location resolved:** {b.scope.requested_location} → **{b.scope.normalized_location}**",
        f"- **Effective window:** Last {b.scope.lookback_days_effective} days "
        f"(requested {b.scope.lookback_days_requested} days) · Currency: `{b.scope.currency}` ({b.scope.currency_source})",
        f"- **Constraints:** Seniority `{b.scope.seniority}` · Work mode `{b.scope.work_mode}`",
        "",
        "## Executive Summary",
        "",
        b.summary,
        "",
    ]

    # Hiring Outlook
    if not (audience == "client_handoff" and b.hiring_outlook.suppressed_in_client_view):
        lines.extend(
            [
                "## Hiring Outlook",
                "",
                f"**{b.hiring_outlook.label}** · Confidence: **{b.hiring_outlook.confidence}**"
                + (" *(Planning default)*" if b.hiring_outlook.is_planning_default else ""),
                "",
                b.hiring_outlook.reason,
                "",
            ]
        )

    # Recommendations
    lines.extend(["## Recommendations", ""])
    if b.recommendations.recommended_title:
        lines.append(
            f"- **Recommended Job Title:** `{b.recommendations.recommended_title}` — "
            f"{b.recommendations.title_rationale} (`{b.recommendations.title_evidence_key}`)"
        )
    else:
        lines.append(
            f"- **Recommended Job Title:** Unavailable — {b.recommendations.title_rationale}"
        )

    sal = b.recommendations.salary_band
    if sal.available:
        band_str = (
            f"{format_currency_amount(sal.p25, sal.currency)} – "
            f"{format_currency_amount(sal.p75, sal.currency)}/year "
            f"(median {format_currency_amount(sal.median, sal.currency)})"
        )
        lines.append(
            f"- **Suggested Salary Band ({sal.currency}, annual):** **{band_str}** "
            f"{'(directional only) ' if sal.directional_only else ''}— {sal.explanation} (`{sal.evidence_key}`)"
        )
    else:
        lines.append(
            f"- **Suggested Salary Band ({sal.currency}, annual):** No comparable pay band recommended — "
            f"{sal.explanation} (`{sal.evidence_key}`)"
        )

    if b.recommendations.top_skills:
        skill_list = ", ".join(
            f"**{s.canonical_skill}** ({s.posting_count}/{s.eligible_denominator}, {s.share:.0%}, {s.confidence})"
            for s in b.recommendations.top_skills
        )
        lines.append(f"- **Skills to Lead With:** {skill_list}")
    else:
        lines.append(
            f"- **Skills to Lead With:** Unavailable — {b.recommendations.skills_gap_explanation or 'No verified skills.'}"
        )

    if b.recommendations.next_steps:
        lines.extend(["", "**Recommended Next Steps:**"])
        for step in b.recommendations.next_steps:
            lines.append(f"- {step}")
    lines.append("")

    # Key Insights
    lines.extend(["## Evidence-Backed Insights", ""])
    for ins in b.insights:
        lines.append(
            f"### {ins.title} — **{ins.confidence} confidence** "
            f"({ins.support_count}/{ins.denominator} {ins.support_label} · `{ins.evidence_key}`)"
        )
        lines.append("")
        lines.append(ins.finding)
        if ins.caveat:
            lines.append("")
            lines.append(f"*Caveat:* {ins.caveat}")
        lines.append("")

    # Demand & Employers
    lines.extend(
        [
            "## Demand & Active Employers",
            "",
            f"- **Observed relevant ads:** {b.demand.relevant_count} "
            f"(initial scope: {b.demand.original_scope_relevant_count}, "
            f"expanded scope: {b.demand.expanded_scope_relevant_count})",
            f"- **Recency:** {b.demand.posted_last_7_days} in last 7 days · "
            f"{b.demand.posted_last_30_days} in last 30 days "
            f"(valid dates: {b.demand.valid_date_denominator}/{b.demand.relevant_count})",
            f"- **Employer coverage:** {b.demand.distinct_known_employers} known employers "
            f"({b.demand.missing_employer_count} postings without employer name)",
            "",
        ]
    )
    if b.demand.top_employers:
        lines.extend(
            ["| Employer | Observed Relevant Ads | Share | Fact Ref |", "|---|---:|---:|---|"]
        )
        for emp in b.demand.top_employers:
            lines.append(
                f"| {emp.employer_name} | {emp.posting_count} | {format_pct_half_up(emp.share_of_relevant)} | `{emp.evidence_key}` |"
            )
        lines.append("")

    # Compensation
    c = b.compensation
    lines.extend(["## Compensation Evidence", ""])
    if c.comparable_count > 0:
        lines.extend(
            [
                f"- **Explicit Pay Disclosure:** {c.disclosed_count}/{c.relevant_count} ({format_pct_half_up(c.disclosure_rate)})",
                f"- **Comparable Annual Pay Sample (`{c.currency}`):** {c.comparable_count}/{c.relevant_count} ({format_pct_half_up(c.comparable_coverage)})"
                + (
                    " *(Descriptive only — fewer than 5 observations)*"
                    if c.descriptive_only
                    else ""
                ),
                f"- **Distribution (annual):** Min {format_currency_amount(c.min_value, c.currency)} · "
                f"P25 {format_currency_amount(c.p25, c.currency)} · "
                f"**Median {format_currency_amount(c.median, c.currency)}** · "
                f"P75 {format_currency_amount(c.p75, c.currency)} · "
                f"Max {format_currency_amount(c.max_value, c.currency)}",
                f"- **Excluded from comparable pay:** {c.predicted_excluded_count} provider-predicted, "
                f"{c.other_excluded_count} missing or non-comparable",
            ]
        )
    else:
        lines.append(
            f"- **Comparable Pay:** {c.unavailable_reason or 'No comparable pay disclosed.'} "
            f"({c.predicted_excluded_count} provider-predicted salaries excluded)."
        )
    for note in c.annualization_notes:
        lines.append(f"- *Normalization assumption:* {note}")
    lines.append("")

    # Skills Table
    lines.extend(
        [
            "## Skills Evidence",
            "",
            f"*Analyzed {b.skills.analyzed_with_text_count}/{b.skills.relevant_count} relevant postings "
            f"with usable text ({b.skills.text_coverage:.0%} coverage). {b.skills.snippet_lower_bound_note}*",
            "",
        ]
    )
    if b.skills.ranked_skills:
        lines.extend(
            ["| Skill | Postings | Share | Confidence | Fact Ref |", "|---|---:|---:|---|---|"]
        )
        for sk in b.skills.ranked_skills:
            lines.append(
                f"| {sk.canonical_skill} | {sk.posting_count}/{sk.eligible_denominator} | "
                f"{format_pct_half_up(sk.share)} | {sk.confidence} | `{sk.evidence_key}` |"
            )
        lines.append("")

    # Run Notes, Assumptions & Q&A
    rn = b.run_notes
    lines.extend(["## Run Notes, Assumptions & Methodology", ""])
    lines.extend(
        [
            f"- **Sample reconciliation:** {rn.raw_rows_fetched} raw rows → "
            f"{rn.invalid_rows_dropped} invalid + {rn.duplicate_rows_collapsed} duplicates + "
            f"{rn.unique_candidates} unique candidates "
            f"({rn.relevant_count} relevant, {rn.excluded_count} excluded, "
            f"{rn.uncertain_count} uncertain, {rn.unprocessed_count} unprocessed)",
            f"- **Search execution:** {rn.pages_fetched} pages fetched ({rn.failed_pages} failed) · "
            f"{rn.expansion_count} expansion(s)",
            f"- **Method & provenance:** Method `{b.metadata.method_version}` · Schema `{b.metadata.schema_version}` · "
            f"Model `{b.metadata.model_id}` · Fingerprint `{b.metadata.provenance_fingerprint}` · "
            f"Integrity: `{'verified' if integrity.passed else 'discrepancy'}` ({len(integrity.checks_run)} checks)",
        ]
    )
    if rn.expansions_performed:
        lines.append(f"- **Search changes:** {'; '.join(rn.expansions_performed)}")
    if rn.approved_plan_edits:
        lines.append(f"- **Approved plan edits:** {'; '.join(rn.approved_plan_edits)}")
    if rn.assumptions:
        lines.append("- **Assumptions:**")
        for item in rn.assumptions:
            lines.append(f"  - {item}")
    if rn.warnings:
        lines.append("- **Caveats & warnings:**")
        for item in rn.warnings:
            lines.append(f"  - {item}")
    if rn.analyst_notes:
        lines.append("- **Analyst review notes:**")
        for item in rn.analyst_notes:
            lines.append(f"  - {item}")
    if audience == "assessment_full" and rn.qa_history:
        lines.extend(["", "### Clarification Q&A", ""])
        for qa in rn.qa_history:
            lines.append(f"- **Q:** {qa.get('prompt', '')}  \n  **A:** {qa.get('answer', '')}")
    elif audience == "client_handoff":
        lines.append("- *Client handoff redaction applied: internal Q&A and raw snippets omitted.*")

    # Compact Sources & Citations
    included_sources = [p for p in b.evidence.postings.values() if p.inclusion_status == "included"]
    lines.extend(["", "## Sources & Attribution", ""])
    lines.append(f"- {b.metadata.provider_attribution} ({b.metadata.provider_attribution_url})")
    extra_attributions: list[str] = []
    seen_attr: set[str] = set()
    for src in included_sources:
        if src.source_attribution_text:
            attr_line = (
                f"{src.source_attribution_text} ({src.source_attribution_url})"
                if src.source_attribution_url
                else src.source_attribution_text
            )
            if attr_line not in seen_attr:
                seen_attr.add(attr_line)
                extra_attributions.append(attr_line)
    for attr_line in extra_attributions:
        lines.append(f"- Source attribution: {attr_line}")
    lines.append(
        f"- Sampled postings ({len(included_sources)} relevant; showing up to 15 compact citations):"
    )
    for src in included_sources[:15]:
        emp_lbl = src.employer or "Employer not disclosed"
        pay_lbl = f" · {src.original_pay_display}" if src.original_pay_display else ""
        vendor_lbl = f" · via {src.source_vendor}" if src.source_vendor else ""
        link_lbl = f" — [Listing]({src.redirect_url})" if src.redirect_url else ""
        lines.append(
            f"  - `{src.ref_code}` **{src.title}** ({emp_lbl}, {src.location or b.scope.normalized_location}{pay_lbl}{vendor_lbl}){link_lbl}"
        )
    lines.append("")

    return "\n".join(lines)
