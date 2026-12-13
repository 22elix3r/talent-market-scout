"use client";

import { Edit3, ExternalLink, Filter, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type {
  CorrectionItem,
  EvidencePageResponse,
  MarketBrief,
} from "@/lib/api-types";
import { formatMoneyExact, formatShortDate } from "@/lib/format";

interface EvidenceDrawerProps {
  runId: string;
  revisionNumber: number;
  currency: "INR" | "USD" | "GBP" | "CAD" | "AUD";
  factId: string | null;
  open: boolean;
  onClose: () => void;
  onRevisionCreated: (newBrief: MarketBrief) => void;
}

const STATUS_TABS = [
  { id: "all", label: "All" },
  { id: "included", label: "Included" },
  { id: "excluded", label: "Excluded" },
  { id: "uncertain", label: "Uncertain" },
  { id: "duplicate", label: "Duplicate" },
] as const;

export function EvidenceDrawer({
  runId,
  revisionNumber,
  currency,
  factId,
  open,
  onClose,
  onRevisionCreated,
}: EvidenceDrawerProps) {
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [data, setData] = useState<EvidencePageResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Human correction state
  const [editingPostingId, setEditingPostingId] = useState<string | null>(null);
  const [corrInclusion, setCorrInclusion] = useState<"" | "included" | "excluded" | "uncertain">("");
  const [corrAddSkill, setCorrAddSkill] = useState("");
  const [corrAnnualPay, setCorrAnnualPay] = useState("");
  const [corrSourceRef, setCorrSourceRef] = useState("");
  const [corrReason, setCorrReason] = useState("");
  const [submittingCorr, setSubmittingCorr] = useState(false);
  const [corrError, setCorrError] = useState<string | null>(null);

  const [isDesktop, setIsDesktop] = useState(true);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const update = () => setIsDesktop(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!open) return;
    closeBtnRef.current?.focus();
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    scoutApi
      .getEvidence(runId, revisionNumber, {
        factId: factId || undefined,
        status: statusFilter,
        offset: 0,
        limit: 100,
      })
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ScoutApiError ? err.message : "Failed to load evidence.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, runId, revisionNumber, factId, statusFilter]);

  if (!open) return null;

  const fact = data?.fact as
    | {
        fact_id?: string;
        label?: string;
        formula?: string;
        value_display?: string;
        supporting_posting_ids?: string[];
        normalization_notes?: string[];
      }
    | null
    | undefined;

  async function submitCorrection(e: React.FormEvent) {
    e.preventDefault();
    if (!editingPostingId) return;
    setCorrError(null);
    if (corrSourceRef.trim().length < 2 || corrReason.trim().length < 5) {
      setCorrError("Provide a source reference and a clear reason (5+ characters).");
      return;
    }

    const item: CorrectionItem = {
      posting_id: editingPostingId,
      override_inclusion: corrInclusion === "" ? null : corrInclusion,
      override_skills_add: corrAddSkill
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      override_annual_pay: corrAnnualPay ? Number(corrAnnualPay) : null,
      override_pay_currency: corrAnnualPay ? currency : null,
      source_reference: corrSourceRef.trim(),
      reason: corrReason.trim(),
    };

    setSubmittingCorr(true);
    try {
      const updatedBrief = await scoutApi.createCorrectionRevision(runId, {
        base_revision_number: revisionNumber,
        corrections: [item],
        analyst_note: `Corrected ${editingPostingId}: ${corrReason.trim()}`,
      });
      setEditingPostingId(null);
      setCorrInclusion("");
      setCorrAddSkill("");
      setCorrAnnualPay("");
      setCorrSourceRef("");
      setCorrReason("");
      onRevisionCreated(updatedBrief);
    } catch (err) {
      setCorrError(err instanceof ScoutApiError ? err.message : "Failed to create corrected revision.");
    } finally {
      setSubmittingCorr(false);
    }
  }

  const drawerInner = (
    <div className="flex flex-col h-full bg-white">
      <div className="flex items-start justify-between gap-3 p-4 border-b border-slate-200">
        <div>
          <span className="text-[11px] font-semibold uppercase tracking-wider text-[#3730A3]">
            Evidence inspector · Rev v{revisionNumber}
          </span>
          <h2 id="evidence-drawer-title" className="text-base font-bold text-[#0F1D3A] mt-0.5">
            {fact?.label || "All observed postings & exclusions"}
          </h2>
        </div>
        <button
          ref={closeBtnRef}
          type="button"
          onClick={onClose}
          aria-label="Close evidence inspector"
          className="rounded-lg border border-slate-300 p-1.5 text-slate-700 hover:bg-slate-100 cursor-pointer"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>

      {/* Formula & Calculation Method */}
      {fact && (
        <div className="p-4 bg-indigo-50/70 border-b border-indigo-200 text-xs space-y-1.5">
          <p className="font-bold text-[#0F1D3A] text-sm">{fact.value_display}</p>
          <p className="text-slate-700">
            <strong>Method:</strong> {fact.formula}
          </p>
          {fact.normalization_notes && fact.normalization_notes.length > 0 && (
            <p className="text-slate-700">
              <strong>Normalization:</strong> {fact.normalization_notes.join(" ")}
            </p>
          )}
          <p className="text-slate-600 tabular-nums">
            Supporting postings: <strong>{fact.supporting_posting_ids?.length ?? 0}</strong> · Total
            inspected: <strong>{data?.total_count ?? 0}</strong>
          </p>
        </div>
      )}

      {/* Status Filters */}
      <div className="px-4 py-2.5 border-b border-slate-200 flex items-center gap-1.5 overflow-x-auto">
        <Filter className="w-3.5 h-3.5 text-slate-400 shrink-0" aria-hidden="true" />
        {STATUS_TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setStatusFilter(t.id)}
            className={`rounded-full px-2.5 py-1 text-xs font-medium shrink-0 cursor-pointer ${
              statusFilter === t.id
                ? "bg-[#3730A3] text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Posting Rows */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {loading && <p className="text-sm text-slate-500">Loading supporting records…</p>}
        {error && (
          <p role="alert" className="text-sm text-rose-800 bg-rose-50 border border-rose-200 rounded p-3">
            {error}
          </p>
        )}

        {!loading &&
          data?.items.map((raw) => {
            const p = raw as {
              posting_id: string;
              ref_code: string;
              title: string;
              employer?: string | null;
              location?: string | null;
              created_at_utc?: string | null;
              redirect_url?: string | null;
              inclusion_status: string;
              inclusion_reason: string;
              original_pay_display?: string | null;
              normalized_annual_pay?: number | null;
              pay_currency?: string | null;
              pay_normalization_method?: string | null;
              pay_status: string;
              pay_exclusion_reason?: string | null;
              extracted_skills?: string[];
              extraction_status?: string;
              snippet_excerpt?: string | null;
              snippet_expired?: boolean;
              supports_selected_fact?: boolean;
              selected_fact_exclusion?: string | null;
              analyst_overridden?: boolean;
              analyst_override_note?: string | null;
            };
            const isEditing = editingPostingId === p.posting_id;

            return (
              <div
                key={p.posting_id}
                className={`rounded-lg border p-3.5 text-xs space-y-2 ${
                  p.supports_selected_fact
                    ? "border-emerald-300 bg-emerald-50/30"
                    : "border-slate-200 bg-white"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="font-mono-code font-semibold text-[#3730A3] mr-1.5">
                      {p.ref_code}
                    </span>
                    <span className="font-bold text-[#0F1D3A] text-sm">{p.title}</span>
                    <p className="text-slate-600 mt-0.5">
                      {p.employer || "Employer undisclosed"} · {p.location || "Location N/A"} ·{" "}
                      {formatShortDate(p.created_at_utc)}
                    </p>
                  </div>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold shrink-0 ${
                      p.inclusion_status === "included"
                        ? "bg-emerald-50 text-emerald-900 border-emerald-300"
                        : p.inclusion_status === "uncertain"
                          ? "bg-amber-50 text-amber-900 border-amber-300"
                          : "bg-slate-100 text-slate-700 border-slate-300"
                    }`}
                  >
                    {p.inclusion_status}
                  </span>
                </div>

                {/* Pay & Conversion details */}
                <div className="rounded bg-slate-50 border border-slate-200 p-2 space-y-0.5 tabular-nums">
                  <p>
                    <strong>Pay:</strong> {p.original_pay_display || "Not disclosed"}
                    {p.normalized_annual_pay
                      ? ` → ${formatMoneyExact(p.normalized_annual_pay, p.pay_currency || currency)}/yr`
                      : ""}
                  </p>
                  {p.pay_normalization_method && (
                    <p className="text-slate-600">Method: {p.pay_normalization_method}</p>
                  )}
                  {(p.selected_fact_exclusion || p.pay_exclusion_reason) && (
                    <p className="text-amber-900 font-medium">
                      Exclusion: {p.selected_fact_exclusion || p.pay_exclusion_reason}
                    </p>
                  )}
                </div>

                {p.extracted_skills && p.extracted_skills.length > 0 && (
                  <p className="text-slate-700">
                    <strong>Verified skills:</strong> {p.extracted_skills.join(", ")}
                  </p>
                )}

                <p className="text-slate-600">{p.inclusion_reason}</p>

                {p.snippet_expired ? (
                  <p className="italic text-amber-800">
                    Source snippet expired under retention policy.
                  </p>
                ) : (
                  p.snippet_excerpt && (
                    <p className="text-slate-500 leading-relaxed border-l-2 border-slate-200 pl-2">
                      {p.snippet_excerpt}
                    </p>
                  )
                )}

                {p.analyst_overridden && p.analyst_override_note && (
                  <p className="rounded bg-indigo-50 border border-indigo-200 px-2 py-1 text-indigo-950 font-medium">
                    Analyst correction: {p.analyst_override_note}
                  </p>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  {p.redirect_url ? (
                    <a
                      href={p.redirect_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-[#3730A3] font-medium hover:underline"
                    >
                      <span>Open external listing</span>
                      <ExternalLink className="w-3 h-3" aria-hidden="true" />
                    </a>
                  ) : (
                    <span className="text-slate-400">No external URL</span>
                  )}

                  {p.inclusion_status !== "duplicate" && (
                    <button
                      type="button"
                      onClick={() => {
                        if (isEditing) {
                          setEditingPostingId(null);
                        } else {
                          setEditingPostingId(p.posting_id);
                          setCorrInclusion(
                            p.inclusion_status as "included" | "excluded" | "uncertain"
                          );
                          setCorrSourceRef(p.ref_code);
                          setCorrReason("");
                          setCorrAnnualPay("");
                          setCorrAddSkill("");
                          setCorrError(null);
                        }
                      }}
                      className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-1 text-[11px] font-semibold text-[#0F1D3A] hover:bg-slate-50 cursor-pointer"
                    >
                      <Edit3 className="w-3 h-3" aria-hidden="true" />
                      <span>{isEditing ? "Cancel edit" : "Correct record"}</span>
                    </button>
                  )}
                </div>

                {/* Inline Human Correction Form */}
                {isEditing && (
                  <form
                    onSubmit={submitCorrection}
                    className="mt-2 pt-2 border-t border-slate-200 space-y-2.5 bg-indigo-50/40 p-2.5 rounded"
                  >
                    <p className="font-semibold text-[#0F1D3A]">
                      Recompute new revision from analyst correction
                    </p>
                    {corrError && <p className="text-rose-800 font-medium">{corrError}</p>}

                    <div>
                      <label htmlFor={`corr-inc-${p.ref_code}`} className="block font-medium mb-0.5">
                        Inclusion status
                      </label>
                      <select
                        id={`corr-inc-${p.ref_code}`}
                        value={corrInclusion}
                        onChange={(e) =>
                          setCorrInclusion(
                            e.target.value as "" | "included" | "excluded" | "uncertain"
                          )
                        }
                        className="w-full rounded border border-slate-300 bg-white px-2 py-1"
                      >
                        <option value="included">Included (relevant)</option>
                        <option value="excluded">Excluded</option>
                        <option value="uncertain">Uncertain</option>
                      </select>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor={`corr-pay-${p.ref_code}`} className="block font-medium mb-0.5">
                          Annual pay ({currency}, optional)
                        </label>
                        <input
                          id={`corr-pay-${p.ref_code}`}
                          type="number"
                          min={1}
                          value={corrAnnualPay}
                          onChange={(e) => setCorrAnnualPay(e.target.value)}
                          placeholder="e.g. 150000"
                          className="w-full rounded border border-slate-300 bg-white px-2 py-1 tabular-nums"
                        />
                      </div>
                      <div>
                        <label htmlFor={`corr-skill-${p.ref_code}`} className="block font-medium mb-0.5">
                          Add skills (comma-sep)
                        </label>
                        <input
                          id={`corr-skill-${p.ref_code}`}
                          type="text"
                          value={corrAddSkill}
                          onChange={(e) => setCorrAddSkill(e.target.value)}
                          placeholder="e.g. SQL, dbt"
                          className="w-full rounded border border-slate-300 bg-white px-2 py-1"
                        />
                      </div>
                    </div>

                    <div>
                      <label htmlFor={`corr-src-${p.ref_code}`} className="block font-medium mb-0.5">
                        Source reference (required)
                      </label>
                      <input
                        id={`corr-src-${p.ref_code}`}
                        type="text"
                        required
                        value={corrSourceRef}
                        onChange={(e) => setCorrSourceRef(e.target.value)}
                        className="w-full rounded border border-slate-300 bg-white px-2 py-1"
                      />
                    </div>

                    <div>
                      <label htmlFor={`corr-rsn-${p.ref_code}`} className="block font-medium mb-0.5">
                        Correction reason (required)
                      </label>
                      <input
                        id={`corr-rsn-${p.ref_code}`}
                        type="text"
                        required
                        minLength={5}
                        value={corrReason}
                        onChange={(e) => setCorrReason(e.target.value)}
                        placeholder="Why this classification or pay value was corrected"
                        className="w-full rounded border border-slate-300 bg-white px-2 py-1"
                      />
                    </div>

                    <button
                      type="submit"
                      disabled={submittingCorr}
                      className="w-full rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 text-white font-semibold py-1.5 cursor-pointer"
                    >
                      {submittingCorr ? "Recomputing revision..." : "Save correction & recompute"}
                    </button>
                  </form>
                )}
              </div>
            );
          })}

        {!loading && data && data.items.length === 0 && (
          <p className="text-sm text-slate-500 text-center py-6">
            No postings match the current filter.
          </p>
        )}
      </div>
    </div>
  );

  if (isDesktop) {
    return (
      <aside
        data-evidence-drawer="true"
        aria-labelledby="evidence-drawer-title"
        className="w-[420px] xl:w-[460px] shrink-0 border border-slate-200 rounded-xl shadow-sm overflow-hidden sticky top-20 max-h-[calc(100vh-6rem)]"
      >
        {drawerInner}
      </aside>
    );
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="evidence-drawer-title"
      className="fixed inset-0 z-50 bg-slate-900/50 flex justify-end"
    >
      <div className="w-full max-w-lg h-full bg-white shadow-xl">{drawerInner}</div>
    </div>
  );
}
