"use client";

import { Check, Copy, Download, FileDown, FileText, Plus } from "lucide-react";
import { useState } from "react";
import { scoutApi } from "@/lib/api-client";
import type { MarketBrief, RevisionSummary, RunDetailResponse } from "@/lib/api-types";
import { humanizeStatus, statusDotClasses, statusTextClasses } from "@/lib/format";

interface WorkspaceContextBarProps {
  run: RunDetailResponse;
  brief: MarketBrief | null;
  selectedRevision: number;
  approving: boolean;
  switchingRevision: boolean;
  onSelectRevision: (rev: number) => void;
  onApproveRevision: () => void;
  onOpenExportModal: (triggerEl?: HTMLElement | null) => void;
  onNewSearch: () => void;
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

export function WorkspaceContextBar({
  run,
  brief,
  selectedRevision,
  approving,
  switchingRevision,
  onSelectRevision,
  onApproveRevision,
  onOpenExportModal,
  onNewSearch,
}: WorkspaceContextBarProps) {
  const [copied, setCopied] = useState(false);

  // Only show brief-derived metadata when the rendered brief belongs to the active run
  const syncedBrief = brief && brief.metadata.run_id === run.run_id ? brief : null;
  const revisions: RevisionSummary[] = syncedBrief ? run.revisions || [] : [];

  const roleLabel = syncedBrief
    ? syncedBrief.scope.effective_role
    : run.proposed_plan?.primary_query || run.title || run.request_text;

  const marketLabel = syncedBrief
    ? syncedBrief.scope.normalized_location
    : run.proposed_plan?.location_display ||
      (run.status === "awaiting_answers" ? "Clarifying scope" : "Scope pending");

  async function handleCopyBrief() {
    if (!syncedBrief) return;
    let text = syncedBrief.summary;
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

  return (
    <div
      data-workspace-context-bar="true"
      role="region"
      aria-label="Active workspace context"
      className="no-print bg-[var(--canvas)]/95 backdrop-blur-sm border-b border-[var(--hairline)]"
    >
      <div className="max-w-[1440px] mx-auto px-4 sm:px-6 lg:px-8 py-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        {/* Left: Role, Market, Run status, Selected revision */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 min-w-0">
          <div className="flex items-baseline gap-2 min-w-0 max-w-full">
            <span
              data-context-role="true"
              className="text-[13px] font-medium text-[var(--ink)] truncate max-w-[180px] sm:max-w-[240px]"
              title={roleLabel}
            >
              {roleLabel}
            </span>
            <span className="text-[var(--ink-muted)]" aria-hidden="true">
              ·
            </span>
            <span
              data-context-market="true"
              className="text-xs text-[var(--ink-secondary)] truncate max-w-[160px] sm:max-w-[220px]"
              title={marketLabel}
            >
              {marketLabel}
            </span>
          </div>

          <span
            data-context-status="true"
            className={`inline-flex items-center gap-1.5 text-xs whitespace-nowrap ${statusTextClasses(
              run.status
            )}`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDotClasses(run.status)}`}
              aria-hidden="true"
            />
            <span>{humanizeStatus(run.status)}</span>
          </span>

          {syncedBrief && (
            <>
              <span
                className="hidden sm:inline-block h-3.5 w-px bg-[var(--hairline)]"
                aria-hidden="true"
              />
              {revisions.length > 0 ? (
                <label className="inline-flex items-center gap-1.5 text-xs text-[var(--ink-muted)]">
                  <span className="hidden sm:inline">Revision</span>
                  <select
                    aria-label="Select brief revision"
                    value={selectedRevision}
                    disabled={switchingRevision || approving}
                    onChange={(e) => onSelectRevision(Number(e.target.value))}
                    className="h-7 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 text-xs font-mono-code font-medium text-[var(--ink)] hover:border-[var(--border-strong)] disabled:opacity-50 transition-colors duration-150"
                  >
                    {revisions.map((r) => (
                      <option key={r.revision_number} value={r.revision_number}>
                        v{r.revision_number} ({r.approval_status})
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <span className="text-xs font-mono-code text-[var(--ink-secondary)]">
                  v{selectedRevision}
                </span>
              )}
            </>
          )}
        </div>

        {/* Right: Secondary utilities + Approval state directly beside Export */}
        <div className="flex flex-wrap items-center gap-1.5">
          {syncedBrief ? (
            <>
              <button
                type="button"
                onClick={() => void handleCopyBrief()}
                className="inline-flex items-center gap-1.5 h-7 rounded-md px-2 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
              >
                {copied ? (
                  <Check
                    className="w-3.5 h-3.5 text-[var(--positive-ink)]"
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                ) : (
                  <Copy
                    className="w-3.5 h-3.5 text-[var(--ink-muted)]"
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                )}
                <span className="hidden xl:inline">{copied ? "Copied" : "Copy brief"}</span>
                <span className="xl:hidden">{copied ? "Copied" : "Copy"}</span>
              </button>

              <a
                href={scoutApi.exportUrl(
                  run.run_id,
                  selectedRevision,
                  "assessment_full",
                  "markdown"
                )}
                download
                className="inline-flex items-center gap-1 h-7 rounded-md px-2 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150"
              >
                <FileText
                  className="w-3.5 h-3.5 text-[var(--ink-muted)]"
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <span>Markdown</span>
              </a>

              <a
                href={scoutApi.exportUrl(run.run_id, selectedRevision, "assessment_full", "json")}
                download
                className="inline-flex items-center gap-1 h-7 rounded-md px-2 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150"
              >
                <Download
                  className="w-3.5 h-3.5 text-[var(--ink-muted)]"
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <span>JSON</span>
              </a>

              <span
                className="hidden sm:inline-block h-3.5 w-px bg-[var(--hairline)] mx-0.5"
                aria-hidden="true"
              />

              {/* Approval state placed directly beside Export */}
              <div
                data-approval-export-group="true"
                className="inline-flex flex-wrap items-center gap-2"
              >
                {syncedBrief.metadata.approval_status === "approved" ? (
                  <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--positive-ink)] px-1 whitespace-nowrap">
                    <span
                      className="w-1.5 h-1.5 rounded-full bg-[var(--positive-ink)]"
                      aria-hidden="true"
                    />
                    <span>Approved</span>
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={
                      approving || switchingRevision || syncedBrief.metadata.evidence_expired
                    }
                    onClick={onApproveRevision}
                    className="inline-flex items-center gap-1.5 h-7 rounded-md border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] px-2.5 text-xs font-medium text-[var(--ink)] disabled:opacity-45 transition-colors duration-150 cursor-pointer whitespace-nowrap"
                  >
                    <Check
                      className="w-3.5 h-3.5 text-[var(--ink-muted)]"
                      strokeWidth={1.5}
                      aria-hidden="true"
                    />
                    <span>{approving ? "Approving..." : `Approve v${selectedRevision}`}</span>
                  </button>
                )}

                <button
                  type="button"
                  disabled={switchingRevision}
                  onClick={(e) => onOpenExportModal(e.currentTarget)}
                  className="inline-flex items-center gap-1.5 h-7 rounded-md bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-50 px-2.5 text-xs font-medium text-white active:scale-[0.98] transition-[background-color,transform] duration-150 cursor-pointer whitespace-nowrap"
                >
                  <FileDown className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                  <span>PDF &amp; Client Handoff</span>
                </button>
              </div>
            </>
          ) : (
            <span className="hidden sm:inline text-xs font-mono-code text-[var(--ink-muted)]">
              Stage {run.last_checkpoint_node || run.current_stage}
            </span>
          )}

          <button
            type="button"
            onClick={onNewSearch}
            className="inline-flex items-center gap-1 h-7 rounded-md px-2 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer whitespace-nowrap"
          >
            <Plus
              className="w-3.5 h-3.5 text-[var(--ink-muted)]"
              strokeWidth={1.5}
              aria-hidden="true"
            />
            <span>New search</span>
          </button>
        </div>
      </div>
    </div>
  );
}
