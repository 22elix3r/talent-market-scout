"use client";

import {
  AlertTriangle,
  ArrowRight,
  Check,
  Copy,
  Download,
  ExternalLink,
  FileDown,
  FileText,
  Plus,
} from "lucide-react";
import { useState } from "react";
import { DraftJDComparator } from "@/components/DraftJDComparator";
import { ExecutionTracePanel } from "@/components/ExecutionTracePanel";
import { scoutApi } from "@/lib/api-client";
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
  run: RunDetailResponse;
  brief: MarketBrief;
  selectedRevision: number;
  selectedFactId: string | null;
  onSelectRevision: (rev: number) => void;
  onInspectFact: (factId: string, triggerEl?: HTMLElement | null) => void;
  onOpenAllEvidence: (triggerEl?: HTMLElement | null) => void;
  onOpenExportModal: (triggerEl?: HTMLElement | null) => void;
  onApproveRevision: () => void;
  onNewSearch: () => void;
  approving: boolean;
  switchingRevision?: boolean;
}

async function copyTextSafe(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below
  }
  try {
    const el = document.createElement("textarea");
    el.value = text;
    el.setAttribute("readonly", "");
    el.style.position = "fixed";
    el.style.opacity = "0";
    document.body.appendChild(el);
    el.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(el);
    return ok;
  } catch {
    return false;
  }
}

export function BriefView({
  run,
  brief,
  selectedRevision,
  selectedFactId,
  onSelectRevision,
  onInspectFact,
  onOpenAllEvidence,
  onOpenExportModal,
  onApproveRevision,
  onNewSearch,
  approving,
  switchingRevision = false,
}: BriefViewProps) {
  const [copied, setCopied] = useState(false);

  const comp = brief.compensation;
  const demand = brief.demand;
  const skills = brief.skills;
  const rec = brief.recommendations;
  const rn = brief.run_notes;
  const revisions: RevisionSummary[] = run.revisions || [];
  const activeRevMeta = revisions.find((r) => r.revision_number === selectedRevision);

  async function handleCopyBrief() {
    let text = brief.summary;
    try {
      text = await scoutApi.fetchExportText(
        run.run_id,
        selectedRevision,
        "assessment_full",
        "markdown"
      );
    } catch {
      // Fallback to executive summary
    }
    const ok = await copyTextSafe(text);
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  }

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

  return (
    <article
      aria-labelledby="brief-title"
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] overflow-hidden"
    >
      {/* Top Action & Revision Bar */}
      <div className="no-print px-6 sm:px-8 py-3 border-b border-[var(--hairline)] flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          {revisions.length > 0 && (
            <label className="inline-flex items-center gap-2 text-[var(--ink-muted)]">
              <span>Revision</span>
              <select
                aria-label="Select brief revision"
                value={selectedRevision}
                disabled={switchingRevision || approving}
                onChange={(e) => onSelectRevision(Number(e.target.value))}
                className="h-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 text-xs font-mono-code font-medium text-[var(--ink)] hover:border-[var(--border-strong)] disabled:opacity-50 transition-colors duration-150"
              >
                {revisions.map((r) => (
                  <option key={r.revision_number} value={r.revision_number}>
                    v{r.revision_number} ({r.approval_status})
                  </option>
                ))}
              </select>
            </label>
          )}

          {brief.metadata.approval_status === "approved" ? (
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--positive-ink)]">
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--positive-ink)]" aria-hidden="true" />
              <span>Approved</span>
            </span>
          ) : (
            <button
              type="button"
              disabled={approving || switchingRevision || brief.metadata.evidence_expired}
              onClick={onApproveRevision}
              className="inline-flex items-center gap-1.5 h-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] px-3 text-xs font-medium text-[var(--ink)] disabled:opacity-45 transition-colors duration-150 cursor-pointer"
            >
              <Check className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
              <span>{approving ? "Approving..." : `Approve v${selectedRevision}`}</span>
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            onClick={handleCopyBrief}
            className="inline-flex items-center gap-1.5 h-8 rounded-lg px-2.5 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
          >
            {copied ? (
              <Check className="w-4 h-4 text-[var(--positive-ink)]" strokeWidth={1.5} aria-hidden="true" />
            ) : (
              <Copy className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            )}
            <span>{copied ? "Copied" : "Copy brief"}</span>
          </button>

          <a
            href={scoutApi.exportUrl(run.run_id, selectedRevision, "assessment_full", "markdown")}
            download
            className="inline-flex items-center gap-1.5 h-8 rounded-lg px-2.5 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150"
          >
            <FileText className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Markdown</span>
          </a>

          <a
            href={scoutApi.exportUrl(run.run_id, selectedRevision, "assessment_full", "json")}
            download
            className="inline-flex items-center gap-1.5 h-8 rounded-lg px-2.5 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150"
          >
            <Download className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>JSON</span>
          </a>

          <span className="hidden sm:inline-block h-4 w-px bg-[var(--hairline)] mx-1" aria-hidden="true" />

          <button
            type="button"
            disabled={switchingRevision}
            onClick={(e) => onOpenExportModal(e.currentTarget)}
            className="inline-flex items-center gap-1.5 h-8 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-50 px-3 text-xs font-medium text-white active:scale-[0.98] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            <FileDown className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
            <span>PDF &amp; Client Handoff</span>
          </button>

          <button
            type="button"
            onClick={onNewSearch}
            className="inline-flex items-center gap-1.5 h-8 rounded-lg px-2.5 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
          >
            <Plus className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>New search</span>
          </button>
        </div>
      </div>

      <div className="p-6 sm:p-8 space-y-8">
        {/* Revision Diff Banner (when viewing a corrected revision v2+) */}
        {activeRevMeta && activeRevMeta.diff_summary && activeRevMeta.diff_summary.length > 0 && (
          <div className="rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] p-4 text-xs text-[var(--ink)]">
            <p className="font-medium text-[var(--accent)] mb-1">
              Changes in revision v{activeRevMeta.revision_number} (from v
              {activeRevMeta.parent_revision_number})
            </p>
            <ul className="list-disc pl-4 space-y-1 text-[var(--ink-secondary)]">
              {activeRevMeta.diff_summary.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}

        {/* Brief Header: Role, Place, Source, Data Window, Collection Time */}
        <header className="space-y-2">
          <p className="text-xs text-[var(--ink-muted)]">
            Talent market brief · {brief.scope.source_name}
          </p>
          <h1
            id="brief-title"
            className="text-2xl sm:text-[30px] font-medium text-[var(--ink)] tracking-[-0.02em] leading-tight"
          >
            {brief.scope.effective_role} — {brief.scope.normalized_location}
          </h1>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--ink-muted)] tabular-nums pt-1">
            <span>
              Request{" "}
              <span className="font-medium text-[var(--ink)]">{brief.scope.original_request}</span>
            </span>
            {brief.scope.requested_location.toLowerCase() !==
              brief.scope.normalized_location.toLowerCase() && (
              <span>
                Normalized {brief.scope.requested_location} →{" "}
                <span className="font-medium text-[var(--ink)]">
                  {brief.scope.normalized_location}
                </span>
              </span>
            )}
            <span>
              Window{" "}
              <span className="font-medium text-[var(--ink)]">
                Last {brief.scope.lookback_days_effective} days
              </span>
            </span>
            <span>
              Currency <span className="font-medium text-[var(--ink)]">{brief.scope.currency}</span>{" "}
              ({brief.scope.currency_source.replace(/_/g, " ")})
            </span>
            <span>
              Collected{" "}
              <span className="font-medium text-[var(--ink)]">
                {formatDateTime(brief.scope.collected_at_utc)}
              </span>
            </span>
          </div>
        </header>

        {/* Partial data or Insufficient Evidence warning banner */}
        {brief.status !== "completed" && (
          <div
            role="status"
            className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 flex items-start gap-3 text-sm"
          >
            <AlertTriangle
              className="w-4 h-4 text-[var(--warn-ink)] shrink-0 mt-0.5"
              strokeWidth={1.5}
              aria-hidden="true"
            />
            <div>
              <p className="font-medium text-[var(--ink)]">
                {brief.status === "insufficient_evidence"
                  ? "Insufficient evidence: zero relevant postings observed"
                  : "Partial search results"}
              </p>
              <p className="text-xs text-[var(--ink-secondary)] mt-1">
                {brief.status === "insufficient_evidence"
                  ? "Pay and skill recommendations are withheld and client handoff is blocked until market evidence is available."
                  : "One or more pages failed or rows remained unprocessed. High confidence is capped at Medium."}
              </p>
            </div>
          </div>
        )}

        {/* Executive Summary + Quiet Hiring Outlook */}
        <section aria-labelledby="summary-heading" className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-2">
            <h2 id="summary-heading" className="text-xs font-medium text-[var(--ink-muted)]">
              Executive summary
            </h2>
            <p className="text-[15px] text-[var(--ink)] leading-7">{brief.summary}</p>
          </div>

          <div
            className={`rounded-xl p-5 flex flex-col justify-between transition-colors duration-150 ${
              selectedFactId === "outlook.activity_basis"
                ? "bg-[var(--accent-soft)]"
                : "bg-[var(--canvas)]"
            }`}
          >
            <div>
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="text-[var(--ink-muted)]">Hiring outlook</span>
                <span className={confidenceTextClasses(brief.hiring_outlook.confidence)}>
                  {brief.hiring_outlook.confidence} confidence
                </span>
              </div>
              <p className="mt-2 flex items-center gap-2 text-xl font-medium text-[var(--ink)]">
                <span
                  className={`w-2 h-2 rounded-full shrink-0 ${outlookDotClasses(
                    brief.hiring_outlook.label
                  )}`}
                  aria-hidden="true"
                />
                <span>{brief.hiring_outlook.label}</span>
              </p>
              <p className="mt-2 text-xs text-[var(--ink-secondary)] leading-5">
                {brief.hiring_outlook.reason}
              </p>
            </div>
            <button
              type="button"
              onClick={(e) => onInspectFact("outlook.activity_basis", e.currentTarget)}
              className="no-print mt-4 inline-flex items-center gap-1 text-left text-xs font-medium text-[var(--accent)] hover:text-[var(--accent-hover)] transition-colors duration-150 cursor-pointer"
            >
              <span>Inspect trailing-30d basis</span>
              <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
            </button>
          </div>
        </section>

        {/* Joveo-style Connected KPI Strip (flat hairline dividers, numbers only) */}
        <section
          aria-labelledby="comp-section-heading"
          className="space-y-6 pt-6 border-t border-[var(--hairline)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="comp-section-heading" className="text-base font-medium text-[var(--ink)]">
              Compensation evidence ({comp.currency}, annual)
            </h2>
            <button
              type="button"
              onClick={(e) => onInspectFact("compensation.median_and_band", e.currentTarget)}
              className={`no-print inline-flex items-center gap-1.5 text-xs font-medium transition-colors duration-150 cursor-pointer rounded-lg px-2.5 h-8 ${
                selectedFactId === "compensation.median_and_band"
                  ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "text-[var(--accent)] hover:bg-[var(--accent-soft)]"
              }`}
            >
              <span>Inspect median &amp; exclusions</span>
              <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-[var(--hairline)] rounded-xl border border-[var(--hairline)] overflow-hidden">
            <button
              type="button"
              onClick={(e) => onInspectFact("compensation.median_and_band", e.currentTarget)}
              className={`text-left p-4 transition-colors duration-150 cursor-pointer ${
                selectedFactId === "compensation.median_and_band"
                  ? "bg-[var(--accent-soft)]/70"
                  : "hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block text-xs text-[var(--ink-muted)]">Comparable pay median</span>
              <p className="mt-2 text-2xl sm:text-[28px] font-medium text-[var(--ink)] leading-none tabular-nums">
                {comp.comparable_count > 0
                  ? formatMoney(comp.median, comp.currency)
                  : "No comparable pay"}
              </p>
              <span className="mt-2 block text-xs text-[var(--ink-secondary)] tabular-nums">
                {comp.comparable_count} of {comp.relevant_count} ads ({formatPct(comp.comparable_coverage)})
              </span>
            </button>

            <button
              type="button"
              onClick={(e) => onInspectFact("compensation.disclosure_rate", e.currentTarget)}
              className={`text-left p-4 transition-colors duration-150 cursor-pointer ${
                selectedFactId === "compensation.disclosure_rate"
                  ? "bg-[var(--accent-soft)]/70"
                  : "hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block text-xs text-[var(--ink-muted)]">Explicit pay disclosure</span>
              <p className="mt-2 text-2xl sm:text-[28px] font-medium text-[var(--ink)] leading-none tabular-nums">
                {comp.relevant_count > 0 ? formatPct(comp.disclosure_rate) : "Unavailable"}
              </p>
              <span className="mt-2 block text-xs text-[var(--ink-secondary)] tabular-nums">
                {comp.disclosed_count} of {comp.relevant_count} postings · {comp.predicted_excluded_count} predicted excluded
              </span>
            </button>

            <button
              type="button"
              onClick={(e) => onInspectFact("demand.relevant_volume", e.currentTarget)}
              className={`text-left p-4 transition-colors duration-150 cursor-pointer ${
                selectedFactId === "demand.relevant_volume"
                  ? "bg-[var(--accent-soft)]/70"
                  : "hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block text-xs text-[var(--ink-muted)]">Observed relevant demand</span>
              <p className="mt-2 text-2xl sm:text-[28px] font-medium text-[var(--ink)] leading-none tabular-nums">
                {demand.relevant_count} ads
              </p>
              <span className="mt-2 block text-xs text-[var(--ink-secondary)] tabular-nums">
                {demand.posted_last_7_days} in 7d · {demand.posted_last_30_days} in 30d · {demand.distinct_known_employers} employers
              </span>
            </button>
          </div>

          {/* Signature Visual Moment 1: Calibrated Pay Distribution Scale */}
          {hasPayChart ? (
            <div className="rounded-xl bg-[var(--canvas)] p-5 space-y-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-xs font-medium text-[var(--ink)]">
                  Pay distribution scale · P25–P75 and median across {comp.comparable_count} comparable postings
                </span>
                {comp.descriptive_only && (
                  <span className="text-xs text-[var(--warn-ink)]">
                    Descriptive only (1–4 observations; band withheld)
                  </span>
                )}
              </div>

              <div
                role="img"
                aria-label={`Annual ${comp.currency} pay distribution across ${comp.comparable_count} comparable postings: minimum ${formatMoneyExact(comp.min_value, comp.currency)}, 25th percentile ${formatMoneyExact(comp.p25, comp.currency)}, median ${formatMoneyExact(comp.median, comp.currency)}, 75th percentile ${formatMoneyExact(comp.p75, comp.currency)}, maximum ${formatMoneyExact(comp.max_value, comp.currency)}.`}
                className="relative h-10 flex items-center"
              >
                {/* Min / Max whiskers + full track */}
                <div className="w-full h-2 bg-[#e4e7ec] rounded-sm relative">
                  <span
                    className="absolute left-0 top-1/2 -translate-y-1/2 w-px h-4 bg-[var(--border-strong)]"
                    aria-hidden="true"
                  />
                  <span
                    className="absolute right-0 top-1/2 -translate-y-1/2 w-px h-4 bg-[var(--border-strong)]"
                    aria-hidden="true"
                  />
                  {/* P25–P75 middle 50% band in Joveo Cobalt */}
                  <div
                    className="absolute top-1/2 -translate-y-1/2 h-3.5 rounded-[3px] bg-[var(--accent)]"
                    style={{
                      left: `${pctPos(comp.p25 as number)}%`,
                      width: `${Math.max(pctPos(comp.p75 as number) - pctPos(comp.p25 as number), 2)}%`,
                    }}
                  />
                  {/* Median tick */}
                  <div
                    className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-[3px] h-7 bg-[var(--ink)] rounded-full ring-2 ring-[var(--canvas)]"
                    style={{ left: `${pctPos(comp.median as number)}%` }}
                  />
                </div>
              </div>

              {/* Aligned 5-column tabular readout */}
              <dl className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs tabular-nums">
                <div>
                  <dt className="text-[var(--ink-muted)]">Min</dt>
                  <dd className="mt-0.5 font-mono-code text-[var(--ink-secondary)]">
                    {formatMoney(comp.min_value, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-muted)]">P25</dt>
                  <dd className="mt-0.5 font-mono-code font-medium text-[var(--accent)]">
                    {formatMoney(comp.p25, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-muted)]">Median</dt>
                  <dd className="mt-0.5 font-mono-code font-medium text-[var(--ink)]">
                    {formatMoney(comp.median, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-muted)]">P75</dt>
                  <dd className="mt-0.5 font-mono-code font-medium text-[var(--accent)]">
                    {formatMoney(comp.p75, comp.currency)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-muted)]">Max</dt>
                  <dd className="mt-0.5 font-mono-code text-[var(--ink-secondary)]">
                    {formatMoney(comp.max_value, comp.currency)}
                  </dd>
                </div>
              </dl>

              {comp.annualization_notes && comp.annualization_notes.length > 0 && (
                <p className="text-xs text-[var(--ink-muted)] pt-2 border-t border-[var(--hairline)]">
                  Normalization: {comp.annualization_notes.join(" ")}
                </p>
              )}
            </div>
          ) : (
            <div className="rounded-xl bg-[var(--canvas)] p-4 text-sm text-[var(--ink-secondary)]">
              <strong className="font-medium text-[var(--ink)]">No comparable pay disclosed.</strong>{" "}
              {comp.predicted_excluded_count > 0 &&
                `${comp.predicted_excluded_count} provider-predicted salary estimates were excluded because they are not employer-disclosed.`}
            </div>
          )}
        </section>

        {/* Recommended Campaign Positioning — clean border-light 3-column summary */}
        <section
          aria-labelledby="rec-heading"
          className="space-y-4 pt-6 border-t border-[var(--hairline)]"
        >
          <h2 id="rec-heading" className="text-base font-medium text-[var(--ink)]">
            Recommended campaign positioning
          </h2>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            {/* Recommended Title */}
            <div className="flex flex-col justify-between space-y-3">
              <div>
                <span className="text-xs text-[var(--ink-muted)]">Recommended job title</span>
                <p className="mt-1 text-base font-medium text-[var(--ink)]">
                  {rec.recommended_title || "Unavailable"}
                </p>
                <p className="mt-1 text-xs text-[var(--ink-secondary)] leading-5">
                  {rec.title_rationale}
                </p>
              </div>
              {rec.title_evidence_key && (
                <button
                  type="button"
                  onClick={(e) => onInspectFact(rec.title_evidence_key!, e.currentTarget)}
                  className="no-print inline-flex items-center gap-1 text-left text-xs font-medium text-[var(--accent)] hover:text-[var(--accent-hover)] transition-colors duration-150 cursor-pointer"
                >
                  <span>View supporting titles</span>
                  <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                </button>
              )}
            </div>

            {/* Suggested Pay Band */}
            <div className="flex flex-col justify-between space-y-3 md:border-l md:border-[var(--hairline)] md:pl-6">
              <div>
                <span className="text-xs text-[var(--ink-muted)]">
                  Suggested salary band ({rec.salary_band.currency}, annual)
                </span>
                {rec.salary_band.available ? (
                  <>
                    <p className="mt-1 text-base font-medium text-[var(--ink)] tabular-nums">
                      {formatMoney(rec.salary_band.p25, rec.salary_band.currency)} –{" "}
                      {formatMoney(rec.salary_band.p75, rec.salary_band.currency)}
                    </p>
                    <p className="mt-1 text-xs text-[var(--ink-secondary)] tabular-nums">
                      Median {formatMoney(rec.salary_band.median, rec.salary_band.currency)} ·{" "}
                      {rec.salary_band.comparable_count} comparable ads
                      {rec.salary_band.directional_only ? " (directional)" : ""}
                    </p>
                  </>
                ) : (
                  <>
                    <p className="mt-1 text-base font-medium text-[var(--ink-secondary)]">
                      No comparable pay band recommended
                    </p>
                    <p className="mt-1 text-xs text-[var(--ink-secondary)]">
                      {rec.salary_band.explanation}
                    </p>
                  </>
                )}
              </div>
              <button
                type="button"
                onClick={(e) => onInspectFact(rec.salary_band.evidence_key, e.currentTarget)}
                className="no-print inline-flex items-center gap-1 text-left text-xs font-medium text-[var(--accent)] hover:text-[var(--accent-hover)] transition-colors duration-150 cursor-pointer"
              >
                <span>Inspect pay evidence &amp; exclusions</span>
                <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
              </button>
            </div>

            {/* Skills to Lead With */}
            <div className="flex flex-col justify-between space-y-3 md:border-l md:border-[var(--hairline)] md:pl-6">
              <div>
                <span className="text-xs text-[var(--ink-muted)]">Top skills to emphasize</span>
                {rec.top_skills && rec.top_skills.length > 0 ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {rec.top_skills.map((sk) => (
                      <button
                        key={sk.canonical_skill}
                        type="button"
                        onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                        className="rounded-md bg-[var(--surface-subtle)] hover:bg-[var(--surface-hover)] px-2.5 py-1 text-xs text-[var(--ink)] tabular-nums transition-colors duration-150 cursor-pointer"
                      >
                        <span className="font-medium">{sk.canonical_skill}</span>{" "}
                        <span className="font-mono-code text-[var(--ink-muted)]">
                          {sk.posting_count}/{sk.eligible_denominator}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="mt-1 text-xs text-[var(--ink-secondary)]">
                    {rec.skills_gap_explanation || "No verified skills extracted."}
                  </p>
                )}
              </div>
              <p className="text-xs text-[var(--ink-muted)]">
                Snippet-derived lower bound · select any skill to inspect quotes
              </p>
            </div>
          </div>
        </section>

        {/* Signature Visual Moment 2: Joveo-style Ranked Skills Bar Table + Observed Employers */}
        <section className="grid grid-cols-1 lg:grid-cols-5 gap-8 pt-6 border-t border-[var(--hairline)]">
          {/* Ranked Skills — inspired by Joveo AI Analytics flat bar list */}
          <div className="lg:col-span-3 space-y-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-base font-medium text-[var(--ink)]">Ranked skills</h2>
              <span className="text-xs font-mono-code text-[var(--ink-muted)] tabular-nums">
                Text coverage {skills.analyzed_with_text_count}/{skills.relevant_count} (
                {formatPct(skills.text_coverage)})
              </span>
            </div>
            <p className="text-xs text-[var(--ink-secondary)]">{skills.snippet_lower_bound_note}</p>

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
                        className={`w-full text-left py-3 px-2 -mx-2 rounded-lg transition-colors duration-150 cursor-pointer ${
                          isSelected
                            ? "bg-[var(--accent-soft)]"
                            : "hover:bg-[var(--canvas)]"
                        }`}
                      >
                        <div className="flex items-baseline justify-between gap-3 text-sm">
                          <span className="font-medium text-[var(--ink)]">
                            {sk.canonical_skill}
                          </span>
                          <span className="flex items-baseline gap-3 text-xs tabular-nums shrink-0">
                            <span className={confidenceTextClasses(sk.confidence)}>
                              {sk.confidence}
                            </span>
                            <span className="font-mono-code text-[var(--ink)]">
                              {sk.posting_count}/{sk.eligible_denominator}
                            </span>
                            <span className="font-mono-code text-[var(--ink-muted)] w-10 text-right">
                              {formatWholePct(sk.share)}
                            </span>
                          </span>
                        </div>
                        <div className="mt-2 w-full h-1 bg-[#eaecf0] rounded-full overflow-hidden">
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

          {/* Compact Observed Employers — flat aligned list */}
          <div className="lg:col-span-2 space-y-3">
            <div className="flex items-baseline justify-between gap-2">
              <h2 className="text-base font-medium text-[var(--ink)]">Top observed employers</h2>
              <span className="text-xs font-mono-code text-[var(--ink-muted)] tabular-nums">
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
                        className={`w-full py-3 px-2 -mx-2 rounded-lg flex items-center justify-between gap-3 text-left transition-colors duration-150 cursor-pointer ${
                          isSelected ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--canvas)]"
                        }`}
                      >
                        <span className="text-sm text-[var(--ink)] truncate">
                          {emp.employer_name}
                        </span>
                        <span className="text-xs font-mono-code text-[var(--ink-secondary)] tabular-nums shrink-0">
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
              <p className="text-xs text-[var(--ink-muted)] tabular-nums">
                Employer name missing on {demand.missing_employer_count} of {demand.relevant_count}{" "}
                relevant ads.
              </p>
            )}
          </div>
        </section>

        {/* Traceable Findings — flat hairline-divided list (no stacked card clutter or badge boxes) */}
        <section
          aria-labelledby="insights-heading"
          className="space-y-4 pt-6 border-t border-[var(--hairline)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="insights-heading" className="text-base font-medium text-[var(--ink)]">
              Traceable findings
            </h2>
            <button
              type="button"
              onClick={(e) => onOpenAllEvidence(e.currentTarget)}
              className="no-print inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)] hover:text-[var(--accent-hover)] transition-colors duration-150 cursor-pointer"
            >
              <span>
                Browse all evidence &amp; exclusions ({rn.unique_candidates} unique candidates)
              </span>
              <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
            </button>
          </div>

          <div className="divide-y divide-[var(--hairline)] border-t border-[var(--hairline)]">
            {brief.insights.map((ins) => {
              const isSelected = selectedFactId === ins.evidence_key;
              return (
                <div
                  key={ins.insight_id}
                  className={`py-4 flex flex-col sm:flex-row sm:items-start justify-between gap-4 transition-colors duration-150 ${
                    isSelected ? "bg-[var(--accent-soft)]/50 -mx-3 px-3 rounded-lg" : ""
                  }`}
                >
                  <div className="space-y-1.5 min-w-0">
                    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                      <h3 className="text-sm font-medium text-[var(--ink)]">{ins.title}</h3>
                      <span className={`text-xs ${confidenceTextClasses(ins.confidence)}`}>
                        {ins.confidence} confidence
                      </span>
                      <span className="text-xs text-[var(--ink-muted)] tabular-nums">
                        <span className="font-mono-code">
                          {ins.support_count}/{ins.denominator}
                        </span>{" "}
                        {ins.support_label}
                      </span>
                    </div>
                    <p className="text-sm text-[var(--ink-secondary)] leading-6">{ins.finding}</p>
                    {ins.caveat && (
                      <p className="text-xs text-[var(--ink-muted)] leading-5">{ins.caveat}</p>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={(e) => onInspectFact(ins.evidence_key, e.currentTarget)}
                    className="no-print shrink-0 inline-flex items-center gap-1 h-8 rounded-lg px-2.5 text-xs font-medium text-[var(--accent)] hover:bg-[var(--accent-soft)] transition-colors duration-150 cursor-pointer"
                  >
                    <span>View evidence</span>
                    <ArrowRight className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                  </button>
                </div>
              );
            })}
          </div>
        </section>

        {/* Client Draft Job Ad Comparator */}
        <DraftJDComparator
          runId={run.run_id}
          revisionNumber={selectedRevision}
          brief={brief}
          onInspectFact={onInspectFact}
        />

        {/* LangGraph Execution Trace & Independent Pre-Export Integrity Audit */}
        <ExecutionTracePanel
          runId={run.run_id}
          revisionNumber={selectedRevision}
          brief={brief}
        />

        {/* Run Notes, Q&A, Reconciliation, Assumptions & Attribution */}
        <section
          aria-labelledby="run-notes-heading"
          className="space-y-5 pt-6 border-t border-[var(--hairline)] text-xs text-[var(--ink-secondary)]"
        >
          <h2 id="run-notes-heading" className="text-base font-medium text-[var(--ink)]">
            Run notes, reconciliation &amp; caveats
          </h2>

          <dl className="grid grid-cols-2 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--hairline)] rounded-xl bg-[var(--canvas)] py-3 tabular-nums">
            <div className="px-4 py-1">
              <dt className="text-[var(--ink-muted)]">Raw rows fetched</dt>
              <dd className="mt-1 text-sm font-mono-code font-medium text-[var(--ink)]">
                {rn.raw_rows_fetched}
              </dd>
            </div>
            <div className="px-4 py-1">
              <dt className="text-[var(--ink-muted)]">Duplicates collapsed</dt>
              <dd className="mt-1 text-sm font-mono-code font-medium text-[var(--ink)]">
                {rn.duplicate_rows_collapsed}
              </dd>
            </div>
            <div className="px-4 py-1">
              <dt className="text-[var(--ink-muted)]">Confirmed relevant</dt>
              <dd className="mt-1 text-sm font-mono-code font-medium text-[var(--positive-ink)]">
                {rn.relevant_count}
              </dd>
            </div>
            <div className="px-4 py-1">
              <dt className="text-[var(--ink-muted)]">Excluded / Uncertain</dt>
              <dd className="mt-1 text-sm font-mono-code font-medium text-[var(--ink)]">
                {rn.excluded_count} / {rn.uncertain_count}
              </dd>
            </div>
          </dl>

          {rn.qa_history && rn.qa_history.length > 0 && (
            <div className="space-y-2">
              <h3 className="font-medium text-[var(--ink)]">Clarification Q&amp;A</h3>
              <ul className="space-y-2 divide-y divide-[var(--hairline)]">
                {rn.qa_history.map((item, i) => (
                  <li key={i} className="pt-2 first:pt-0">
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
            <div className="space-y-1.5">
              <h3 className="font-medium text-[var(--ink)]">
                Bounded search expansions ({rn.expansion_count}/2)
              </h3>
              <ul className="list-disc pl-4 space-y-1">
                {rn.expansions_performed.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.approved_plan_edits && rn.approved_plan_edits.length > 0 && (
            <div className="space-y-1.5">
              <h3 className="font-medium text-[var(--ink)]">Approved plan edits</h3>
              <ul className="list-disc pl-4 space-y-1">
                {rn.approved_plan_edits.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.assumptions && rn.assumptions.length > 0 && (
            <div className="space-y-1.5">
              <h3 className="font-medium text-[var(--ink)]">Assumptions</h3>
              <ul className="list-disc pl-4 space-y-1">
                {rn.assumptions.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.warnings && rn.warnings.length > 0 && (
            <div className="space-y-1.5">
              <h3 className="font-medium text-[var(--warn-ink)]">Caveats &amp; quality notes</h3>
              <ul className="list-disc pl-4 space-y-1 text-[var(--ink-secondary)]">
                {rn.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {rn.analyst_notes && rn.analyst_notes.length > 0 && (
            <div className="rounded-xl bg-[var(--canvas)] p-4 space-y-1.5">
              <h3 className="font-medium text-[var(--ink)]">
                Analyst review notes (separate from provider facts)
              </h3>
              <ul className="list-disc pl-4 space-y-1">
                {rn.analyst_notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </div>
          )}

          <footer className="pt-4 border-t border-[var(--hairline)] flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--ink-muted)]">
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
