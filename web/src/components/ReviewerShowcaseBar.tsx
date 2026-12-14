"use client";

import { ChevronDown, Download, FileDown, FileText, PlayCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { scoutApi } from "@/lib/api-client";
import type { LiveSampleSummary, RunSummaryResponse } from "@/lib/api-types";
import { formatShortDate } from "@/lib/format";

interface ReviewerShowcaseBarProps {
  samples: LiveSampleSummary[];
  selectedSampleId: string | null;
  loadingSample: boolean;
  pausedRun: RunSummaryResponse | null;
  onSelectSample: (sampleId: string) => void;
  onResumePausedRun: (runId: string) => void;
}

export function ReviewerShowcaseBar({
  samples,
  selectedSampleId,
  loadingSample,
  pausedRun,
  onSelectSample,
  onResumePausedRun,
}: ReviewerShowcaseBarProps) {
  const [exportOpen, setExportOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!exportOpen) return;
    function onDocClick(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setExportOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setExportOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [exportOpen]);

  const activeSample = samples.find((s) => s.sample_id === selectedSampleId) ?? samples[0] ?? null;

  return (
    <div className="no-print space-y-3">
      {pausedRun && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-3 text-sm">
          <span className="text-[var(--ink)]">
            In-progress run:{" "}
            <strong className="font-medium">{pausedRun.title}</strong> (
            {pausedRun.status.replace(/_/g, " ")})
          </span>
          <button
            type="button"
            onClick={() => onResumePausedRun(pausedRun.run_id)}
            className="inline-flex items-center gap-1.5 font-medium text-[var(--accent)] hover:underline cursor-pointer"
          >
            <PlayCircle className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
            <span>Resume session</span>
          </button>
        </div>
      )}

      {samples.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--hairline)] bg-[var(--surface)] px-4 py-3">
          <div
            className="flex flex-wrap items-center gap-2 min-w-0"
            role="tablist"
            aria-label="Completed live sample briefs"
          >
            <span className="text-[13px] font-medium text-[var(--ink-muted)] mr-1 whitespace-nowrap">
              Completed live briefs:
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
                  className={`inline-flex items-center gap-2 h-9 rounded-lg border px-3 text-sm transition-colors duration-150 cursor-pointer ${
                    selected
                      ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--ink)] font-medium"
                      : "border-[var(--hairline)] bg-[var(--canvas)] text-[var(--ink-secondary)] hover:border-[var(--border)] hover:text-[var(--ink)]"
                  }`}
                >
                  <span>{s.effective_role}</span>
                  <span className="text-[13px] text-[var(--ink-muted)] hidden sm:inline">
                    {s.normalized_location.split(",")[0]} ·{" "}
                    {s.source_name.replace(" Jobs API", "")} · {formatShortDate(s.collected_at_utc)}
                  </span>
                </button>
              );
            })}
          </div>

          {activeSample && (
            <div ref={menuRef} className="relative shrink-0">
              <button
                type="button"
                aria-expanded={exportOpen}
                aria-haspopup="menu"
                onClick={() => setExportOpen((prev) => !prev)}
                className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] px-3 text-sm font-medium text-[var(--ink)] transition-colors duration-150 cursor-pointer whitespace-nowrap"
              >
                <Download className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
                <span>Export sample</span>
                <ChevronDown className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
              </button>

              {exportOpen && (
                <div
                  role="menu"
                  className="absolute right-0 mt-1.5 w-48 rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-float)] py-1.5 z-30"
                >
                  <a
                    role="menuitem"
                    href={scoutApi.liveSampleExportUrl(activeSample.sample_id, "pdf")}
                    download
                    onClick={() => setExportOpen(false)}
                    className="flex items-center gap-2.5 px-3.5 py-2 text-sm text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                  >
                    <FileDown className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
                    <span>Download PDF</span>
                  </a>
                  <a
                    role="menuitem"
                    href={scoutApi.liveSampleExportUrl(activeSample.sample_id, "markdown")}
                    download
                    onClick={() => setExportOpen(false)}
                    className="flex items-center gap-2.5 px-3.5 py-2 text-sm text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                  >
                    <FileText className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
                    <span>Download Markdown</span>
                  </a>
                  <a
                    role="menuitem"
                    href={scoutApi.liveSampleExportUrl(activeSample.sample_id, "json")}
                    download
                    onClick={() => setExportOpen(false)}
                    className="flex items-center gap-2.5 px-3.5 py-2 text-sm text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                  >
                    <Download className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
                    <span>Download JSON</span>
                  </a>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
