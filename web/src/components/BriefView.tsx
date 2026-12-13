"use client";

import {
  AlertTriangle,
  Building2,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileDown,
  FileText,
  Plus,
  Search,
} from "lucide-react";
import { useState } from "react";
import { DraftJDComparator } from "@/components/DraftJDComparator";
import { ExecutionTracePanel } from "@/components/ExecutionTracePanel";
import { scoutApi } from "@/lib/api-client";
import type { MarketBrief, RevisionSummary, RunDetailResponse } from "@/lib/api-types";
import {
  confidenceBadgeClasses,
  formatDateTime,
  formatMoney,
  formatMoneyExact,
  formatPct,
  outlookBadgeClasses,
} from "@/lib/format";

interface BriefViewProps {
  run: RunDetailResponse;
  brief: MarketBrief;
  selectedRevision: number;
  selectedFactId: string | null;
  onSelectRevision: (rev: number) => void;
  onInspectFact: (factId: string, triggerEl?: HTMLElement | null) => void;
  onOpenAllEvidence: (triggerEl?: HTMLElement | null) => void;
  onOpenExportModal: () => void;
  onApproveRevision: () => void;
  onNewSearch: () => void;
  approving: boolean;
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
    try {
      const md = await scoutApi.fetchExportText(
        run.run_id,
        selectedRevision,
        "assessment_full",
        "markdown"
      );
      await navigator.clipboard.writeText(md);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback: copy executive summary text
      await navigator.clipboard.writeText(brief.summary);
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

  const paySpan = hasPayChart ? Math.max((comp.max_value as number) - (comp.min_value as number), 1) : 1;
  const pctPos = (v: number) =>
    Math.min(100, Math.max(0, ((v - (comp.min_value as number)) / paySpan) * 100));

  return (
    <article
      aria-labelledby="brief-title"
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8 space-y-8"
    >
      {/* Top Action & Revision Bar */}
      <div className="no-print flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-200">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
              brief.metadata.mode === "live_research"
                ? "bg-emerald-50 text-emerald-900 border-emerald-300"
                : "bg-indigo-50 text-indigo-950 border-indigo-200"
            }`}
          >
            {brief.metadata.mode === "live_research" ? "Live Research" : "Offline Demo"}
          </span>

          {revisions.length > 0 && (
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600">
              <span className="font-medium">Revision:</span>
              <select
                aria-label="Select brief revision"
                value={selectedRevision}
                onChange={(e) => onSelectRevision(Number(e.target.value))}
                className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-[#0F1D3A]"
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
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-300 px-2.5 py-0.5 text-xs font-semibold text-emerald-900">
              <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
              Approved
            </span>
          ) : (
            <button
              type="button"
              disabled={approving || brief.metadata.evidence_expired}
              onClick={onApproveRevision}
              className="inline-flex items-center gap-1 rounded-full border border-indigo-300 bg-indigo-50 hover:bg-indigo-100 px-2.5 py-0.5 text-xs font-semibold text-[#3730A3] disabled:opacity-50 cursor-pointer"
            >
              <Check className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{approving ? "Approving..." : `Approve v${selectedRevision}`}</span>
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleCopyBrief}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-[#0F1D3A] hover:bg-slate-50 cursor-pointer"
          >
            {copied ? (
              <Check className="w-3.5 h-3.5 text-emerald-700" aria-hidden="true" />
            ) : (
              <Copy className="w-3.5 h-3.5" aria-hidden="true" />
            )}
            <span>{copied ? "Copied" : "Copy brief"}</span>
          </button>

          <a
            href={scoutApi.exportUrl(run.run_id, selectedRevision, "assessment_full", "markdown")}
            download
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-[#0F1D3A] hover:bg-slate-50"
          >
            <FileText className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Download Markdown</span>
          </a>

          <a
            href={scoutApi.exportUrl(run.run_id, selectedRevision, "assessment_full", "json")}
            download
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-[#0F1D3A] hover:bg-slate-50"
          >
            <Download className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Download JSON</span>
          </a>

          <button
            type="button"
            onClick={onOpenExportModal}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
          >
            <FileDown className="w-3.5 h-3.5" aria-hidden="true" />
            <span>PDF &amp; Client Handoff</span>
          </button>

          <button
            type="button"
            onClick={onNewSearch}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />
            <span>New search</span>
          </button>
        </div>
      </div>

      {/* Revision Diff Banner (when viewing a corrected revision v2+) */}
      {activeRevMeta && activeRevMeta.diff_summary && activeRevMeta.diff_summary.length > 0 && (
        <div className="rounded-lg border border-indigo-200 bg-indigo-50/70 p-4 text-xs text-indigo-950">
          <p className="font-semibold mb-1">
            Changes in revision v{activeRevMeta.revision_number} (from v
            {activeRevMeta.parent_revision_number})
          </p>
          <ul className="list-disc pl-4 space-y-0.5">
            {activeRevMeta.diff_summary.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Brief Header: Role, Place, Source, Data Window, Collection Time */}
      <header className="space-y-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-[#3730A3]">
          Talent Market Brief · {brief.scope.source_name}
        </p>
        <h1 id="brief-title" className="text-2xl sm:text-3xl font-bold text-[#0F1D3A] tracking-tight">
          {brief.scope.effective_role} — {brief.scope.normalized_location}
        </h1>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
          <span>
            Original request: <strong className="text-[#0F1D3A]">{brief.scope.original_request}</strong>
          </span>
          {brief.scope.requested_location.toLowerCase() !==
            brief.scope.normalized_location.toLowerCase() && (
            <span>
              Location normalized: {brief.scope.requested_location} →{" "}
              <strong className="text-[#0F1D3A]">{brief.scope.normalized_location}</strong>
            </span>
          )}
          <span>
            Window: <strong className="text-[#0F1D3A]">Last {brief.scope.lookback_days_effective} days</strong>
          </span>
          <span>
            Currency: <strong className="text-[#0F1D3A]">{brief.scope.currency}</strong> (
            {brief.scope.currency_source.replace(/_/g, " ")})
          </span>
          <span>
            Collected: <strong className="text-[#0F1D3A]">{formatDateTime(brief.scope.collected_at_utc)}</strong>
          </span>
        </div>
      </header>

      {/* Partial data or Insufficient Evidence warning banner */}
      {brief.status !== "completed" && (
        <div
          role="status"
          className="rounded-lg border border-amber-300 bg-amber-50 p-4 flex items-start gap-3 text-sm text-amber-950"
        >
          <AlertTriangle className="w-5 h-5 text-amber-700 shrink-0 mt-0.5" aria-hidden="true" />
          <div>
            <p className="font-semibold">
              {brief.status === "insufficient_evidence"
                ? "Insufficient evidence: zero relevant postings observed"
                : "Partial search results"}
            </p>
            <p className="text-xs mt-0.5">
              {brief.status === "insufficient_evidence"
                ? "Pay and skill recommendations are withheld and client handoff is blocked until market evidence is available."
                : "One or more pages failed or rows remained unprocessed. High confidence is capped at Medium."}
            </p>
          </div>
        </div>
      )}

      {/* Executive Summary + Hiring Outlook */}
      <section aria-labelledby="summary-heading" className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 space-y-2">
          <h2 id="summary-heading" className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Executive summary
          </h2>
          <p className="text-base text-[#0F1D3A] leading-relaxed">{brief.summary}</p>
        </div>

        <div
          className={`rounded-xl border p-4 flex flex-col justify-between ${outlookBadgeClasses(
            brief.hiring_outlook.label
          )}`}
        >
          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider opacity-80">
                Hiring outlook
              </span>
              <span className="text-xs font-semibold">
                {brief.hiring_outlook.confidence} confidence
              </span>
            </div>
            <p className="mt-1 text-xl font-bold">{brief.hiring_outlook.label}</p>
            <p className="mt-1.5 text-xs leading-relaxed">{brief.hiring_outlook.reason}</p>
          </div>
          <button
            type="button"
            onClick={(e) => onInspectFact("outlook.activity_basis", e.currentTarget)}
            className="no-print mt-3 text-left text-xs font-semibold underline underline-offset-2 cursor-pointer"
          >
            Inspect trailing-30d basis
          </button>
        </div>
      </section>

      {/* Recommendations Trio: Title, Pay Band, Top Skills */}
      <section aria-labelledby="rec-heading" className="space-y-3">
        <h2 id="rec-heading" className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Recommended campaign positioning
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {/* Recommended Title */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 flex flex-col justify-between">
            <div>
              <span className="text-xs font-semibold text-slate-500">Recommended job title</span>
              <p className="mt-1 text-lg font-bold text-[#0F1D3A]">
                {rec.recommended_title || "Unavailable"}
              </p>
              <p className="mt-1 text-xs text-slate-600">{rec.title_rationale}</p>
            </div>
            {rec.title_evidence_key && (
              <button
                type="button"
                onClick={(e) => onInspectFact(rec.title_evidence_key!, e.currentTarget)}
                className="no-print mt-3 text-left text-xs font-semibold text-[#3730A3] hover:underline cursor-pointer"
              >
                View supporting titles
              </button>
            )}
          </div>

          {/* Suggested Pay Band */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 flex flex-col justify-between">
            <div>
              <span className="text-xs font-semibold text-slate-500">
                Suggested salary band ({rec.salary_band.currency}, annual)
              </span>
              {rec.salary_band.available ? (
                <>
                  <p className="mt-1 text-lg font-bold text-[#0F1D3A] tabular-nums">
                    {formatMoney(rec.salary_band.p25, rec.salary_band.currency)} –{" "}
                    {formatMoney(rec.salary_band.p75, rec.salary_band.currency)}
                  </p>
                  <p className="mt-1 text-xs text-slate-600 tabular-nums">
                    Median {formatMoney(rec.salary_band.median, rec.salary_band.currency)} ·{" "}
                    {rec.salary_band.comparable_count} comparable ads
                    {rec.salary_band.directional_only ? " (directional)" : ""}
                  </p>
                </>
              ) : (
                <>
                  <p className="mt-1 text-base font-bold text-slate-700">
                    No comparable pay band recommended
                  </p>
                  <p className="mt-1 text-xs text-slate-600">{rec.salary_band.explanation}</p>
                </>
              )}
            </div>
            <button
              type="button"
              onClick={(e) => onInspectFact(rec.salary_band.evidence_key, e.currentTarget)}
              className="no-print mt-3 text-left text-xs font-semibold text-[#3730A3] hover:underline cursor-pointer"
            >
              Inspect pay evidence &amp; exclusions
            </button>
          </div>

          {/* Skills to Lead With */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 flex flex-col justify-between">
            <div>
              <span className="text-xs font-semibold text-slate-500">Top skills to emphasize</span>
              {rec.top_skills && rec.top_skills.length > 0 ? (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {rec.top_skills.map((sk) => (
                    <button
                      key={sk.canonical_skill}
                      type="button"
                      onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                      className="rounded-full border border-indigo-200 bg-white hover:bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-[#0F1D3A] tabular-nums cursor-pointer"
                    >
                      {sk.canonical_skill} ({sk.posting_count}/{sk.eligible_denominator})
                    </button>
                  ))}
                </div>
              ) : (
                <p className="mt-1 text-xs text-slate-600">
                  {rec.skills_gap_explanation || "No verified skills extracted."}
                </p>
              )}
            </div>
            <p className="mt-3 text-[11px] text-slate-500">
              Snippet-derived lower bound · click any skill to inspect quotes.
            </p>
          </div>
        </div>
      </section>

      {/* Evidence Grid: Demand, Compensation & Skills */}
      <section aria-labelledby="comp-section-heading" className="space-y-4 pt-2 border-t border-slate-200">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="comp-section-heading" className="text-lg font-bold text-[#0F1D3A]">
            Compensation evidence ({comp.currency}, annual)
          </h2>
          <button
            type="button"
            onClick={(e) => onInspectFact("compensation.median_and_band", e.currentTarget)}
            className={`no-print inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold cursor-pointer ${
              selectedFactId === "compensation.median_and_band"
                ? "bg-[#3730A3] text-white border-[#3730A3]"
                : "border-indigo-300 text-[#3730A3] hover:bg-indigo-50"
            }`}
          >
            <Search className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Inspect median &amp; exclusions</span>
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <button
            type="button"
            onClick={(e) => onInspectFact("compensation.median_and_band", e.currentTarget)}
            className="text-left rounded-xl border border-slate-200 hover:border-[#3730A3] p-4 transition-colors cursor-pointer"
          >
            <span className="text-xs font-medium text-slate-600">Comparable pay median</span>
            <p className="mt-1 text-2xl font-bold text-[#0F1D3A] tabular-nums">
              {comp.comparable_count > 0
                ? formatMoney(comp.median, comp.currency)
                : "No comparable pay disclosed"}
            </p>
            <span className="text-xs text-slate-500 tabular-nums">
              {comp.comparable_count} of {comp.relevant_count} ads ({formatPct(comp.comparable_coverage)})
            </span>
          </button>

          <button
            type="button"
            onClick={(e) => onInspectFact("compensation.disclosure_rate", e.currentTarget)}
            className="text-left rounded-xl border border-slate-200 hover:border-[#3730A3] p-4 transition-colors cursor-pointer"
          >
            <span className="text-xs font-medium text-slate-600">Explicit pay disclosure</span>
            <p className="mt-1 text-2xl font-bold text-[#0F1D3A] tabular-nums">
              {comp.relevant_count > 0 ? formatPct(comp.disclosure_rate) : "Unavailable"}
            </p>
            <span className="text-xs text-slate-500 tabular-nums">
              {comp.disclosed_count} of {comp.relevant_count} postings · {comp.predicted_excluded_count} predicted excluded
            </span>
          </button>

          <button
            type="button"
            onClick={(e) => onInspectFact("demand.relevant_volume", e.currentTarget)}
            className="text-left rounded-xl border border-slate-200 hover:border-[#3730A3] p-4 transition-colors cursor-pointer"
          >
            <span className="text-xs font-medium text-slate-600">Observed relevant demand</span>
            <p className="mt-1 text-2xl font-bold text-[#0F1D3A] tabular-nums">
              {demand.relevant_count} ads
            </p>
            <span className="text-xs text-slate-500 tabular-nums">
              {demand.posted_last_7_days} in 7d · {demand.posted_last_30_days} in 30d · {demand.distinct_known_employers} employers
            </span>
          </button>
        </div>

        {/* Single horizontal pay range visualization with median tick + text equivalent */}
        {hasPayChart ? (
          <div className="rounded-xl border border-slate-200 p-5 bg-slate-50/40">
            <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
              <span className="text-xs font-semibold text-[#0F1D3A]">
                Middle 50% (P25–P75) and Median across {comp.comparable_count} comparable postings
              </span>
              {comp.descriptive_only && (
                <span className="text-xs font-medium text-amber-900 bg-amber-50 border border-amber-300 rounded px-2 py-0.5">
                  Descriptive only (1–4 observations; band withheld)
                </span>
              )}
            </div>

            <div
              role="img"
              aria-label={`Annual ${comp.currency} pay distribution across ${comp.comparable_count} comparable postings: minimum ${formatMoneyExact(comp.min_value, comp.currency)}, 25th percentile ${formatMoneyExact(comp.p25, comp.currency)}, median ${formatMoneyExact(comp.median, comp.currency)}, 75th percentile ${formatMoneyExact(comp.p75, comp.currency)}, maximum ${formatMoneyExact(comp.max_value, comp.currency)}.`}
              className="relative h-12 flex items-center"
            >
              {/* Full min-max baseline */}
              <div className="w-full h-1.5 bg-slate-200 rounded-full relative">
                {/* P25–P75 middle 50% band */}
                <div
                  className="absolute top-1/2 -translate-y-1/2 h-4 rounded bg-[#3730A3]"
                  style={{
                    left: `${pctPos(comp.p25 as number)}%`,
                    width: `${Math.max(pctPos(comp.p75 as number) - pctPos(comp.p25 as number), 2)}%`,
                  }}
                />
                {/* Median tick */}
                <div
                  className="absolute top-1/2 -translate-y-1/2 w-1 h-7 bg-[#0F1D3A] rounded-full ring-2 ring-white"
                  style={{ left: `${pctPos(comp.median as number)}%` }}
                />
              </div>
            </div>

            {/* Text equivalent table */}
            <dl className="mt-2 grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs tabular-nums">
              <div>
                <dt className="text-slate-500">Min</dt>
                <dd className="font-semibold text-[#0F1D3A]">
                  {formatMoney(comp.min_value, comp.currency)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">P25</dt>
                <dd className="font-semibold text-[#3730A3]">
                  {formatMoney(comp.p25, comp.currency)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Median</dt>
                <dd className="font-bold text-[#0F1D3A]">
                  {formatMoney(comp.median, comp.currency)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">P75</dt>
                <dd className="font-semibold text-[#3730A3]">
                  {formatMoney(comp.p75, comp.currency)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Max</dt>
                <dd className="font-semibold text-[#0F1D3A]">
                  {formatMoney(comp.max_value, comp.currency)}
                </dd>
              </div>
            </dl>

            {comp.annualization_notes && comp.annualization_notes.length > 0 && (
              <p className="mt-3 text-xs text-slate-600">
                Normalization: {comp.annualization_notes.join(" ")}
              </p>
            )}
          </div>
        ) : (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
            <strong>No comparable pay disclosed.</strong>{" "}
            {comp.predicted_excluded_count > 0 &&
              `${comp.predicted_excluded_count} provider-predicted salary estimates were excluded because they are not employer-disclosed.`}
          </div>
        )}
      </section>

      {/* Skills + Employers side by side */}
      <section className="grid grid-cols-1 lg:grid-cols-5 gap-6 pt-2 border-t border-slate-200">
        {/* Ranked Skill Bars */}
        <div className="lg:col-span-3 space-y-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-lg font-bold text-[#0F1D3A]">Ranked skills</h2>
            <span className="text-xs text-slate-600 tabular-nums">
              Text coverage: {skills.analyzed_with_text_count}/{skills.relevant_count} (
              {formatPct(skills.text_coverage)})
            </span>
          </div>
          <p className="text-xs text-slate-600">{skills.snippet_lower_bound_note}</p>

          {skills.ranked_skills && skills.ranked_skills.length > 0 ? (
            <ul className="space-y-2.5">
              {skills.ranked_skills.slice(0, 10).map((sk) => {
                const isSelected = selectedFactId === sk.evidence_key;
                return (
                  <li key={sk.canonical_skill}>
                    <button
                      type="button"
                      onClick={(e) => onInspectFact(sk.evidence_key, e.currentTarget)}
                      className={`w-full text-left rounded-lg border p-2.5 transition-colors cursor-pointer ${
                        isSelected
                          ? "border-[#3730A3] bg-indigo-50/70"
                          : "border-slate-200 hover:border-indigo-300"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 text-sm">
                        <span className="font-semibold text-[#0F1D3A]">{sk.canonical_skill}</span>
                        <span className="flex items-center gap-2 text-xs tabular-nums">
                          <span className="font-semibold text-[#0F1D3A]">
                            {sk.posting_count}/{sk.eligible_denominator} ({Math.round(sk.share * 100)}%)
                          </span>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${confidenceBadgeClasses(
                              sk.confidence
                            )}`}
                          >
                            {sk.confidence}
                          </span>
                        </span>
                      </div>
                      <div className="mt-1.5 w-full h-2 bg-slate-100 rounded-full overflow-hidden">
                        <div
                          className="h-full bg-[#3730A3] rounded-full"
                          style={{ width: `${Math.max(4, Math.round(sk.share * 100))}%` }}
                        />
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-sm text-slate-600 rounded-lg border border-slate-200 p-4">
              No canonical skills were verified in titles or snippets.
            </p>
          )}
        </div>

        {/* Compact Active Employers */}
        <div className="lg:col-span-2 space-y-3">
          <div className="flex items-baseline justify-between gap-2">
            <h2 className="text-lg font-bold text-[#0F1D3A]">Top observed employers</h2>
            <span className="text-xs text-slate-600 tabular-nums">
              {demand.distinct_known_employers} known
            </span>
          </div>

          {demand.top_employers && demand.top_employers.length > 0 ? (
            <ul className="divide-y divide-slate-200 border border-slate-200 rounded-xl overflow-hidden">
              {demand.top_employers.map((emp) => (
                <li key={emp.employer_name}>
                  <button
                    type="button"
                    onClick={(e) => onInspectFact(emp.evidence_key, e.currentTarget)}
                    className="w-full px-4 py-3 flex items-center justify-between gap-2 hover:bg-slate-50 text-left cursor-pointer"
                  >
                    <span className="inline-flex items-center gap-2 text-sm font-medium text-[#0F1D3A]">
                      <Building2 className="w-4 h-4 text-slate-400 shrink-0" aria-hidden="true" />
                      <span>{emp.employer_name}</span>
                    </span>
                    <span className="text-xs font-semibold text-slate-700 tabular-nums">
                      {emp.posting_count} ads ({Math.round(emp.share_of_relevant * 100)}%)
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-slate-600 rounded-lg border border-slate-200 p-4">
              No named employers observed.
            </p>
          )}

          {demand.missing_employer_count > 0 && (
            <p className="text-xs text-slate-600 tabular-nums">
              Employer name missing on {demand.missing_employer_count} of {demand.relevant_count}{" "}
              relevant ads.
            </p>
          )}
        </div>
      </section>

      {/* Detailed Insights Cards */}
      <section aria-labelledby="insights-heading" className="space-y-3 pt-2 border-t border-slate-200">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="insights-heading" className="text-lg font-bold text-[#0F1D3A]">
            Traceable findings
          </h2>
          <button
            type="button"
            onClick={(e) => onOpenAllEvidence(e.currentTarget)}
            className="no-print text-xs font-semibold text-[#3730A3] hover:underline cursor-pointer"
          >
            Browse all evidence &amp; exclusions ({rn.unique_candidates} unique candidates)
          </button>
        </div>

        <div className="space-y-3">
          {brief.insights.map((ins) => (
            <div
              key={ins.insight_id}
              className="rounded-xl border border-slate-200 p-4 flex flex-col sm:flex-row sm:items-start justify-between gap-3"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-bold text-[#0F1D3A]">{ins.title}</h3>
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${confidenceBadgeClasses(
                      ins.confidence
                    )}`}
                  >
                    {ins.confidence} confidence
                  </span>
                  <span className="text-xs text-slate-500 tabular-nums">
                    {ins.support_count}/{ins.denominator} {ins.support_label}
                  </span>
                </div>
                <p className="text-sm text-slate-800">{ins.finding}</p>
                {ins.caveat && <p className="text-xs text-slate-600 italic">{ins.caveat}</p>}
              </div>

              <button
                type="button"
                onClick={(e) => onInspectFact(ins.evidence_key, e.currentTarget)}
                className="no-print shrink-0 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 px-3 py-1.5 text-xs font-semibold text-[#3730A3] cursor-pointer"
              >
                View evidence
              </button>
            </div>
          ))}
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
      <section aria-labelledby="run-notes-heading" className="space-y-4 pt-4 border-t border-slate-200 text-xs text-slate-700">
        <h2 id="run-notes-heading" className="text-base font-bold text-[#0F1D3A]">
          Run notes, reconciliation &amp; caveats
        </h2>

        <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3 rounded-lg bg-slate-50 border border-slate-200 p-4 tabular-nums">
          <div>
            <dt className="text-slate-500">Raw rows fetched</dt>
            <dd className="text-sm font-bold text-[#0F1D3A]">{rn.raw_rows_fetched}</dd>
          </div>
          <div>
            <dt className="text-slate-500">Duplicates collapsed</dt>
            <dd className="text-sm font-bold text-[#0F1D3A]">{rn.duplicate_rows_collapsed}</dd>
          </div>
          <div>
            <dt className="text-slate-500">Confirmed relevant</dt>
            <dd className="text-sm font-bold text-emerald-900">{rn.relevant_count}</dd>
          </div>
          <div>
            <dt className="text-slate-500">Excluded / Uncertain</dt>
            <dd className="text-sm font-bold text-slate-700">
              {rn.excluded_count} / {rn.uncertain_count}
            </dd>
          </div>
        </dl>

        {rn.qa_history && rn.qa_history.length > 0 && (
          <div>
            <h3 className="font-semibold text-[#0F1D3A] mb-1.5">Clarification Q&amp;A</h3>
            <ul className="space-y-1.5 border-l-2 border-indigo-200 pl-3">
              {rn.qa_history.map((item, i) => (
                <li key={i}>
                  <span className="font-medium text-[#0F1D3A]">Q: {String(item.prompt || "")}</span>
                  <span className="block text-slate-700">A: {String(item.answer || "")}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {rn.expansions_performed && rn.expansions_performed.length > 0 && (
          <div>
            <h3 className="font-semibold text-[#0F1D3A] mb-1">Bounded search expansions ({rn.expansion_count}/2)</h3>
            <ul className="list-disc pl-4 space-y-0.5">
              {rn.expansions_performed.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          </div>
        )}

        {rn.approved_plan_edits && rn.approved_plan_edits.length > 0 && (
          <div>
            <h3 className="font-semibold text-[#0F1D3A] mb-1">Approved plan edits</h3>
            <ul className="list-disc pl-4 space-y-0.5">
              {rn.approved_plan_edits.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          </div>
        )}

        {rn.assumptions && rn.assumptions.length > 0 && (
          <div>
            <h3 className="font-semibold text-[#0F1D3A] mb-1">Assumptions</h3>
            <ul className="list-disc pl-4 space-y-0.5">
              {rn.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </div>
        )}

        {rn.warnings && rn.warnings.length > 0 && (
          <div>
            <h3 className="font-semibold text-amber-900 mb-1">Caveats &amp; quality notes</h3>
            <ul className="list-disc pl-4 space-y-0.5 text-amber-950">
              {rn.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        {rn.analyst_notes && rn.analyst_notes.length > 0 && (
          <div className="rounded-lg border border-indigo-200 bg-indigo-50/40 p-3">
            <h3 className="font-semibold text-[#3730A3] mb-1">
              Analyst review notes (separate from provider facts)
            </h3>
            <ul className="list-disc pl-4 space-y-0.5">
              {rn.analyst_notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          </div>
        )}

        <footer className="pt-3 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
          <span>
            {brief.metadata.provider_attribution}{" "}
            <a
              href={brief.metadata.provider_attribution_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-0.5 underline hover:text-[#3730A3]"
            >
              <span>Attribution</span>
              <ExternalLink className="w-3 h-3" aria-hidden="true" />
            </a>
          </span>
          <span className="font-mono-code">
            Method {brief.metadata.method_version} · Rev v{brief.metadata.revision_number} ·{" "}
            {brief.metadata.provenance_fingerprint.slice(0, 12)}
          </span>
        </footer>
      </section>
    </article>
  );
}
