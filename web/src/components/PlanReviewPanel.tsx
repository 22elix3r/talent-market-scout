"use client";

import { Check, X } from "lucide-react";
import { useState } from "react";
import type { PlanEdit, RunDetailResponse, SearchPlan } from "@/lib/api-types";

interface PlanReviewPanelProps {
  run: RunDetailResponse;
  submitting: boolean;
  error: string | null;
  onSubmitPlan: (edit: PlanEdit) => void;
}

function parseKeywords(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(",")) {
    const cleaned = part.trim();
    if (!cleaned) continue;
    const key = cleaned.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      out.push(cleaned);
    }
  }
  return out.slice(0, 10);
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
  const [includeText, setIncludeText] = useState((plan.include_keywords || []).join(", "));
  const [excludeText, setExcludeText] = useState((plan.exclude_keywords || []).join(", "));
  const [inlineError, setInlineError] = useState<string | null>(null);

  const initialInclude = (plan.include_keywords || []).join(", ");
  const initialExclude = (plan.exclude_keywords || []).join(", ");

  const edited =
    primaryQuery.trim() !== plan.primary_query ||
    variantsText.trim() !== plan.title_variants.join(", ") ||
    locationDisplay.trim() !== plan.location_display ||
    lookbackDays !== plan.lookback_days ||
    targetPostings !== plan.target_relevant_postings ||
    maxCalls !== plan.max_provider_calls ||
    lockLookback !== Boolean(plan.lookback_locked) ||
    includeText.trim() !== initialInclude ||
    excludeText.trim() !== initialExclude;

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
          include_keywords: parseKeywords(includeText),
          exclude_keywords: parseKeywords(excludeText),
        }
      : { action: "approve" };

    onSubmitPlan(edit);
  }

  return (
    <section
      aria-labelledby="plan-review-heading"
      className="max-w-5xl mx-auto bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div className="rounded-xl bg-[var(--surface-subtle)] px-4 py-3.5 text-sm">
        <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
          Original request
        </span>
        <p className="mt-1 text-[15px] font-medium text-[var(--ink)]">{run.request_text}</p>
      </div>

      <div className="prose-measure">
        <h2
          id="plan-review-heading"
          className="text-xl sm:text-2xl font-semibold text-[var(--ink)] tracking-[-0.015em]"
        >
          Review &amp; approve search plan
        </h2>
        <p className="text-[15px] text-[var(--ink-secondary)] mt-1.5 leading-6">
          Every provider call stays constrained to this approved scope. Changing the location
          recalculates dependent queries automatically.
        </p>
      </div>

      {(inlineError || error) && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger-ink)]"
        >
          {inlineError || error}
        </div>
      )}

      <form onSubmit={handleApprove} className="space-y-5">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="plan-primary-query"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Primary role query (Source search)
            </label>
            <input
              id="plan-primary-query"
              type="text"
              value={primaryQuery}
              onChange={(e) => setPrimaryQuery(e.target.value)}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div>
            <label
              htmlFor="plan-location"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Geographic scope (Source search)
            </label>
            <input
              id="plan-location"
              type="text"
              value={locationDisplay}
              onChange={(e) => setLocationDisplay(e.target.value)}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="plan-variants"
            className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
          >
            Approved title variants (comma-separated, max 5)
          </label>
          <input
            id="plan-variants"
            type="text"
            value={variantsText}
            onChange={(e) => setVariantsText(e.target.value)}
            className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label
              htmlFor="plan-lookback"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Lookback window (1–60 days)
            </label>
            <input
              id="plan-lookback"
              type="number"
              min={1}
              max={60}
              value={lookbackDays}
              onChange={(e) => setLookbackDays(Number(e.target.value))}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm tabular-nums text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div>
            <label
              htmlFor="plan-target"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Target relevant ads
            </label>
            <input
              id="plan-target"
              type="number"
              min={5}
              max={250}
              value={targetPostings}
              onChange={(e) => setTargetPostings(Number(e.target.value))}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm tabular-nums text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div>
            <label
              htmlFor="plan-budget"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Provider call budget
            </label>
            <input
              id="plan-budget"
              type="number"
              min={1}
              max={12}
              value={maxCalls}
              onChange={(e) => setMaxCalls(Number(e.target.value))}
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm tabular-nums text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="plan-include-kw"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Must-include keywords (Local evidence filter)
            </label>
            <input
              id="plan-include-kw"
              type="text"
              value={includeText}
              onChange={(e) => setIncludeText(e.target.value)}
              placeholder="e.g. Python, SQL (comma-separated)"
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div>
            <label
              htmlFor="plan-exclude-kw"
              className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
            >
              Exclude keywords (Local evidence filter)
            </label>
            <input
              id="plan-exclude-kw"
              type="text"
              value={excludeText}
              onChange={(e) => setExcludeText(e.target.value)}
              placeholder="e.g. intern, sales, contract (comma-separated)"
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>
        </div>

        <label className="inline-flex items-center gap-2.5 text-sm text-[var(--ink-secondary)] cursor-pointer">
          <input
            type="checkbox"
            checked={lockLookback}
            onChange={(e) => setLockLookback(e.target.checked)}
            className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
          />
          <span>Lock date window (do not widen to 60 days if sample is sparse)</span>
        </label>

        {plan.permitted_expansions && plan.permitted_expansions.length > 0 && (
          <div className="rounded-xl bg-[var(--surface-subtle)] p-4 text-sm text-[var(--ink-secondary)] space-y-2">
            <p className="font-medium text-[var(--ink)]">
              Permitted bounded expansions (max 2)
            </p>
            <ul className="list-disc pl-5 space-y-1 text-[13px]">
              {plan.permitted_expansions.map((exp) => (
                <li key={exp}>{exp}</li>
              ))}
            </ul>
          </div>
        )}

        {edited && (
          <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-3 text-sm text-[var(--accent)]">
            Plan edits detected — your modifications will be recorded in the final brief&apos;s run
            notes.
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-[var(--hairline)]">
          <button
            type="button"
            disabled={submitting}
            onClick={() => onSubmitPlan({ action: "cancel" })}
            className="inline-flex items-center gap-2 h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
          >
            <X className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Cancel</span>
          </button>

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white font-medium text-sm px-5 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            <Check className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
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
