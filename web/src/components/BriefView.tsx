"use client";

import { AlertTriangle, ArrowRight, ExternalLink, PanelRightOpen } from "lucide-react";
import { useState } from "react";
import { DraftJDComparator } from "@/components/DraftJDComparator";
import { ExecutionTracePanel } from "@/components/ExecutionTracePanel";
import type { MarketBrief, RevisionSummary, RunDetailResponse } from "@/lib/api-types";
import {
  confidenceTextClasses,
  formatDateTime,
  formatMoney,
  formatMoneyExact,
  formatPct,
  formatWholePct,
  outlookDotClasses,
} from "@/lib/format";

interface BriefViewProps {
  run: RunDetailResponse | null;
  brief: MarketBrief;
  selectedRevision: number;
  selectedFactId: string | null;
  drawerOpen: boolean;
  sampleId?: string | null;
  onInspectFact: (factId: string, triggerEl?: HTMLElement | null) => void;
  onOpenAllEvidence: (triggerEl?: HTMLElement | null, initialStatus?: string) => void;
}

const SECTION_LINKS = [
  { href: "#brief-summary", label: "Summary" },
  { href: "#brief-compensation", label: "Pay" },
  { href: "#brief-skills", label: "Skills & Employers" },
  { href: "#brief-evidence", label: "Findings" },
  { href: "#brief-draft-jd", label: "Draft JD" },
  { href: "#brief-run-notes", label: "Run notes" },
] as const;

const EXCLUSION_LABELS: Record<string, string> = {
  excluded_keyword: "Excluded keyword (local filter)",
  missing_include_keyword: "Missing required keyword (local filter)",
  work_mode_mismatch: "Work mode mismatch (local filter)",
  seniority_mismatch: "Seniority mismatch (local filter)",
  out_of_window: "Outside date window",
  role_mismatch: "Off-target role",
  location_mismatch: "Outside location scope",
  invalid_row: "Malformed source row",
};

function formatExclusionReason(code: string): string {
  if (EXCLUSION_LABELS[code]) return EXCLUSION_LABELS[code];
  return code
    .replace(/_/g, " ")
    .replace(/\b\w/g, (m) => m.toUpperCase());
}

export function BriefView({
  run,
  brief,
  selectedRevision,
  selectedFactId,
  drawerOpen,
  sampleId = null,
  onInspectFact,
  onOpenAllEvidence,
}: BriefViewProps) {
  const [draftJdOpenSignal, setDraftJdOpenSignal] = useState(0);
  const comp = brief.compensation;
  const demand = brief.demand;
  const skills = brief.skills;
  const rec = brief.recommendations;
  const rn = brief.run_notes;
  const revisions: RevisionSummary[] = run?.revisions || [];
  const activeRevMeta = revisions.find((r) => r.revision_number === selectedRevision);
  const resolvedRunId = run?.run_id || brief.metadata.run_id;

  // Compute pay bar positions safely
  const hasPayChart =
    comp.comparable_count > 0 &&
    comp.min_value !== null &&
    comp.min_value !== undefined &&
    comp.max_value !== null &&
    comp.max_value !== undefined &&
    comp.p25 !== null &&
    comp.p25 !== undefined &&
    comp.median !== null &&
    comp.median !== undefined &&
    comp.p75 !== null &&
    comp.p75 !== undefined;

  const paySpan = hasPayChart
    ? Math.max((comp.max_value as number) - (comp.min_value as number), 1)
    : 1;
  const pctPos = (v: number) =>
    Math.min(100, Math.max(0, ((v - (comp.min_value as number)) / paySpan) * 100));

  // Build visible applied filter chips (clearly labeling source vs local filters)
  const appliedScopeFilters: { group: string; label: string }[] = [];
  if (brief.scope.market_country_hint) {
    appliedScopeFilters.push({
      group: "Source",
      label: `Market ${brief.scope.market_country_hint.toUpperCase()}`,
    });
  }
  if (brief.scope.seniority && brief.scope.seniority !== "any") {
    appliedScopeFilters.push({ group: "Local", label: `Seniority: ${brief.scope.seniority}` });
  }
  if (brief.scope.work_mode && brief.scope.work_mode !== "any") {
    appliedScopeFilters.push({ group: "Local", label: `Work mode: ${brief.scope.work_mode}` });
  }
  if (brief.scope.include_keywords && brief.scope.include_keywords.length > 0) {
    appliedScopeFilters.push({
      group: "Local",
      label: `Must include: ${brief.scope.include_keywords.join(", ")}`,
    });
  }
  if (brief.scope.exclude_keywords && brief.scope.exclude_keywords.length > 0) {
    appliedScopeFilters.push({
      group: "Local",
      label: `Exclude: ${brief.scope.exclude_keywords.join(", ")}`,
    });
  }

  const exclusionEntries = Object.entries(rn.exclusion_breakdown || {}).filter(([, count]) => count > 0);

  return (
    <article
      aria-labelledby="brief-title"
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] overflow-hidden"
    >
      <div className="p-5 sm:p-7 lg:p-8 space-y-7">
        {/* Revision Diff Banner (when viewing a corrected revision v2+) */}
        {activeRevMeta && activeRevMeta.diff_summary && activeRevMeta.diff_summary.length > 0 && (
          <div className="rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] p-4 text-sm text-[var(--ink)]">
            <p className="font-medium text-[var(--accent)] mb-1">
              Changes in revision v{activeRevMeta.revision_number} (from v
              {activeRevMeta.parent_revision_number})
            </p>
            <ul className="list-disc pl-5 space-y-1 text-[var(--ink-secondary)]">
              {activeRevMeta.diff_summary.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}

        {/* Brief Header: Role, Place, Source, Data Window, Collection Time */}
        <header className="space-y-3.5">
          <div className="space-y-2">
            <p className="text-[13px] font-medium text-[var(--ink-muted)]">
              Talent market brief · {brief.scope.source_name}
            </p>
            <h1
              id="brief-title"
              className="text-2xl sm:text-[30px] font-semibold text-[var(--ink)] tracking-[-0.02em] leading-tight"
            >
              {brief.scope.effective_role} — {brief.scope.normalized_location}
            </h1>
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[13px] text-[var(--ink-muted)] tabular-nums pt-0.5">
              <span>
                Window{" "}
                <span className="font-medium text-[var(--ink)]">
                  Last {brief.scope.lookback_days_effective} days
                </span>
              </span>
              <span>
                Currency{" "}
                <span className="font-medium text-[var(--ink)]">{brief.scope.currency}</span> (
                {brief.scope.currency_source.replace(/_/g, " ")})
              </span>
              <span>
                Collected{" "}
                <span className="font-medium text-[var(--ink)]">
                  {formatDateTime(brief.scope.collected_at_utc)}
                </span>
              </span>
              {brief.scope.requested_location.toLowerCase() !==
                brief.scope.normalized_location.toLowerCase() && (
                <span>
                  Scope {brief.scope.requested_location} →{" "}
                  <span className="font-medium text-[var(--ink)]">
                    {brief.scope.normalized_location}
                  </span>
                </span>
              )}
            </div>

            {appliedScopeFilters.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {appliedScopeFilters.map((f) => (
                  <span
                    key={`${f.group}-${f.label}`}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[var(--hairline)] bg-[var(--canvas)] px-2.5 py-1 text-[13px] text-[var(--ink-secondary)]"
                  >
                    <span className="font-medium text-[var(--ink-muted)]">{f.group}:</span>
                    <span className="text-[var(--ink)]">{f.label}</span>
                  </span>
                ))}
              </div>
            )}
          </div>

          {/* Section jump navigation + Evidence Inspector trigger */}
          <div className="no-print pt-3 border-t border-[var(--hairline)] flex flex-wrap items-center justify-between gap-2">
            <nav
              aria-label="Brief sections"
              className="flex flex-wrap items-center gap-1 max-w-full"
            >
              {SECTION_LINKS.map((item) => (
                <a
                  key={item.href}
                  href={item.href}
                  onClick={
                    item.href === "#brief-draft-jd"
                      ? () => setDraftJdOpenSignal((n) => n + 1)
                      : undefined
                  }
                  className="inline-flex items-center h-9 rounded-lg px-2.5 sm:px-3 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] whitespace-nowrap shrink-0 transition-colors duration-150"
                >
                  {item.label}
                </a>
              ))}
            </nav>

            <button
              type="button"
              onClick={(e) => onOpenAllEvidence(e.currentTarget)}
              aria-pressed={drawerOpen}
              className={`inline-flex items-center gap-1.5 h-9 rounded-lg px-3.5 text-sm font-medium transition-colors duration-150 cursor-pointer whitespace-nowrap ${
                drawerOpen
                  ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "text-[var(--accent)] hover:bg-[var(--accent-soft)]"
              }`}
            >
              <PanelRightOpen className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
              <span>{drawerOpen ? "Inspector open" : "Open inspector"}</span>
            </button>
          </div>
        </header>

        {/* Partial data or Insufficient Evidence warning banner */}
        {brief.status !== "completed" && (
          <div
            role="status"
            className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 flex items-start gap-3 text-sm"
          >
            <AlertTriangle
              className="w-5 h-5 text-[var(--warn-ink)] shrink-0 mt-0.5"
              strokeWidth={1.5}
              aria-hidden="true"
            />
            <div>
              <p className="font-medium text-[var(--ink)]">
                {brief.status === "insufficient_evidence"
                  ? "Insufficient evidence: zero relevant postings observed"
                  : "Partial search results"}
              </p>
              <p className="text-sm text-[var(--ink-secondary)] mt-1">
                {brief.status === "insufficient_evidence"
                  ? "Pay and skill recommendations are withheld and client handoff is blocked until market evidence is available."
                  : "One or more pages failed or rows remained unprocessed. High confidence is capped at Medium."}
              </p>
            </div>
          </div>
        )}

        {/* Priority KPI Strip: Single source of truth for top metrics (zero duplicate stat boxes) */}
        <section aria-label="Key market indicators">
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--hairline)] rounded-xl border border-[var(--hairline)] overflow-hidden bg-[var(--surface)]">
            <button
              type="button"
              onClick={(e) => onInspectFact("demand.relevant_volume", e.currentTarget)}
              className={`text-left p-4 sm:p-5 transition-colors duration-150 cursor-pointer ${
                selectedFactId === "demand.relevant_volume"
                  ? "bg-[var(--accent-soft)]/70"
                  : "hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                Observed demand
              </span>
              <p className="mt-2 text-2xl sm:text-[28px] font-semibold text-[var(--ink)] leading-none tabular-nums">
                {demand.relevant_count} ads
              </p>
              <span className="mt-2.5 block text-[13px] text-[var(--ink-secondary)] tabular-nums">
                {demand.posted_last_7_days} in 7d · {demand.posted_last_30_days} in 30d ·{" "}
                {demand.distinct_known_employers} employers
              </span>
            </button>

            <button
              type="button"
              onClick={(e) => onInspectFact("compensation.median_and_band", e.currentTarget)}
              className={`text-left p-4 sm:p-5 transition-colors duration-150 cursor-pointer ${
                selectedFactId === "compensation.median_and_band"
                  ? "bg-[var(--accent-soft)]/70"
                  : "hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                Comparable pay median
              </span>
              <p className="mt-2 text-2xl sm:text-[28px] font-semibold text-[var(--ink)] leading-none tabular-nums">
                {comp.comparable_count > 0
                  ? formatMoney(comp.median, comp.currency)
                  : "No comparable pay"}
              </p>
              <span className="mt-2.5 block text-[13px] text-[var(--ink-secondary)] tabular-nums">
                {comp.comparable_count} of {comp.relevant_count} ads (
                {formatPct(comp.comparable_coverage)})
              </span>
            </button>

            <button
              type="button"
              onClick={(e) => onInspectFact("compensation.disclosure_rate", e.currentTarget)}
              className={`text-left p-4 sm:p-5 transition-colors duration-150 cursor-pointer ${
                selectedFactId === "compensation.disclosure_rate"
                  ? "bg-[var(--accent-soft)]/70"
                  : "hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                Explicit pay disclosure
              </span>
              <p className="mt-2 text-2xl sm:text-[28px] font-semibold text-[var(--ink)] leading-none tabular-nums">
                {comp.relevant_count > 0 ? formatPct(comp.disclosure_rate) : "Unavailable"}
              </p>
              <span className="mt-2.5 block text-[13px] text-[var(--ink-secondary)] tabular-nums">
                {comp.disclosed_count} disclosed · {comp.predicted_excluded_count} predicted excluded
              </span>
            </button>

            <button
              type="button"
              onClick={(e) => onInspectFact("outlook.activity_basis", e.currentTarget)}
              className={`text-left p-4 sm:p-5 transition-colors duration-150 cursor-pointer ${
                selectedFactId === "outlook.activity_basis"
                  ? "bg-[var(--accent-soft)]/70"
                  : "hover:bg-[var(--canvas)]"
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-[13px]">
                <span className="font-medium text-[var(--ink-muted)]">Hiring outlook</span>
                <span className={`font-medium ${confidenceTextClasses(brief.hiring_outlook.confidence)}`}>
                  {brief.hiring_outlook.confidence}
                </span>
              </div>
              <p className="mt-2 flex items-center gap-2 text-2xl sm:text-[26px] font-semibold text-[var(--ink)] leading-none">
                <span
                  className={`w-2.5 h-2.5 rounded-full shrink-0 ${outlookDotClasses(
                    brief.hiring_outlook.label
                  )}`}
                  aria-hidden="true"
                />
                <span>{brief.hiring_outlook.label}</span>
              </p>
              <span className="mt-2.5 block text-[13px] text-[var(--ink-secondary)] line-clamp-2 leading-snug">
                {brief.hiring_outlook.reason}
              </span>
            </button>
          </div>
        </section>

        {/* Executive Summary (constrained measure) + Campaign Positioning */}
        <section
          id="brief-summary"
          tabIndex={-1}
          aria-labelledby="summary-heading"
          className="brief-section-target grid grid-cols-1 xl:grid-cols-12 gap-7 focus:outline-none"
        >
          <div className="xl:col-span-7 space-y-2.5">
            <h2 id="summary-heading" className="text-base font-semibold text-[var(--ink)]">
              Executive summary
            </h2>
            <p className="text-[15px] sm:text-base text-[var(--ink)] leading-7 prose-measure">
              {brief.summary}
            </p>
          </div>

          <div className="xl:col-span-5 rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-5 space-y-4">
            <h2 className="text-base font-semibold text-[var(--ink)]">Campaign positioning</h2>

            <div className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-[13px] font-medium text-[var(--ink-muted)]">
                  Recommended job title
                </span>
                {rec.title_evidence_key && (
                  <button
                    type="button"
                    onClick={(e) => onInspectFact(rec.title_evidence_key!, e.currentTarget)}
                    className="no-print inline-flex items-center gap-1 text-[13px] font-medium text-[var(--accent)] hover:underline cursor-pointer"
                  >
                    <span>Supporting titles</span>
                    <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                  </button>
                )}
              </div>
              <p className="text-base font-semibold text-[var(--ink)]">
                {rec.recommended_title || "Unavailable"}
              </p>
              <p className="text-sm text-[var(--ink-secondary)] leading-6">{rec.title_rationale}</p>
            </div>

            <div className="pt-3.5 border-t border-[var(--hairline)] space-y-1.5">
              <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                Pay guidance ({rec.salary_band.currency}, annual)
              </span>
              {rec.salary_band.available ? (
                <p className="text-sm text-[var(--ink)] tabular-nums leading-6">
                  Target competitive range{" "}
                  <strong className="font-semibold">
                    {formatMoney(rec.salary_band.p25, rec.salary_band.currency)} –{" "}
                    {formatMoney(rec.salary_band.p75, rec.salary_band.currency)}
                  </strong>
                  {rec.salary_band.directional_only ? " (directional sample)" : ""}.
                </p>
              ) : (
                <p className="text-sm text-[var(--ink-secondary)] leading-6">
                  {rec.salary_band.explanation}
                </p>
              )}
            </div>

            {rec.top_skills && rec.top_skills.length > 0 ? (
              <div className="pt-3.5 border-t border-[var(--hairline)] space-y-2">
                <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
                  Priority skills to highlight
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {rec.top_skills.map((sk) => (
                    <button
                      key={sk.canonical_skill}
                      type="button"
                      onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                      className="rounded-lg border border-[var(--hairline)] bg-[var(--surface)] hover:border-[var(--border-strong)] px-2.5 py-1 text-[13px] font-medium text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                    >
                      {sk.canonical_skill}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              rec.skills_gap_explanation && (
                <div className="pt-3.5 border-t border-[var(--hairline)]">
                  <p className="text-sm text-[var(--ink-secondary)]">
                    {rec.skills_gap_explanation}
                  </p>
                </div>
              )
            )}
          </div>
        </section>

        {/* Compensation Distribution Scale */}
        <section
          id="brief-compensation"
          tabIndex={-1}
          aria-labelledby="comp-section-heading"
          className="brief-section-target space-y-4 pt-6 border-t border-[var(--hairline)] focus:outline-none"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="comp-section-heading" className="text-base font-semibold text-[var(--ink)]">
              Annual pay distribution ({comp.currency})
            </h2>
            <button
              type="button"
              onClick={(e) => onInspectFact("compensation.median_and_band", e.currentTarget)}
              className={`no-print inline-flex items-center gap-1.5 text-sm font-medium transition-colors duration-150 cursor-pointer rounded-lg px-3 h-9 ${
                selectedFactId === "compensation.median_and_band"
                  ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "text-[var(--accent)] hover:bg-[var(--accent-soft)]"
              }`}
            >
              <span>Inspect pay evidence &amp; exclusions</span>
              <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
            </button>
          </div>

          {hasPayChart ? (
            <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-5 space-y-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-sm font-medium text-[var(--ink)]">
                  Interquartile range (P25–P75) and median across {comp.comparable_count} comparable
                  postings
                </span>
                {comp.descriptive_only && (
                  <span className="text-[13px] font-medium text-[var(--warn-ink)]">
                    Descriptive only (1–4 observations; band withheld)
                  </span>
                )}
              </div>

              <div
                role="img"
                aria-label={`Annual ${comp.currency} pay distribution across ${comp.comparable_count} comparable postings: minimum ${formatMoneyExact(comp.min_value, comp.currency)}, 25th percentile ${formatMoneyExact(comp.p25, comp.currency)}, median ${formatMoneyExact(comp.median, comp.currency)}, 75th percentile ${formatMoneyExact(comp.p75, comp.currency)}, maximum ${formatMoneyExact(comp.max_value, comp.currency)}.`}
                className="relative h-10 flex items-center"
              >
                <div className="w-full h-2.5 bg-[#e2e7ef] rounded-sm relative">
                  <span
                    className="absolute left-0 top-1/2 -translate-y-1/2 w-px h-4 bg-[var(--border-strong)]"
                    aria-hidden="true"
                  />
                  <span
                    className="absolute right-0 top-1/2 -translate-y-1/2 w-px h-4 bg-[var(--border-strong)]"
                    aria-hidden="true"
                  />
                  <div
                    className="absolute top-1/2 -translate-y-1/2 h-4 rounded-[3px] bg-[var(--accent)]"
                    style={{
                      left: `${pctPos(comp.p25 as number)}%`,
                      width: `${Math.max(pctPos(comp.p75 as number) - pctPos(comp.p25 as number), 2)}%`,
                    }}
                  />
                  <div
                    className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-[3px] h-7 bg-[var(--ink)] rounded-full ring-2 ring-[var(--canvas)]"
                    style={{ left: `${pctPos(comp.median as number)}%` }}
                  />
                </div>
              </div>

              <dl className="grid grid-cols-2 sm:grid-cols-5 gap-4 text-sm tabular-nums">
                <div>
                  <dt className="text-[13px] text-[var(--ink-muted)]">Min</dt>
                  <dd className="mt-0.5 font-mono-code text-[var(--ink-secondary)]">
                    {formatMoney(comp.min_value, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[13px] text-[var(--ink-muted)]">P25</dt>
                  <dd className="mt-0.5 font-mono-code font-semibold text-[var(--accent)]">
                    {formatMoney(comp.p25, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[13px] text-[var(--ink-muted)]">Median</dt>
                  <dd className="mt-0.5 font-mono-code font-semibold text-[var(--ink)]">
                    {formatMoney(comp.median, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[13px] text-[var(--ink-muted)]">P75</dt>
                  <dd className="mt-0.5 font-mono-code font-semibold text-[var(--accent)]">
                    {formatMoney(comp.p75, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[13px] text-[var(--ink-muted)]">Max</dt>
                  <dd className="mt-0.5 font-mono-code text-[var(--ink-secondary)]">
                    {formatMoney(comp.max_value, comp.currency)}
                  </dd>
                </div>
              </dl>

              {comp.annualization_notes && comp.annualization_notes.length > 0 && (
                <p className="text-[13px] text-[var(--ink-muted)] pt-3 border-t border-[var(--hairline)] leading-relaxed">
                  Normalization: {comp.annualization_notes.join(" ")}
                </p>
              )}
            </div>
          ) : (
            <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 text-sm text-[var(--ink-secondary)]">
              <strong className="font-medium text-[var(--ink)]">No comparable pay disclosed.</strong>{" "}
              {comp.predicted_excluded_count > 0 &&
                `${comp.predicted_excluded_count} provider-predicted salary estimates were excluded because they are not employer-disclosed.`}
            </div>
          )}
        </section>

        {/* Ranked Skills + Top Observed Employers */}
        <section
          id="brief-skills"
          tabIndex={-1}
          aria-labelledby="skills-section-heading"
          className="brief-section-target grid grid-cols-1 lg:grid-cols-12 gap-8 pt-6 border-t border-[var(--hairline)] focus:outline-none"
        >
          <div className="lg:col-span-7 space-y-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 id="skills-section-heading" className="text-base font-semibold text-[var(--ink)]">
                Ranked skills
              </h2>
              <span className="text-[13px] font-mono-code text-[var(--ink-muted)] tabular-nums">
                Text coverage {skills.analyzed_with_text_count}/{skills.relevant_count} (
                {formatPct(skills.text_coverage)})
              </span>
            </div>
            <p className="text-[13px] text-[var(--ink-secondary)] leading-relaxed prose-measure">
              {skills.snippet_lower_bound_note}
            </p>

            {skills.ranked_skills && skills.ranked_skills.length > 0 ? (
              <ul className="divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
                {skills.ranked_skills.slice(0, 10).map((sk) => {
                  const isSelected = selectedFactId === sk.evidence_key;
                  const pct = Math.max(3, Math.round(sk.share * 100));
                  return (
                    <li key={sk.canonical_skill}>
                      <button
                        type="button"
                        onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                        className={`w-full text-left py-3 px-2.5 -mx-2.5 rounded-lg transition-colors duration-150 cursor-pointer ${
                          isSelected ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--canvas)]"
                        }`}
                      >
                        <div className="flex items-baseline justify-between gap-3 text-[15px]">
                          <span className="font-medium text-[var(--ink)]">
                            {sk.canonical_skill}
                          </span>
                          <span className="flex items-baseline gap-3 text-[13px] tabular-nums shrink-0">
                            <span className={confidenceTextClasses(sk.confidence)}>
                              {sk.confidence}
                            </span>
                            <span className="font-mono-code text-[var(--ink)]">
                              {sk.posting_count}/{sk.eligible_denominator}
                            </span>
                            <span className="font-mono-code text-[var(--ink-muted)] w-11 text-right">
                              {formatWholePct(sk.share)}
                            </span>
                          </span>
                        </div>
                        <div className="mt-2 w-full h-1.5 bg-[#eaecf0] rounded-full overflow-hidden">
                          <div
                            className="h-full bg-[var(--accent)] rounded-full"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-sm text-[var(--ink-secondary)] py-4">
                No canonical skills were verified in titles or snippets.
              </p>
            )}
          </div>

          <div className="lg:col-span-5 space-y-3">
            <div className="flex items-baseline justify-between gap-2">
              <h2 className="text-base font-semibold text-[var(--ink)]">Top observed employers</h2>
              <span className="text-[13px] font-mono-code text-[var(--ink-muted)] tabular-nums">
                {demand.distinct_known_employers} known
              </span>
            </div>

            {demand.top_employers && demand.top_employers.length > 0 ? (
              <ul className="divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
                {demand.top_employers.map((emp) => {
                  const isSelected = selectedFactId === emp.evidence_key;
                  return (
                    <li key={emp.employer_name}>
                      <button
                        type="button"
                        onClick={(e) => onInspectFact(emp.evidence_key, e.currentTarget)}
                        className={`w-full py-3 px-2.5 -mx-2.5 rounded-lg flex items-center justify-between gap-3 text-left transition-colors duration-150 cursor-pointer ${
                          isSelected ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--canvas)]"
                        }`}
                      >
                        <span className="text-[15px] text-[var(--ink)] truncate">
                          {emp.employer_name}
                        </span>
                        <span className="text-[13px] font-mono-code text-[var(--ink-secondary)] tabular-nums shrink-0">
                          {emp.posting_count} ads · {formatWholePct(emp.share_of_relevant)}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-sm text-[var(--ink-secondary)] py-4">No named employers observed.</p>
            )}

            {demand.missing_employer_count > 0 && (
              <p className="text-[13px] text-[var(--ink-muted)] tabular-nums">
                Employer name missing on {demand.missing_employer_count} of {demand.relevant_count}{" "}
                relevant ads.
              </p>
            )}
          </div>
        </section>

        {/* Traceable Findings & Evidence */}
        <section
          id="brief-evidence"
          tabIndex={-1}
          aria-labelledby="insights-heading"
          className="brief-section-target space-y-4 pt-6 border-t border-[var(--hairline)] focus:outline-none"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="insights-heading" className="text-base font-semibold text-[var(--ink)]">
              Traceable findings
            </h2>
            <button
              type="button"
              onClick={(e) => onOpenAllEvidence(e.currentTarget)}
              className="no-print inline-flex items-center gap-1.5 text-sm font-medium text-[var(--accent)] hover:text-[var(--accent-hover)] transition-colors duration-150 cursor-pointer"
            >
              <span>
                Browse all evidence &amp; exclusions ({rn.unique_candidates} unique candidates)
              </span>
              <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
            </button>
          </div>

          <div className="divide-y divide-[var(--hairline)] border-t border-[var(--hairline)]">
            {brief.insights.map((ins) => {
              const isSelected = selectedFactId === ins.evidence_key;
              return (
                <div
                  key={ins.insight_id}
                  className={`py-4 flex flex-col sm:flex-row sm:items-start justify-between gap-4 transition-colors duration-150 ${
                    isSelected ? "bg-[var(--accent-soft)]/50 -mx-3 px-3 rounded-xl" : ""
                  }`}
                >
                  <div className="space-y-1.5 min-w-0">
                    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                      <h3 className="text-[15px] font-semibold text-[var(--ink)]">{ins.title}</h3>
                      <span className={`text-[13px] font-medium ${confidenceTextClasses(ins.confidence)}`}>
                        {ins.confidence} confidence
                      </span>
                      <span className="text-[13px] text-[var(--ink-muted)] tabular-nums">
                        <span className="font-mono-code">
                          {ins.support_count}/{ins.denominator}
                        </span>{" "}
                        {ins.support_label}
                      </span>
                    </div>
                    <p className="text-[15px] text-[var(--ink-secondary)] leading-6 prose-measure">
                      {ins.finding}
                    </p>
                    {ins.caveat && (
                      <p className="text-[13px] text-[var(--ink-muted)] leading-5 prose-measure">
                        {ins.caveat}
                      </p>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={(e) => onInspectFact(ins.evidence_key, e.currentTarget)}
                    className="no-print shrink-0 inline-flex items-center gap-1.5 h-9 rounded-lg px-3 text-sm font-medium text-[var(--accent)] hover:bg-[var(--accent-soft)] transition-colors duration-150 cursor-pointer"
                  >
                    <span>View evidence</span>
                    <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                  </button>
                </div>
              );
            })}
          </div>
        </section>

        {/* Client Draft Job Ad Comparator */}
        <DraftJDComparator
          sectionId="brief-draft-jd"
          runId={resolvedRunId}
          revisionNumber={selectedRevision}
          brief={brief}
          sampleId={sampleId}
          openSignal={draftJdOpenSignal}
          onInspectFact={onInspectFact}
        />

        {/* Execution Trace & Independent Pre-Export Integrity Audit */}
        <ExecutionTracePanel
          runId={resolvedRunId}
          revisionNumber={selectedRevision}
          brief={brief}
          sampleId={sampleId}
        />

        {/* Run Notes, Q&A, Reconciliation, Filter Impact & Attribution */}
        <section
          id="brief-run-notes"
          tabIndex={-1}
          aria-labelledby="run-notes-heading"
          className="brief-section-target space-y-5 pt-6 border-t border-[var(--hairline)] text-sm text-[var(--ink-secondary)] focus:outline-none"
        >
          <h2 id="run-notes-heading" className="text-base font-semibold text-[var(--ink)]">
            Run notes, reconciliation &amp; caveats
          </h2>

          <dl className="grid grid-cols-2 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--hairline)] rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] py-3.5 tabular-nums">
            <div className="px-4 py-1">
              <dt className="text-[13px] text-[var(--ink-muted)]">Raw rows fetched</dt>
              <dd className="mt-1 text-base font-mono-code font-semibold text-[var(--ink)]">
                {rn.raw_rows_fetched}
              </dd>
            </div>
            <div className="px-4 py-1">
              <dt className="text-[13px] text-[var(--ink-muted)]">Duplicates collapsed</dt>
              <dd className="mt-1 text-base font-mono-code font-semibold text-[var(--ink)]">
                {rn.duplicate_rows_collapsed}
              </dd>
            </div>
            <div className="px-4 py-1">
              <dt className="text-[13px] text-[var(--ink-muted)]">Confirmed relevant</dt>
              <dd className="mt-1 text-base font-mono-code font-semibold text-[var(--positive-ink)]">
                {rn.relevant_count}
              </dd>
            </div>
            <div className="px-4 py-1">
              <dt className="text-[13px] text-[var(--ink-muted)]">Excluded / Uncertain</dt>
              <dd className="mt-1 text-base font-mono-code font-semibold text-[var(--ink)]">
                {rn.excluded_count} / {rn.uncertain_count}
              </dd>
            </div>
          </dl>

          {exclusionEntries.length > 0 && (
            <div className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-[var(--ink)]">
                  Evidence filtering &amp; exclusion impact
                </h3>
                <button
                  type="button"
                  onClick={(e) => onOpenAllEvidence(e.currentTarget, "excluded")}
                  className="no-print inline-flex items-center gap-1 text-[13px] font-medium text-[var(--accent)] hover:underline cursor-pointer"
                >
                  <span>Inspect excluded records</span>
                  <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                </button>
              </div>
              <div className="flex flex-wrap gap-2">
                {exclusionEntries.map(([reason, count]) => (
                  <span
                    key={reason}
                    className="inline-flex items-center gap-2 rounded-lg border border-[var(--hairline)] bg-[var(--surface)] px-3 py-1.5 text-[13px] tabular-nums"
                  >
                    <span className="text-[var(--ink-secondary)]">
                      {formatExclusionReason(reason)}
                    </span>
                    <span className="font-mono-code font-semibold text-[var(--ink)]">{count}</span>
                  </span>
                ))}
              </div>
            </div>
          )}

          {rn.qa_history && rn.qa_history.length > 0 && (
            <div className="space-y-2 prose-measure">
              <h3 className="font-semibold text-[var(--ink)]">Clarification Q&amp;A</h3>
              <ul className="space-y-2.5 divide-y divide-[var(--hairline)]">
                {rn.qa_history.map((item, i) => (
                  <li key={i} className="pt-2.5 first:pt-0">
                    <span className="font-medium text-[var(--ink)]">
                      Q: {String(item.prompt || "")}
                    </span>
                    <span className="block text-[var(--ink-secondary)] mt-0.5">
                      A: {String(item.answer || "")}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {rn.expansions_performed && rn.expansions_performed.length > 0 && (
            <div className="space-y-1.5 prose-measure">
              <h3 className="font-semibold text-[var(--ink)]">
                Bounded search expansions ({rn.expansion_count}/2)
              </h3>
              <ul className="list-disc pl-5 space-y-1">
                {rn.expansions_performed.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.approved_plan_edits && rn.approved_plan_edits.length > 0 && (
            <div className="space-y-1.5 prose-measure">
              <h3 className="font-semibold text-[var(--ink)]">Approved plan edits</h3>
              <ul className="list-disc pl-5 space-y-1">
                {rn.approved_plan_edits.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.assumptions && rn.assumptions.length > 0 && (
            <div className="space-y-1.5 prose-measure">
              <h3 className="font-semibold text-[var(--ink)]">Assumptions</h3>
              <ul className="list-disc pl-5 space-y-1">
                {rn.assumptions.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.warnings && rn.warnings.length > 0 && (
            <div className="space-y-1.5 prose-measure">
              <h3 className="font-semibold text-[var(--warn-ink)]">Caveats &amp; quality notes</h3>
              <ul className="list-disc pl-5 space-y-1 text-[var(--ink-secondary)]">
                {rn.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.analyst_notes && rn.analyst_notes.length > 0 && (
            <div className="rounded-xl bg-[var(--canvas)] border border-[var(--hairline)] p-4 space-y-1.5 prose-measure">
              <h3 className="font-semibold text-[var(--ink)]">
                Analyst review notes (separate from source facts)
              </h3>
              <ul className="list-disc pl-5 space-y-1">
                {rn.analyst_notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </div>
          )}

          <footer className="pt-4 border-t border-[var(--hairline)] flex flex-wrap items-center justify-between gap-2 text-[13px] text-[var(--ink-muted)]">
            <span>
              {brief.metadata.provider_attribution}{" "}
              <a
                href={brief.metadata.provider_attribution_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-[var(--accent)] hover:underline"
              >
                <span>Attribution</span>
                <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
              </a>
            </span>
            <span className="font-mono-code">
              Method {brief.metadata.method_version} · Rev v{brief.metadata.revision_number} ·{" "}
              {brief.metadata.provenance_fingerprint.slice(0, 12)}
            </span>
          </footer>
        </section>
      </div>
    </article>
  );
}
