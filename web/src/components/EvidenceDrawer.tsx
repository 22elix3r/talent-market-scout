"use client";

import { ExternalLink, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type {
  CorrectionItem,
  EvidencePageResponse,
  MarketBrief,
} from "@/lib/api-types";
import {
  formatMoneyExact,
  formatShortDate,
  humanizeInclusion,
  statusTextClasses,
} from "@/lib/format";
import { useModalDialog } from "@/lib/useModalDialog";

interface EvidenceDrawerProps {
  runId: string;
  revisionNumber: number;
  currency: "INR" | "USD" | "GBP" | "CAD" | "AUD";
  factId: string | null;
  initialStatus?: string;
  open: boolean;
  sampleId?: string | null;
  onClose: () => void;
  onRevisionCreated: (newBrief: MarketBrief) => void;
}

interface ScopedEvidence {
  runId: string;
  revisionNumber: number;
  factId: string | null;
  statusFilter: string;
  data: EvidencePageResponse;
}

interface PostingItem {
  posting_id: string;
  ref_code: string;
  provider?: string;
  title: string;
  employer?: string | null;
  location?: string | null;
  created_at_utc?: string | null;
  first_seen_at_utc?: string | null;
  updated_at_utc?: string | null;
  redirect_url?: string | null;
  source_vendor?: string | null;
  source_posting_id?: string | null;
  source_attribution_text?: string | null;
  source_attribution_url?: string | null;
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
  initialStatus = "all",
  open,
  sampleId = null,
  onClose,
  onRevisionCreated,
}: EvidenceDrawerProps) {
  const [statusFilter, setStatusFilter] = useState<string>(initialStatus);
  const [searchQuery, setSearchQuery] = useState("");
  const [evidenceState, setEvidenceState] = useState<ScopedEvidence | null>(null);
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
  const mobileDialogRef = useRef<HTMLDivElement | null>(null);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  // Reset filter and open editor when switching inspected fact, initialStatus, or revision
  useEffect(() => {
    setStatusFilter(initialStatus || "all");
    setSearchQuery("");
    setEditingPostingId(null);
    setCorrError(null);
  }, [runId, factId, revisionNumber, initialStatus]);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const update = () => setIsDesktop(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  // Modal focus trap + scroll lock for mobile dialog only (desktop stays non-modal)
  useModalDialog({
    active: open && !isDesktop,
    containerRef: mobileDialogRef,
    initialFocusRef: closeBtnRef,
    restoreFocus: false,
    onClose,
  });

  // Non-modal desktop keyboard behavior: focus close on open and dismiss on Escape
  useEffect(() => {
    if (!open || !isDesktop) return;
    closeBtnRef.current?.focus();
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onCloseRef.current();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, isDesktop]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    const req = sampleId
      ? scoutApi.getLiveSampleEvidence(sampleId, {
          factId: factId || undefined,
          status: statusFilter,
          offset: 0,
          limit: 100,
        })
      : scoutApi.getEvidence(runId, revisionNumber, {
          factId: factId || undefined,
          status: statusFilter,
          offset: 0,
          limit: 100,
        });
    req
      .then((res) => {
        if (!cancelled) {
          setEvidenceState({
            runId,
            revisionNumber,
            factId,
            statusFilter,
            data: res,
          });
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ScoutApiError ? err.message : "Failed to load evidence");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, runId, revisionNumber, factId, statusFilter, sampleId]);

  const data =
    evidenceState &&
    evidenceState.runId === runId &&
    evidenceState.revisionNumber === revisionNumber &&
    evidenceState.factId === factId &&
    evidenceState.statusFilter === statusFilter
      ? evidenceState.data
      : null;

  const filteredItems = useMemo(() => {
    const items = (data?.items || []) as unknown as PostingItem[];
    const q = searchQuery.trim().toLowerCase();
    if (!q) return items;
    return items.filter((p) => {
      const hay = [
        p.ref_code,
        p.title,
        p.employer,
        p.location,
        p.inclusion_reason,
        p.pay_exclusion_reason,
        p.selected_fact_exclusion,
        ...(p.extracted_skills || []),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }, [data, searchQuery]);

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
      setCorrError(
        err instanceof ScoutApiError ? err.message : "Failed to create corrected revision"
      );
    } finally {
      setSubmittingCorr(false);
    }
  }

  const drawerInner = (
    <div className="flex flex-col h-full bg-[var(--surface)]">
      {/* Drawer Header */}
      <div className="shrink-0 flex items-start justify-between gap-3 px-5 py-4 border-b border-[var(--hairline)]">
        <div className="min-w-0">
          <span className="block text-[13px] font-mono-code text-[var(--ink-muted)]">
            Evidence inspector · v{revisionNumber}
            {sampleId ? " · Read-only sample" : ""}
          </span>
          <h2
            id="evidence-drawer-title"
            className="text-base font-semibold text-[var(--ink)] mt-1 leading-snug"
          >
            {fact?.label || "All observed postings & exclusions"}
          </h2>
        </div>
        <button
          ref={closeBtnRef}
          type="button"
          onClick={onClose}
          aria-label="Close evidence inspector"
          className="h-9 w-9 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 shrink-0 cursor-pointer"
        >
          <X className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
        </button>
      </div>

      {/* Method & Summary */}
      {fact && (
        <div className="shrink-0 px-5 py-4 bg-[var(--canvas)] border-b border-[var(--hairline)] text-[13px] space-y-1.5">
          <p className="font-semibold text-[var(--ink)] text-sm leading-5">
            {fact.value_display}
          </p>
          <p className="text-[var(--ink-secondary)] leading-5">
            <span className="font-medium text-[var(--ink-muted)]">Method:</span> {fact.formula}
          </p>
          {fact.normalization_notes && fact.normalization_notes.length > 0 && (
            <p className="text-[var(--ink-secondary)] leading-5">
              <span className="font-medium text-[var(--ink-muted)]">Normalization:</span>{" "}
              {fact.normalization_notes.join(" ")}
            </p>
          )}
          <p className="text-[var(--ink-muted)] font-mono-code tabular-nums pt-0.5">
            {fact.supporting_posting_ids?.length ?? 0} supporting · {data?.total_count ?? 0} inspected
          </p>
        </div>
      )}

      {/* Status Filter + Local Search */}
      <div className="shrink-0 px-5 py-3 border-b border-[var(--hairline)] space-y-2.5">
        <div className="overflow-x-auto">
          <div
            role="group"
            aria-label="Filter postings by status"
            className="inline-flex items-center rounded-lg bg-[var(--surface-subtle)] p-1 gap-0.5 min-w-full"
          >
            {STATUS_TABS.map((t) => {
              const active = statusFilter === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setStatusFilter(t.id)}
                  className={`flex-1 h-8 rounded-md px-2.5 text-[13px] whitespace-nowrap transition-colors duration-150 cursor-pointer ${
                    active
                      ? "bg-[var(--surface)] text-[var(--ink)] font-medium shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                  }`}
                >
                  {t.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="relative">
          <Search
            className="w-4 h-4 text-[var(--ink-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
            strokeWidth={1.5}
            aria-hidden="true"
          />
          <input
            type="search"
            aria-label="Filter visible evidence records"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter by title, employer, skill, or exclusion reason"
            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] pl-9 pr-3 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
          />
        </div>
      </div>

      {/* Posting Records */}
      <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-5">
        {loading && (
          <p className="text-sm text-[var(--ink-muted)] py-6">Loading supporting records…</p>
        )}
        {error && (
          <p
            role="alert"
            className="my-4 text-sm text-[var(--danger-ink)] bg-[var(--danger-bg)] border border-[var(--danger-border)] rounded-lg p-3"
          >
            {error}
          </p>
        )}

        {!loading && data && filteredItems.length > 0 && (
          <>
            {searchQuery.trim() && (
              <p className="text-[13px] text-[var(--ink-muted)] pt-3">
                Showing {filteredItems.length} of {data.items.length} loaded records
              </p>
            )}
            <div className="divide-y divide-[var(--hairline)]">
              {filteredItems.map((p) => {
                const isEditing = editingPostingId === p.posting_id;

                return (
                  <div key={p.posting_id} className="py-4 text-[13px] space-y-2.5">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-baseline gap-2">
                          <span className="font-mono-code font-semibold text-[var(--accent)] shrink-0">
                            {p.ref_code}
                          </span>
                          <span className="font-semibold text-[var(--ink)] text-sm leading-snug">
                            {p.title}
                          </span>
                        </div>
                        <p className="text-[13px] text-[var(--ink-muted)] mt-1 leading-5">
                          {p.employer || "Employer undisclosed"} · {p.location || "Location N/A"} ·{" "}
                          {p.created_at_utc
                            ? `Published ${formatShortDate(p.created_at_utc)}`
                            : "Published date undisclosed"}
                          {p.first_seen_at_utc
                            ? ` · First seen ${formatShortDate(p.first_seen_at_utc)}`
                            : ""}
                          {p.source_vendor ? ` · via ${p.source_vendor}` : ""}
                        </p>
                      </div>
                      <span
                        className={`text-[13px] font-medium shrink-0 pt-0.5 ${statusTextClasses(
                          p.inclusion_status
                        )}`}
                      >
                        {humanizeInclusion(p.inclusion_status)}
                      </span>
                    </div>

                    {/* Pay normalization strip (suppressed for unprocessed rows so one clear reason shows) */}
                    {p.inclusion_status === "unprocessed" ? (
                      <div className="rounded-lg bg-[var(--warn-bg)] border border-[var(--warn-border)] px-3.5 py-2.5 text-[13px] text-[var(--warn-ink)]">
                        Not analyzed — relevance, pay, and skill extraction did not complete for
                        this posting.
                      </div>
                    ) : (
                      <div className="rounded-lg bg-[var(--surface-subtle)] px-3.5 py-2.5 space-y-1 tabular-nums">
                        <p className="text-[var(--ink)] font-mono-code text-[13px]">
                          {p.original_pay_display || "Pay not disclosed"}
                          {p.normalized_annual_pay
                            ? ` → ${formatMoneyExact(p.normalized_annual_pay, p.pay_currency || currency)}/yr`
                            : ""}
                        </p>
                        {p.pay_normalization_method && (
                          <p className="text-[13px] text-[var(--ink-muted)]">
                            {p.pay_normalization_method}
                          </p>
                        )}
                        {(p.selected_fact_exclusion || p.pay_exclusion_reason) && (
                          <p className="text-[13px] font-medium text-[var(--warn-ink)]">
                            Excluded: {p.selected_fact_exclusion || p.pay_exclusion_reason}
                          </p>
                        )}
                      </div>
                    )}

                    {p.extracted_skills && p.extracted_skills.length > 0 && (
                      <p className="text-[13px] text-[var(--ink-secondary)] leading-5">
                        <span className="font-medium text-[var(--ink-muted)]">Skills:</span>{" "}
                        {p.extracted_skills.join(" · ")}
                      </p>
                    )}

                    <p className="text-[13px] text-[var(--ink-secondary)] leading-5">
                      {p.inclusion_reason}
                    </p>

                    {p.snippet_expired ? (
                      <p className="text-[13px] text-[var(--warn-ink)]">
                        Source snippet expired under retention policy.
                      </p>
                    ) : (
                      p.snippet_excerpt && (
                        <p className="text-[13px] text-[var(--ink-muted)] leading-5">
                          {p.snippet_excerpt}
                        </p>
                      )
                    )}

                    {p.analyst_overridden && p.analyst_override_note && (
                      <p className="rounded-lg bg-[var(--accent-soft)] px-3 py-2 text-[13px] text-[var(--accent)]">
                        Analyst correction: {p.analyst_override_note}
                      </p>
                    )}

                    {p.source_attribution_text && (
                      <p className="text-[13px] text-[var(--ink-muted)]">
                        Source attribution:{" "}
                        {p.source_attribution_url ? (
                          <a
                            href={p.source_attribution_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="underline hover:text-[var(--ink)]"
                          >
                            {p.source_attribution_text}
                          </a>
                        ) : (
                          p.source_attribution_text
                        )}
                      </p>
                    )}

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      {p.redirect_url ? (
                        <a
                          href={p.redirect_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 text-[13px] text-[var(--accent)] hover:text-[var(--accent-hover)] font-medium transition-colors duration-150"
                        >
                          <span>Open external listing</span>
                          <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                        </a>
                      ) : (
                        <span className="text-[13px] text-[var(--ink-muted)]">No external URL</span>
                      )}

                      {!sampleId && p.inclusion_status !== "duplicate" && (
                        <button
                          type="button"
                          onClick={() => {
                            if (isEditing) {
                              setEditingPostingId(null);
                            } else {
                              setEditingPostingId(p.posting_id);
                              setCorrInclusion(
                                p.inclusion_status === "unprocessed"
                                  ? "included"
                                  : (p.inclusion_status as "included" | "excluded" | "uncertain")
                              );
                              setCorrSourceRef(p.ref_code);
                              setCorrReason("");
                              setCorrAnnualPay("");
                              setCorrAddSkill("");
                              setCorrError(null);
                            }
                          }}
                          className="text-[13px] font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
                        >
                          {isEditing ? "Cancel edit" : "Correct record"}
                        </button>
                      )}
                    </div>

                    {/* Inline Human Correction Form */}
                    {isEditing && (
                      <form
                        onSubmit={submitCorrection}
                        className="mt-3 rounded-xl bg-[var(--canvas)] border border-[var(--hairline)] p-4 space-y-3"
                      >
                        <p className="text-sm font-semibold text-[var(--ink)]">
                          Recompute new revision from analyst correction
                        </p>
                        {corrError && (
                          <p className="text-[13px] text-[var(--danger-ink)] font-medium">
                            {corrError}
                          </p>
                        )}

                        <div>
                          <label
                            htmlFor={`corr-inc-${p.ref_code}`}
                            className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1"
                          >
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
                            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)]"
                          >
                            <option value="included">Included (relevant)</option>
                            <option value="excluded">Excluded</option>
                            <option value="uncertain">Uncertain</option>
                          </select>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                          <div>
                            <label
                              htmlFor={`corr-pay-${p.ref_code}`}
                              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1"
                            >
                              Annual pay ({currency})
                            </label>
                            <input
                              id={`corr-pay-${p.ref_code}`}
                              type="number"
                              min={1}
                              value={corrAnnualPay}
                              onChange={(e) => setCorrAnnualPay(e.target.value)}
                              placeholder="150000"
                              className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm tabular-nums text-[var(--ink)]"
                            />
                          </div>
                          <div>
                            <label
                              htmlFor={`corr-skill-${p.ref_code}`}
                              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1"
                            >
                              Add skills
                            </label>
                            <input
                              id={`corr-skill-${p.ref_code}`}
                              type="text"
                              value={corrAddSkill}
                              onChange={(e) => setCorrAddSkill(e.target.value)}
                              placeholder="SQL, dbt"
                              className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)]"
                            />
                          </div>
                        </div>

                        <div>
                          <label
                            htmlFor={`corr-src-${p.ref_code}`}
                            className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1"
                          >
                            Source reference
                          </label>
                          <input
                            id={`corr-src-${p.ref_code}`}
                            type="text"
                            required
                            value={corrSourceRef}
                            onChange={(e) => setCorrSourceRef(e.target.value)}
                            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)]"
                          />
                        </div>

                        <div>
                          <label
                            htmlFor={`corr-rsn-${p.ref_code}`}
                            className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1"
                          >
                            Correction reason
                          </label>
                          <input
                            id={`corr-rsn-${p.ref_code}`}
                            type="text"
                            required
                            minLength={5}
                            value={corrReason}
                            onChange={(e) => setCorrReason(e.target.value)}
                            placeholder="Why this classification or pay value was corrected"
                            className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-sm text-[var(--ink)]"
                          />
                        </div>

                        <button
                          type="submit"
                          disabled={submittingCorr}
                          className="w-full h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white text-sm font-medium transition-colors duration-150 cursor-pointer"
                        >
                          {submittingCorr ? "Recomputing revision..." : "Save correction & recompute"}
                        </button>
                      </form>
                    )}
                  </div>
                );
              })}
            </div>
          </>
        )}

        {!loading && data && filteredItems.length === 0 && (
          <p className="text-sm text-[var(--ink-muted)] text-center py-8">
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
        style={{
          top: "calc(var(--sticky-offset, 108px) + 16px)",
          maxHeight: "calc(100vh - var(--sticky-offset, 108px) - 32px)",
        }}
        className="w-[440px] xl:w-[500px] 2xl:w-[560px] shrink-0 border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] overflow-hidden sticky"
      >
        {drawerInner}
      </aside>
    );
  }

  return (
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="fixed inset-0 z-50 bg-slate-950/40 flex justify-end overflow-hidden"
    >
      <div
        ref={mobileDialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="evidence-drawer-title"
        tabIndex={-1}
        className="w-full max-w-xl h-full bg-[var(--surface)] shadow-[var(--shadow-float)] focus:outline-none"
      >
        {drawerInner}
      </div>
    </div>
  );
}
