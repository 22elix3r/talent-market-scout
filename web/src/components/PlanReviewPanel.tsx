"use client";

import { CheckCircle2, ClipboardList, XCircle } from "lucide-react";
import { useState } from "react";
import type { PlanEdit, RunDetailResponse, SearchPlan } from "@/lib/api-types";

interface PlanReviewPanelProps {
  run: RunDetailResponse;
  submitting: boolean;
  error: string | null;
  onSubmitPlan: (edit: PlanEdit) => void;
}

export function PlanReviewPanel({
  run,
  submitting,
  error,
  onSubmitPlan,
}: PlanReviewPanelProps) {
  const plan = run.proposed_plan as SearchPlan;
  const [primaryQuery, setPrimaryQuery] = useState(plan.primary_query);
  const [variantsText, setVariantsText] = useState(plan.title_variants.join(", "));
  const [locationDisplay, setLocationDisplay] = useState(plan.location_display);
  const [lookbackDays, setLookbackDays] = useState<number>(plan.lookback_days ?? 30);
  const [targetPostings, setTargetPostings] = useState<number>(
    plan.target_relevant_postings ?? 40
  );
  const [maxCalls, setMaxCalls] = useState<number>(plan.max_provider_calls ?? 6);
  const [lockLookback, setLockLookback] = useState(Boolean(plan.lookback_locked));
  const [inlineError, setInlineError] = useState<string | null>(null);

  const edited =
    primaryQuery.trim() !== plan.primary_query ||
    variantsText.trim() !== plan.title_variants.join(", ") ||
    locationDisplay.trim() !== plan.location_display ||
    lookbackDays !== plan.lookback_days ||
    targetPostings !== plan.target_relevant_postings ||
    maxCalls !== plan.max_provider_calls ||
    lockLookback !== Boolean(plan.lookback_locked);

  function handleApprove(e: React.FormEvent) {
    e.preventDefault();
    setInlineError(null);
    const variants = variantsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (primaryQuery.trim().length < 2) {
      setInlineError("Primary query must be at least 2 characters.");
      return;
    }
    if (variants.length === 0 || variants.length > 5) {
      setInlineError("Provide between 1 and 5 comma-separated title variants.");
      return;
    }
    if (lookbackDays < 1 || lookbackDays > 60) {
      setInlineError("Lookback window must be between 1 and 60 days.");
      return;
    }
    if (targetPostings < 5 || targetPostings > 250) {
      setInlineError("Target relevant postings must be between 5 and 250.");
      return;
    }

    const edit: PlanEdit = edited
      ? {
          action: "edit_and_approve",
          primary_query: primaryQuery.trim(),
          title_variants: variants,
          location_display: locationDisplay.trim(),
          lookback_days: lookbackDays,
          target_relevant_postings: targetPostings,
          max_provider_calls: maxCalls,
          lock_lookback: lockLookback,
        }
      : { action: "approve" };

    onSubmitPlan(edit);
  }

  return (
    <section
      aria-labelledby="plan-review-heading"
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8"
    >
      <div className="mb-5 rounded-lg bg-slate-50 border border-slate-200 px-4 py-3 text-sm">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Original request
        </span>
        <p className="mt-0.5 font-medium text-[#0F1D3A]">{run.request_text}</p>
      </div>

      <div className="flex items-start gap-3">
        <div className="w-9 h-9 rounded-lg bg-indigo-50 border border-indigo-200 flex items-center justify-center shrink-0">
          <ClipboardList className="w-5 h-5 text-[#3730A3]" aria-hidden="true" />
        </div>
        <div>
          <h2 id="plan-review-heading" className="text-xl font-bold text-[#0F1D3A]">
            Review & approve search plan
          </h2>
          <p className="text-sm text-slate-600 mt-0.5">
            Every provider call is strictly constrained to this approved scope. Changing the
            location invalidates dependent queries automatically.
          </p>
        </div>
      </div>

      {(inlineError || error) && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-900"
        >
          {inlineError || error}
        </div>
      )}

      <form onSubmit={handleApprove} className="mt-6 space-y-5">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="plan-primary-query" className="block text-xs font-semibold text-slate-700 mb-1">
              Primary role query
            </label>
            <input
              id="plan-primary-query"
              type="text"
              value={primaryQuery}
              onChange={(e) => setPrimaryQuery(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
            />
          </div>

          <div>
            <label htmlFor="plan-location" className="block text-xs font-semibold text-slate-700 mb-1">
              Geographic scope (India or US)
            </label>
            <input
              id="plan-location"
              type="text"
              value={locationDisplay}
              onChange={(e) => setLocationDisplay(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
            />
          </div>
        </div>

        <div>
          <label htmlFor="plan-variants" className="block text-xs font-semibold text-slate-700 mb-1">
            Approved title variants (comma-separated, max 5)
          </label>
          <input
            id="plan-variants"
            type="text"
            value={variantsText}
            onChange={(e) => setVariantsText(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label htmlFor="plan-lookback" className="block text-xs font-semibold text-slate-700 mb-1">
              Lookback window (days)
            </label>
            <input
              id="plan-lookback"
              type="number"
              min={1}
              max={60}
              value={lookbackDays}
              onChange={(e) => setLookbackDays(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums text-[#0F1D3A]"
            />
          </div>

          <div>
            <label htmlFor="plan-target" className="block text-xs font-semibold text-slate-700 mb-1">
              Target relevant ads
            </label>
            <input
              id="plan-target"
              type="number"
              min={5}
              max={250}
              value={targetPostings}
              onChange={(e) => setTargetPostings(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums text-[#0F1D3A]"
            />
          </div>

          <div>
            <label htmlFor="plan-budget" className="block text-xs font-semibold text-slate-700 mb-1">
              Provider call budget
            </label>
            <input
              id="plan-budget"
              type="number"
              min={1}
              max={12}
              value={maxCalls}
              onChange={(e) => setMaxCalls(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums text-[#0F1D3A]"
            />
          </div>
        </div>

        <label className="inline-flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
          <input
            type="checkbox"
            checked={lockLookback}
            onChange={(e) => setLockLookback(e.target.checked)}
            className="rounded border-slate-300"
          />
          <span>Lock date window (do not widen to 60 days if sample is sparse)</span>
        </label>

        {plan.permitted_expansions && plan.permitted_expansions.length > 0 && (
          <div className="rounded-lg bg-slate-50 border border-slate-200 p-4 text-xs text-slate-700">
            <p className="font-semibold text-[#0F1D3A] mb-1">
              Permitted bounded expansions (max 2)
            </p>
            <ul className="list-disc pl-4 space-y-1">
              {plan.permitted_expansions.map((exp) => (
                <li key={exp}>{exp}</li>
              ))}
            </ul>
          </div>
        )}

        {edited && (
          <div className="rounded-lg bg-indigo-50 border border-indigo-200 px-4 py-2.5 text-xs text-indigo-950">
            Plan edits detected — your modifications will be recorded in the final brief&apos;s run
            notes.
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
          <button
            type="button"
            disabled={submitting}
            onClick={() => onSubmitPlan({ action: "cancel" })}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <XCircle className="w-4 h-4" aria-hidden="true" />
            <span>Cancel</span>
          </button>

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 text-white font-semibold text-sm px-5 py-2.5 cursor-pointer"
          >
            <CheckCircle2 className="w-4 h-4" aria-hidden="true" />
            <span>
              {submitting
                ? "Starting search..."
                : edited
                  ? "Save edits & start search"
                  : "Approve & start search"}
            </span>
          </button>
        </div>
      </form>
    </section>
  );
}
