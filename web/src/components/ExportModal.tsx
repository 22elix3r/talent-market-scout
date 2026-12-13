"use client";

import { AlertTriangle, CheckCircle2, Download, FileDown, FileText, ShieldCheck, X } from "lucide-react";
import { useEffect, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { ExportPreviewResponse } from "@/lib/api-types";

interface ExportModalProps {
  runId: string;
  revisionNumber: number;
  open: boolean;
  onClose: () => void;
  onApproved: () => void;
}

export function ExportModal({
  runId,
  revisionNumber,
  open,
  onClose,
  onApproved,
}: ExportModalProps) {
  const [audience, setAudience] = useState<"assessment_full" | "client_handoff">("client_handoff");
  const [preview, setPreview] = useState<ExportPreviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    scoutApi
      .getExportPreview(runId, revisionNumber, audience)
      .then((res) => {
        if (!cancelled) setPreview(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ScoutApiError ? err.message : "Failed to load export preview.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, runId, revisionNumber, audience]);

  if (!open) return null;

  async function handleApprove() {
    setApproving(true);
    setError(null);
    try {
      await scoutApi.approveRevision(runId, revisionNumber, {
        reviewer_note: "Approved via local client handoff review",
      });
      onApproved();
      const refreshed = await scoutApi.getExportPreview(runId, revisionNumber, audience);
      setPreview(refreshed);
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Approval failed.");
    } finally {
      setApproving(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="export-modal-title"
      className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4"
    >
      <div className="w-full max-w-xl bg-white rounded-xl border border-slate-200 shadow-xl p-6 space-y-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="export-modal-title" className="text-lg font-bold text-[#0F1D3A]">
              Export &amp; client handoff (Revision v{revisionNumber})
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">
              JSON, Markdown and PDF are rendered from the same validated MarketBrief object.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close export modal"
            className="rounded-lg border border-slate-300 p-1.5 text-slate-600 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>

        {/* Audience Toggle */}
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Export audience">
          <button
            type="button"
            role="radio"
            aria-checked={audience === "client_handoff"}
            onClick={() => setAudience("client_handoff")}
            className={`rounded-lg border p-3 text-left text-xs cursor-pointer ${
              audience === "client_handoff"
                ? "border-[#3730A3] bg-indigo-50"
                : "border-slate-200 hover:bg-slate-50"
            }`}
          >
            <span className="block font-bold text-[#0F1D3A]">Client Handoff</span>
            <span className="text-slate-600">
              Redacts private Q&amp;A &amp; internal diagnostics; requires revision approval.
            </span>
          </button>

          <button
            type="button"
            role="radio"
            aria-checked={audience === "assessment_full"}
            onClick={() => setAudience("assessment_full")}
            className={`rounded-lg border p-3 text-left text-xs cursor-pointer ${
              audience === "assessment_full"
                ? "border-[#3730A3] bg-indigo-50"
                : "border-slate-200 hover:bg-slate-50"
            }`}
          >
            <span className="block font-bold text-[#0F1D3A]">Full Assessment Brief</span>
            <span className="text-slate-600">
              Retains full Q&amp;A, exclusions, run notes and provenance.
            </span>
          </button>
        </div>

        {error && (
          <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-xs text-rose-900">
            {error}
          </div>
        )}

        {loading && <p className="text-sm text-slate-500">Checking redactions &amp; approval gate…</p>}

        {!loading && preview && (
          <div className="space-y-4 text-xs">
            {!preview.allowed && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-3.5 text-amber-950 space-y-2.5">
                <div className="flex items-start gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" aria-hidden="true" />
                  <p className="font-medium">{preview.blocking_reason}</p>
                </div>
                {preview.approval_status !== "approved" && (
                  <button
                    type="button"
                    disabled={approving}
                    onClick={handleApprove}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] text-white font-semibold px-3.5 py-2 cursor-pointer"
                  >
                    <ShieldCheck className="w-4 h-4" aria-hidden="true" />
                    <span>{approving ? "Approving..." : `Approve Revision v${revisionNumber} now`}</span>
                  </button>
                )}
              </div>
            )}

            {preview.allowed && (
              <div className="rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-emerald-950 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-700 shrink-0" aria-hidden="true" />
                <span>
                  Ready to export · Revision v{preview.revision_number} ({preview.approval_status}) ·{" "}
                  {preview.mode === "live_research" ? "Live Research" : "Offline Demo"}
                </span>
              </div>
            )}

            {preview.redactions_applied.length > 0 && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <p className="font-semibold text-[#0F1D3A] mb-1">Redactions applied</p>
                <ul className="list-disc pl-4 space-y-0.5 text-slate-700">
                  {preview.redactions_applied.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              </div>
            )}

            <p className="text-slate-600">
              <strong>Attribution included:</strong> {preview.attribution}
            </p>

            <div className="flex flex-wrap gap-2 pt-2 border-t border-slate-200">
              {preview.allowed ? (
                <>
                  <a
                    href={scoutApi.exportUrl(runId, revisionNumber, audience, "pdf")}
                    download
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] text-white font-semibold px-4 py-2"
                  >
                    <FileDown className="w-4 h-4" aria-hidden="true" />
                    <span>Download PDF</span>
                  </a>
                  <a
                    href={scoutApi.exportUrl(runId, revisionNumber, audience, "markdown")}
                    download
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3.5 py-2 font-medium text-[#0F1D3A] hover:bg-slate-50"
                  >
                    <FileText className="w-4 h-4" aria-hidden="true" />
                    <span>Markdown</span>
                  </a>
                  <a
                    href={scoutApi.exportUrl(runId, revisionNumber, audience, "json")}
                    download
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3.5 py-2 font-medium text-[#0F1D3A] hover:bg-slate-50"
                  >
                    <Download className="w-4 h-4" aria-hidden="true" />
                    <span>JSON</span>
                  </a>
                </>
              ) : (
                <p className="text-slate-500 italic">
                  Resolve the gate above to enable downloads for this audience.
                </p>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
