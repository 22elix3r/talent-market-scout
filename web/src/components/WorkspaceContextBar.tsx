"use client";

import { Check, ChevronDown, Copy, Download, FileDown, FileText, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { scoutApi } from "@/lib/api-client";
import type {
  MarketBrief,
  RevisionSummary,
  RunDetailResponse,
  RunEventPayload,
} from "@/lib/api-types";
import { humanizeStage, humanizeStatus, statusDotClasses, statusTextClasses } from "@/lib/format";

interface WorkspaceContextBarProps {
  run: RunDetailResponse;
  events?: RunEventPayload[];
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
  events = [],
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
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const exportBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!exportMenuOpen) return;
    function onDocClick(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setExportMenuOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setExportMenuOpen(false);
        exportBtnRef.current?.focus();
      }
    }
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [exportMenuOpen]);

  // Only show brief-derived metadata when the rendered brief belongs to the active run
  const syncedBrief = brief && brief.metadata.run_id === run.run_id ? brief : null;
  const revisions: RevisionSummary[] = syncedBrief ? run.revisions || [] : [];

  const isInFlight = run.status === "queued" || run.status === "running";
  const latestEventStage = events.length > 0 ? events[events.length - 1].stage : null;
  const liveStage = latestEventStage || run.current_stage || run.last_checkpoint_node || run.status;
  const effectiveStatusForStyle =
    isInFlight && liveStage && liveStage !== "queued" ? "running" : run.status;
  const statusBadgeLabel = isInFlight ? humanizeStage(liveStage) : humanizeStatus(run.status);

  const constraints = run.constraints || {};
  const structuredRole = typeof constraints.role === "string" ? constraints.role : "";
  const structuredLocation = typeof constraints.location === "string" ? constraints.location : "";

  const roleLabel = syncedBrief
    ? syncedBrief.scope.effective_role
    : run.proposed_plan?.primary_query || structuredRole || run.title || run.request_text;

  const marketLabel = syncedBrief
    ? syncedBrief.scope.normalized_location
    : run.proposed_plan?.location_display ||
      structuredLocation ||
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
      setTimeout(() => setCopied(false), 2200);
    }
    setExportMenuOpen(false);
  }

  return (
    <div
      data-workspace-context-bar="true"
      role="region"
      aria-label="Active workspace context"
      className="no-print bg-[var(--canvas)]/95 backdrop-blur-sm border-b border-[var(--hairline)]"
    >
      <div className="scout-shell py-2.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        {/* Left: Role, Market, Run status, Revision selector */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 min-w-0">
          <div className="flex items-baseline gap-2 min-w-0 max-w-full">
            <span
              data-context-role="true"
              className="text-[15px] font-medium text-[var(--ink)] truncate max-w-[220px] sm:max-w-[340px] xl:max-w-[480px]"
              title={roleLabel}
            >
              {roleLabel}
            </span>
            <span className="text-[var(--ink-muted)]" aria-hidden="true">
              ·
            </span>
            <span
              data-context-market="true"
              className="text-sm text-[var(--ink-secondary)] truncate max-w-[180px] sm:max-w-[260px] xl:max-w-[360px]"
              title={marketLabel}
            >
              {marketLabel}
            </span>
          </div>

          <span
            data-context-status="true"
            className={`inline-flex items-center gap-1.5 text-[13px] font-medium whitespace-nowrap ${statusTextClasses(
              effectiveStatusForStyle
            )}`}
          >
            <span
              className={`w-2 h-2 rounded-full shrink-0 ${statusDotClasses(effectiveStatusForStyle)}`}
              aria-hidden="true"
            />
            <span>{statusBadgeLabel}</span>
          </span>

          {syncedBrief && (
            <>
              <span
                className="hidden sm:inline-block h-4 w-px bg-[var(--hairline)]"
                aria-hidden="true"
              />
              {revisions.length > 0 ? (
                <label className="inline-flex items-center gap-2 text-[13px] text-[var(--ink-muted)]">
                  <span className="hidden sm:inline">Revision</span>
                  <select
                    aria-label="Select brief revision"
                    value={selectedRevision}
                    disabled={switchingRevision || approving}
                    onChange={(e) => onSelectRevision(Number(e.target.value))}
                    className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-[13px] font-mono-code font-medium text-[var(--ink)] hover:border-[var(--border-strong)] disabled:opacity-50 transition-colors duration-150"
                  >
                    {revisions.map((r) => (
                      <option key={r.revision_number} value={r.revision_number}>
                        v{r.revision_number} ({r.approval_status})
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <span className="text-[13px] font-mono-code text-[var(--ink-secondary)]">
                  v{selectedRevision}
                </span>
              )}
            </>
          )}
        </div>

        {/* Right: Approval state + Grouped Export menu + Always-visible New search */}
        <div className="flex flex-wrap items-center gap-2">
          {syncedBrief ? (
            <div
              data-approval-export-group="true"
              className="inline-flex flex-wrap items-center gap-2"
            >
              {syncedBrief.metadata.approval_status === "approved" ? (
                <span className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-[var(--positive-bg)] px-3 text-sm font-medium text-[var(--positive-ink)] whitespace-nowrap">
                  <Check className="w-4 h-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>Approved</span>
                </span>
              ) : (
                <button
                  type="button"
                  disabled={
                    approving || switchingRevision || syncedBrief.metadata.evidence_expired
                  }
                  onClick={onApproveRevision}
                  className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] px-3.5 text-sm font-medium text-[var(--ink)] disabled:opacity-45 transition-colors duration-150 cursor-pointer whitespace-nowrap"
                >
                  <Check
                    className="w-4 h-4 text-[var(--ink-muted)]"
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                  <span>{approving ? "Approving..." : `Approve v${selectedRevision}`}</span>
                </button>
              )}

              {/* Grouped Export Actions */}
              <div ref={menuRef} className="relative">
                <button
                  ref={exportBtnRef}
                  type="button"
                  disabled={switchingRevision}
                  aria-expanded={exportMenuOpen}
                  aria-haspopup="menu"
                  onClick={() => setExportMenuOpen((prev) => !prev)}
                  className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-50 px-3.5 text-sm font-medium text-white active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer whitespace-nowrap"
                >
                  <FileDown className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                  <span>{copied ? "Copied brief" : "Export"}</span>
                  <ChevronDown className="w-4 h-4 opacity-85" strokeWidth={1.5} aria-hidden="true" />
                </button>

                {exportMenuOpen && (
                  <div
                    role="menu"
                    className="absolute right-0 mt-1.5 w-60 rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-float)] py-1.5 z-40"
                  >
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setExportMenuOpen(false);
                        onOpenExportModal(exportBtnRef.current);
                      }}
                      className="w-full flex items-center gap-2.5 px-3.5 py-2.5 text-left text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] cursor-pointer"
                    >
                      <FileDown
                        className="w-4 h-4 text-[var(--accent)] shrink-0"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                      <span>PDF &amp; Client Handoff…</span>
                    </button>

                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => void handleCopyBrief()}
                      className="w-full flex items-center gap-2.5 px-3.5 py-2.5 text-left text-sm text-[var(--ink)] hover:bg-[var(--surface-subtle)] cursor-pointer"
                    >
                      <Copy
                        className="w-4 h-4 text-[var(--ink-muted)] shrink-0"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                      <span>Copy full brief (Markdown)</span>
                    </button>

                    <div className="my-1 border-t border-[var(--hairline)]" role="separator" />

                    <a
                      role="menuitem"
                      href={scoutApi.exportUrl(
                        run.run_id,
                        selectedRevision,
                        "assessment_full",
                        "markdown"
                      )}
                      download
                      onClick={() => setExportMenuOpen(false)}
                      className="flex items-center gap-2.5 px-3.5 py-2.5 text-sm text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                    >
                      <FileText
                        className="w-4 h-4 text-[var(--ink-muted)] shrink-0"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                      <span>Download Markdown</span>
                    </a>

                    <a
                      role="menuitem"
                      href={scoutApi.exportUrl(
                        run.run_id,
                        selectedRevision,
                        "assessment_full",
                        "json"
                      )}
                      download
                      onClick={() => setExportMenuOpen(false)}
                      className="flex items-center gap-2.5 px-3.5 py-2.5 text-sm text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                    >
                      <Download
                        className="w-4 h-4 text-[var(--ink-muted)] shrink-0"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                      <span>Download JSON</span>
                    </a>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <span className="hidden sm:inline text-[13px] font-mono-code text-[var(--ink-muted)]">
              Stage {liveStage}
            </span>
          )}

          <button
            type="button"
            onClick={onNewSearch}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer whitespace-nowrap"
          >
            <Plus
              className="w-4 h-4 text-[var(--ink-muted)]"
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
