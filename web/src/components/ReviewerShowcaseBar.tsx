"use client";

import { ArrowRight, Download, PlayCircle, Plus } from "lucide-react";
import { scoutApi } from "@/lib/api-client";
import type {
  LiveSampleSummary,
  ReviewerInviteBudgetSummary,
  RunSummaryResponse,
} from "@/lib/api-types";
import { formatDateTime, formatShortDate } from "@/lib/format";

interface ReviewerShowcaseBarProps {
  samples: LiveSampleSummary[];
  selectedSampleId: string | null;
  loadingSample: boolean;
  reviewerInvite: ReviewerInviteBudgetSummary | null;
  pausedRun: RunSummaryResponse | null;
  onSelectSample: (sampleId: string) => void;
  onStartFeaturedRun: () => void;
  onStartCustomRun: () => void;
  onResumePausedRun: (runId: string) => void;
}

export function ReviewerShowcaseBar({
  samples,
  selectedSampleId,
  loadingSample,
  reviewerInvite,
  pausedRun,
  onSelectSample,
  onStartFeaturedRun,
  onStartCustomRun,
  onResumePausedRun,
}: ReviewerShowcaseBarProps) {
  const activeSample = samples.find((s) => s.sample_id === selectedSampleId) ?? samples[0] ?? null;

  return (
    <section
      aria-labelledby="reviewer-welcome-heading"
      className="no-print mb-6 rounded-2xl border border-[var(--hairline)] bg-[var(--surface)] shadow-[var(--shadow-sheet)] p-5 sm:p-6 space-y-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl space-y-1.5">
          <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--ink-muted)]">
            <span className="inline-flex items-center gap-1.5 font-medium text-[var(--positive-ink)]">
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--positive-ink)]" aria-hidden="true" />
              <span>Live reviewer workspace</span>
            </span>
            {reviewerInvite && (
              <>
                <span aria-hidden="true">·</span>
                <span className="tabular-nums">
                  {reviewerInvite.remaining_live_runs} of {reviewerInvite.max_live_runs} shared
                  live runs remaining
                </span>
                <span aria-hidden="true">·</span>
                <span>Expires {formatDateTime(reviewerInvite.expires_at_utc)}</span>
              </>
            )}
          </div>
          <h1
            id="reviewer-welcome-heading"
            className="text-xl sm:text-2xl font-medium text-[var(--ink)] tracking-[-0.02em] leading-snug"
          >
            Completed live market brief ready to inspect
          </h1>
          <p className="text-sm text-[var(--ink-secondary)] leading-6">
            Explore real jobs API evidence below (click any metric to inspect postings and
            exclusions), or start a fresh Live Research run to test the LangGraph clarification
            pause, same-thread resume, and live search directly.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          <button
            type="button"
            data-testid="reviewer-try-engineer-texas"
            onClick={onStartFeaturedRun}
            className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white font-medium text-sm px-4 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            <span>Try “Engineer, Texas” live</span>
            <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
          </button>
          <button
            type="button"
            data-testid="reviewer-custom-live-run"
            onClick={onStartCustomRun}
            className="inline-flex items-center gap-1.5 h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] text-[var(--ink)] font-medium text-sm px-3.5 transition-colors duration-150 cursor-pointer"
          >
            <Plus className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Custom live search</span>
          </button>
        </div>
      </div>

      {pausedRun && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 px-4 py-2.5 text-xs">
          <span className="text-[var(--ink)]">
            You have an in-progress research session:{" "}
            <strong className="font-medium">{pausedRun.title}</strong> ({pausedRun.status.replace(/_/g, " ")}).
          </span>
          <button
            type="button"
            onClick={() => onResumePausedRun(pausedRun.run_id)}
            className="inline-flex items-center gap-1.5 font-medium text-[var(--accent)] hover:underline cursor-pointer"
          >
            <PlayCircle className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>Resume your session</span>
          </button>
        </div>
      )}

      {samples.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-[var(--hairline)]">
          <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Supplied live sample briefs">
            <span className="text-xs font-medium text-[var(--ink-muted)] mr-1">
              Supplied live briefs:
            </span>
            {samples.map((s) => {
              const selected = activeSample?.sample_id === s.sample_id;
              return (
                <button
                  key={s.sample_id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  disabled={loadingSample}
                  onClick={() => onSelectSample(s.sample_id)}
                  className={`inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs transition-colors duration-150 cursor-pointer ${
                    selected
                      ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--ink)] font-medium"
                      : "border-[var(--hairline)] bg-[var(--canvas)] text-[var(--ink-secondary)] hover:border-[var(--border)] hover:text-[var(--ink)]"
                  }`}
                >
                  <span>{s.request_text}</span>
                  <span className="text-[11px] text-[var(--ink-muted)] tabular-nums">
                    {s.source_name.replace(" Jobs API", "")} · {formatShortDate(s.collected_at_utc)}
                  </span>
                </button>
              );
            })}
          </div>

          {activeSample && (
            <div className="flex items-center gap-1.5 text-xs">
              <span className="text-[var(--ink-muted)] inline-flex items-center gap-1 mr-1">
                <Download className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                <span>Sample export:</span>
              </span>
              {(["markdown", "json", "pdf"] as const).map((fmt) => (
                <a
                  key={fmt}
                  href={scoutApi.liveSampleExportUrl(activeSample.sample_id, fmt)}
                  download
                  className="rounded-md border border-[var(--hairline)] bg-[var(--canvas)] hover:bg-[var(--surface-subtle)] px-2 py-1 text-[11px] font-mono-code text-[var(--ink-secondary)] hover:text-[var(--ink)] uppercase transition-colors duration-150"
                >
                  {fmt === "markdown" ? "MD" : fmt.toUpperCase()}
                </a>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
