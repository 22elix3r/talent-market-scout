"""Print-ready local PDF renderer powered by ReportLab consuming one validated MarketBrief."""

from __future__ import annotations

import io
from typing import Literal
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from scout.analysis.compensation import format_currency_amount, format_pct_half_up
from scout.analysis.integrity import verify_brief_integrity
from scout.briefs.projections import project_brief_for_audience
from scout.contracts.brief import MarketBrief

NAVY = colors.HexColor("#0F1D3A")
INDIGO = colors.HexColor("#3730A3")
SLATE = colors.HexColor("#475569")
LIGHT_BG = colors.HexColor("#F8FAFC")
BORDER = colors.HexColor("#CBD5E1")
ACCENT_BG = colors.HexColor("#EEF2FF")


def _build_pay_band_drawing(brief: MarketBrief) -> Drawing | None:
    """Create a crisp vector horizontal pay range chart with median tick."""
    c = brief.compensation
    if (
        c.comparable_count == 0
        or c.min_value is None
        or c.max_value is None
        or c.p25 is None
        or c.median is None
        or c.p75 is None
    ):
        return None

    width = 460
    height = 58
    d = Drawing(width, height)
    pad_l = 12
    pad_r = 12
    track_w = width - pad_l - pad_r
    y_track = 28

    span = max(c.max_value - c.min_value, 1.0)

    def x_pos(val: float) -> float:
        return pad_l + ((val - c.min_value) / span) * track_w  # type: ignore[operator]

    # Min-to-Max baseline
    d.add(Line(pad_l, y_track, pad_l + track_w, y_track, strokeColor=BORDER, strokeWidth=2))
    # P25-to-P75 box
    x25 = x_pos(c.p25)
    x75 = x_pos(c.p75)
    d.add(
        Rect(
            x25,
            y_track - 7,
            max(x75 - x25, 4),
            14,
            fillColor=INDIGO,
            strokeColor=INDIGO,
            rx=3,
            ry=3,
        )
    )
    # Median tick
    xm = x_pos(c.median)
    d.add(Line(xm, y_track - 11, xm, y_track + 11, strokeColor=NAVY, strokeWidth=2.5))

    # Labels
    d.add(
        String(
            pad_l,
            6,
            f"Min {format_currency_amount(c.min_value, c.currency)}",
            fontSize=7.5,
            fillColor=SLATE,
        )
    )
    d.add(
        String(
            max(min(xm - 36, width - 110), pad_l + 60),
            44,
            f"Median {format_currency_amount(c.median, c.currency)}",
            fontSize=8.5,
            fillColor=NAVY,
        )
    )
    d.add(
        String(
            width - 115,
            6,
            f"Max {format_currency_amount(c.max_value, c.currency)}",
            fontSize=7.5,
            fillColor=SLATE,
        )
    )
    return d


def render_brief_pdf(
    brief: MarketBrief,
    audience: Literal["assessment_full", "client_handoff"] = "assessment_full",
) -> bytes:
    """Render a clean, print-ready executive PDF report locally from a validated MarketBrief."""
    integrity = verify_brief_integrity(brief)
    b = project_brief_for_audience(brief, audience)
    buf = io.BytesIO()

    mode_tag = "OFFLINE DEMO" if b.metadata.mode == "offline_demo" else "LIVE RESEARCH"
    aud_tag = "CLIENT HANDOFF" if audience == "client_handoff" else "FULL ASSESSMENT"

    def _draw_footer(canvas: object, doc: object) -> None:
        c = canvas
        c.saveState()  # type: ignore[attr-defined]
        c.setFont("Helvetica", 7.5)  # type: ignore[attr-defined]
        c.setFillColor(SLATE)  # type: ignore[attr-defined]
        footer_text = (
            f"Talent Market Scout · {mode_tag} · {aud_tag} · Rev v{b.metadata.revision_number} "
            f"({b.metadata.approval_status}) · {b.metadata.provider_attribution} · Page {doc.page}"  # type: ignore[attr-defined]
        )
        c.drawString(0.65 * inch, 0.45 * inch, footer_text[:125])  # type: ignore[attr-defined]
        c.restoreState()  # type: ignore[attr-defined]

    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.75 * inch,
        title=f"Talent Market Brief - {b.scope.effective_role} ({b.scope.normalized_location})",
        author="Talent Market Scout",
    )

    styles = getSampleStyleSheet()
    h1 = ParagraphStyle(
        "ScoutH1",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=17,
        textColor=NAVY,
        spaceAfter=4,
    )
    h2 = ParagraphStyle(
        "ScoutH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        textColor=INDIGO,
        spaceBefore=12,
        spaceAfter=4,
    )
    body = ParagraphStyle(
        "ScoutBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.2,
        leading=13.2,
        textColor=NAVY,
        spaceAfter=5,
    )
    meta_style = ParagraphStyle(
        "ScoutMeta",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8.2,
        leading=11.5,
        textColor=SLATE,
        spaceAfter=8,
    )

    story: list[object] = []

    # Header
    story.append(
        Paragraph(f"{escape(b.scope.effective_role)} — {escape(b.scope.normalized_location)}", h1)
    )
    story.append(
        Paragraph(
            f"<b>{mode_tag}</b> · {aud_tag} · Rev v{b.metadata.revision_number} "
            f"({escape(b.metadata.approval_status)}) · Source: {escape(b.scope.source_name)} · "
            f"Window: {b.scope.lookback_days_effective}d · Collected "
            f"{b.scope.collected_at_utc.strftime('%Y-%m-%d %H:%M UTC')}",
            meta_style,
        )
    )

    # Summary & Hiring Outlook box
    story.append(Paragraph("Executive Summary", h2))
    story.append(Paragraph(escape(b.summary), body))

    if not (audience == "client_handoff" and b.hiring_outlook.suppressed_in_client_view):
        outlook_data = [
            [
                Paragraph(
                    f"<b>Hiring Outlook: {escape(b.hiring_outlook.label)}</b> "
                    f"({escape(b.hiring_outlook.confidence)} confidence)",
                    body,
                )
            ],
            [Paragraph(escape(b.hiring_outlook.reason), meta_style)],
        ]
        outlook_tbl = Table(outlook_data, colWidths=[7.1 * inch])
        outlook_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), ACCENT_BG),
                    ("BOX", (0, 0), (-1, -1), 0.75, INDIGO),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(Spacer(1, 4))
        story.append(outlook_tbl)

    # Recommendations card
    story.append(Paragraph("Actionable Recommendations", h2))
    sal = b.recommendations.salary_band
    sal_display = (
        f"{format_currency_amount(sal.p25, sal.currency)} – "
        f"{format_currency_amount(sal.p75, sal.currency)}/yr "
        f"(median {format_currency_amount(sal.median, sal.currency)}, P={sal.comparable_count})"
        if sal.available
        else f"Unavailable ({sal.comparable_count} comparable postings; >=5 required)"
    )
    top_skills_str = (
        ", ".join(
            f"{s.canonical_skill} ({s.posting_count}/{s.eligible_denominator})"
            for s in b.recommendations.top_skills
        )
        if b.recommendations.top_skills
        else "None verified"
    )
    rec_rows = [
        [
            "Recommended Title",
            Paragraph(escape(b.recommendations.recommended_title or "Unavailable"), body),
        ],
        ["Suggested Pay Band", Paragraph(escape(sal_display), body)],
        ["Lead Skills", Paragraph(escape(top_skills_str), body)],
    ]
    rec_tbl = Table(rec_rows, colWidths=[1.7 * inch, 5.4 * inch])
    rec_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), LIGHT_BG),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(rec_tbl)

    # Compensation chart
    story.append(Paragraph(f"Compensation Distribution ({b.compensation.currency}, Annual)", h2))
    chart = _build_pay_band_drawing(b)
    if chart is not None:
        story.append(chart)
    else:
        story.append(
            Paragraph(
                escape(b.compensation.unavailable_reason or "No comparable pay disclosed."), body
            )
        )
    story.append(
        Paragraph(
            f"Disclosure: {b.compensation.disclosed_count}/{b.compensation.relevant_count} "
            f"({format_pct_half_up(b.compensation.disclosure_rate)}) · Comparable: "
            f"{b.compensation.comparable_count}/{b.compensation.relevant_count} "
            f"({format_pct_half_up(b.compensation.comparable_coverage)}) · Excluded provider-predicted: "
            f"{b.compensation.predicted_excluded_count}.",
            meta_style,
        )
    )

    # Skills table
    if b.skills.ranked_skills:
        story.append(Paragraph("Most-Requested Canonical Skills (Snippet Lower Bound)", h2))
        sk_rows: list[list[object]] = [["Skill", "Postings", "Share", "Confidence"]]
        for sk in b.skills.ranked_skills[:8]:
            sk_rows.append(
                [
                    sk.canonical_skill,
                    f"{sk.posting_count}/{sk.eligible_denominator}",
                    f"{sk.share:.0%}",
                    sk.confidence,
                ]
            )
        sk_tbl = Table(sk_rows, colWidths=[3.2 * inch, 1.3 * inch, 1.2 * inch, 1.4 * inch])
        sk_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                    ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(sk_tbl)

    # Employers table
    if b.demand.top_employers:
        story.append(Paragraph("Top Observed Employers", h2))
        emp_rows: list[list[object]] = [["Employer", "Observed Ads", "Share"]]
        for emp in b.demand.top_employers:
            emp_rows.append(
                [emp.employer_name, str(emp.posting_count), f"{emp.share_of_relevant:.1%}"]
            )
        emp_tbl = Table(emp_rows, colWidths=[4.2 * inch, 1.4 * inch, 1.5 * inch])
        emp_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), LIGHT_BG),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(emp_tbl)

    # Caveats & Methodology
    story.append(Paragraph("Caveats, Reconciliation & Attribution", h2))
    rn = b.run_notes
    story.append(
        Paragraph(
            f"Sample reconciliation: {rn.raw_rows_fetched} raw → {rn.unique_candidates} unique "
            f"({rn.relevant_count} relevant, {rn.excluded_count} excluded, "
            f"{rn.uncertain_count} uncertain, {rn.unprocessed_count} unprocessed; "
            f"{rn.duplicate_rows_collapsed} duplicates collapsed). "
            f"Method {escape(b.metadata.method_version)} · Fingerprint "
            f"{escape(b.metadata.provenance_fingerprint)} · "
            f"Evidence integrity: {'VERIFIED' if integrity.passed else 'CHECK REQUIRED'} "
            f"({len(integrity.checks_run)} independent checks).",
            meta_style,
        )
    )
    for w in rn.warnings[:6]:
        story.append(Paragraph(f"• {escape(w)}", meta_style))
    story.append(
        Paragraph(
            f"Attribution: {escape(b.metadata.provider_attribution)} "
            f"({escape(b.metadata.provider_attribution_url)})",
            meta_style,
        )
    )
    seen_src_attr: set[str] = set()
    for p in b.evidence.postings.values():
        if p.inclusion_status == "included" and p.source_attribution_text:
            attr_line = (
                f"{p.source_attribution_text} ({p.source_attribution_url})"
                if p.source_attribution_url
                else p.source_attribution_text
            )
            if attr_line not in seen_src_attr:
                seen_src_attr.add(attr_line)
                story.append(Paragraph(f"Source attribution: {escape(attr_line)}", meta_style))

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buf.getvalue()
