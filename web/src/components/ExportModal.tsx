"use client";

import { AlertTriangle, CheckCircle2, Download, FileDown, FileText, ShieldCheck, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { ExportPreviewResponse } from "@/lib/api-types";
import { useModalDialog } from "@/lib/useModalDialog";

interface ExportModalProps {
  runId: string;
  revisionNumber: number;
  open: boolean;
  onClose: () => void;
  onApproved: (approvedRevision: number) => Promise<void> | void;
}

interface ScopedPreview {
  runId: string;
  revisionNumber: number;
  audience: "assessment_full" | "client_handoff";
  data: ExportPreviewResponse;
}

export function ExportModal({
  runId,
  revisionNumber,
  open,
  onClose,
  onApproved,
}: ExportModalProps) {
  const [audience, setAudience] = useState<"assessment_full" | "client_handoff">("client_handoff");
  const [previewState, setPreviewState] = useState<ScopedPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const previewSeqRef = useRef(0);

  useModalDialog({
    active: open,
    containerRef: dialogRef,
    initialFocusRef: closeBtnRef,
    restoreFocus: false,
    onClose,
  });

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const reqSeq = ++previewSeqRef.current;
    setLoading(true);
    setError(null);
    scoutApi
      .getExportPreview(runId, revisionNumber, audience)
      .then((res) => {
        if (!cancelled && reqSeq === previewSeqRef.current) {
          setPreviewState({ runId, revisionNumber, audience, data: res });
        }
      })
      .catch((err) => {
        if (!cancelled && reqSeq === previewSeqRef.current) {
          setError(err instanceof ScoutApiError ? err.message : "Failed to load export preview");
        }
      })
      .finally(() => {
        if (!cancelled && reqSeq === previewSeqRef.current) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, runId, revisionNumber, audience]);

  if (!open) return null;

  const preview =
    previewState &&
    previewState.runId === runId &&
    previewState.revisionNumber === revisionNumber &&
    previewState.audience === audience
      ? previewState.data
      : null;

  async function handleApprove() {
    const targetRunId = runId;
    const targetRev = revisionNumber;
    const targetAudience = audience;
    const reqSeq = ++previewSeqRef.current;

    setApproving(true);
    setError(null);
    try {
      await scoutApi.approveRevision(targetRunId, targetRev, {
        reviewer_note: "Approved via client handoff review",
      });
      await onApproved(targetRev);
      const refreshed = await scoutApi.getExportPreview(targetRunId, targetRev, targetAudience);
      if (reqSeq === previewSeqRef.current) {
        setPreviewState({
          runId: targetRunId,
          revisionNumber: targetRev,
          audience: targetAudience,
          data: refreshed,
        });
      }
    } catch (err) {
      if (reqSeq === previewSeqRef.current) {
        setError(err instanceof ScoutApiError ? err.message : "Approval failed");
      }
    } finally {
      if (reqSeq === previewSeqRef.current) {
        setApproving(false);
      }
    }
  }

  return (
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="fixed inset-0 z-50 bg-slate-950/40 flex items-center justify-center p-3 sm:p-4 overflow-hidden"
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-modal-title"
        tabIndex={-1}
        className="animate-modal-enter w-full max-w-2xl max-h-[calc(100dvh-24px)] sm:max-h-[calc(100dvh-32px)] flex flex-col bg-[var(--surface)] rounded-2xl border border-[var(--hairline)] shadow-[var(--shadow-float)] overflow-hidden focus:outline-none"
      >
        {/* Pinned Header */}
        <div className="shrink-0 flex items-start justify-between gap-3 px-5 sm:px-6 pt-5 pb-4 border-b border-[var(--hairline)]">
          <div className="min-w-0">
            <h2 id="export-modal-title" className="text-lg font-semibold text-[var(--ink)]">
              Export &amp; client handoff (Revision v{revisionNumber})
            </h2>
            <p className="text-sm text-[var(--ink-secondary)] mt-1">
              PDF, Markdown, and JSON are generated from the same validated MarketBrief record.
            </p>
          </div>
          <button
            ref={closeBtnRef}
            type="button"
            onClick={onClose}
            aria-label="Close export modal"
            className="h-9 w-9 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 shrink-0 cursor-pointer"
          >
            <X className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>

        {/* Scrollable Middle Content */}
        <div
          data-export-scroll="true"
          className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-5 sm:px-6 py-4 space-y-4"
        >
          {/* Audience Toggle */}
          <div
            className="grid grid-cols-1 sm:grid-cols-2 gap-3"
            role="radiogroup"
            aria-label="Export audience"
          >
            <button
              type="button"
              role="radio"
              aria-checked={audience === "client_handoff"}
              onClick={() => setAudience("client_handoff")}
              className={`rounded-xl border p-4 text-left text-sm transition-colors duration-150 cursor-pointer ${
                audience === "client_handoff"
                  ? "border-[var(--accent)] bg-[var(--accent-soft)]/50"
                  : "border-[var(--hairline)] hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block font-semibold text-[var(--ink)]">Client Handoff</span>
              <span className="block mt-1 text-[13px] text-[var(--ink-secondary)] leading-5">
                Redacts private Q&amp;A and internal diagnostics; requires revision approval.
              </span>
            </button>

            <button
              type="button"
              role="radio"
              aria-checked={audience === "assessment_full"}
              onClick={() => setAudience("assessment_full")}
              className={`rounded-xl border p-4 text-left text-sm transition-colors duration-150 cursor-pointer ${
                audience === "assessment_full"
                  ? "border-[var(--accent)] bg-[var(--accent-soft)]/50"
                  : "border-[var(--hairline)] hover:bg-[var(--canvas)]"
              }`}
            >
              <span className="block font-semibold text-[var(--ink)]">Full Assessment Brief</span>
              <span className="block mt-1 text-[13px] text-[var(--ink-secondary)] leading-5">
                Retains full Q&amp;A, exclusions, run notes, and provenance details.
              </span>
            </button>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3.5 text-sm text-[var(--danger-ink)]"
            >
              {error}
            </div>
          )}

          {loading && (
            <p className="text-sm text-[var(--ink-muted)]">Checking redactions &amp; approval gate…</p>
          )}

          {!loading && preview && (
            <div className="space-y-4 text-sm">
              {!preview.allowed && (
                <div className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 text-[var(--warn-ink)] space-y-3">
                  <div className="flex items-start gap-2.5">
                    <AlertTriangle
                      className="w-5 h-5 shrink-0 mt-0.5"
                      strokeWidth={1.5}
                      aria-hidden="true"
                    />
                    <p className="font-medium text-[var(--ink)] leading-6">
                      {preview.blocking_reason}
                    </p>
                  </div>
                  {preview.approval_status !== "approved" && (
                    <button
                      type="button"
                      disabled={approving}
                      onClick={() => void handleApprove()}
                      className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white text-sm font-medium px-4 transition-colors duration-150 cursor-pointer"
                    >
                      <ShieldCheck className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                      <span>
                        {approving ? "Approving..." : `Approve Revision v${revisionNumber} now`}
                      </span>
                    </button>
                  )}
                </div>
              )}

              {preview.allowed && (
                <div className="rounded-xl bg-[var(--positive-bg)] p-3.5 text-[var(--positive-ink)] flex items-center gap-2 text-sm">
                  <CheckCircle2 className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                  <span>
                    Ready to export · Revision v{preview.revision_number} ({preview.approval_status}
                    ) · {preview.mode === "live_research" ? "Live Research" : "Offline Demo"}
                  </span>
                </div>
              )}

              {preview.redactions_applied.length > 0 && (
                <div className="rounded-xl bg-[var(--canvas)] border border-[var(--hairline)] p-4">
                  <p className="font-semibold text-[var(--ink)] mb-1.5">Redactions applied</p>
                  <ul className="list-disc pl-5 space-y-1 text-[13px] text-[var(--ink-secondary)]">
                    {preview.redactions_applied.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                </div>
              )}

              <p className="text-[13px] text-[var(--ink-secondary)]">
                <span className="font-medium text-[var(--ink-muted)]">Attribution included:</span>{" "}
                {preview.attribution}
              </p>
            </div>
          )}
        </div>

        {/* Pinned Action Footer */}
        {!loading && preview && (
          <div className="shrink-0 px-5 sm:px-6 py-4 border-t border-[var(--hairline)] bg-[var(--surface)] flex flex-wrap items-center gap-2.5 text-sm">
            {preview.allowed ? (
              <>
                <a
                  href={scoutApi.exportUrl(runId, revisionNumber, audience, "pdf")}
                  download
                  className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] text-white font-medium px-4 transition-colors duration-150"
                >
                  <FileDown className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                  <span>Download PDF</span>
                </a>
                <a
                  href={scoutApi.exportUrl(runId, revisionNumber, audience, "markdown")}
                  download
                  className="inline-flex items-center gap-1.5 h-10 rounded-lg border border-[var(--border)] px-3.5 font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150"
                >
                  <FileText
                    className="w-4 h-4 text-[var(--ink-muted)]"
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                  <span>Markdown</span>
                </a>
                <a
                  href={scoutApi.exportUrl(runId, revisionNumber, audience, "json")}
                  download
                  className="inline-flex items-center gap-1.5 h-10 rounded-lg border border-[var(--border)] px-3.5 font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150"
                >
                  <Download
                    className="w-4 h-4 text-[var(--ink-muted)]"
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                  <span>JSON</span>
                </a>
              </>
            ) : (
              <p className="text-sm text-[var(--ink-muted)]">
                Resolve the gate above to enable downloads for this audience.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
