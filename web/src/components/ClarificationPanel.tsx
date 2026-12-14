"use client";

import { ArrowRight } from "lucide-react";
import { useState } from "react";
import type { ClarifyingQuestion, RunDetailResponse } from "@/lib/api-types";

interface ClarificationPanelProps {
  run: RunDetailResponse;
  submitting: boolean;
  error: string | null;
  onSubmitAnswers: (answers: Record<string, string>) => void;
  onCancel: () => void;
}

export function ClarificationPanel({
  run,
  submitting,
  error,
  onSubmitAnswers,
  onCancel,
}: ClarificationPanelProps) {
  const questions: ClarifyingQuestion[] = run.pending_questions || [];
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [validationError, setValidationError] = useState<string | null>(null);

  const constraints = run.constraints || {};
  const roleDisplay = typeof constraints.role === "string" ? constraints.role : "";
  const locationDisplay = typeof constraints.location === "string" ? constraints.location : "";

  function setAnswer(questionId: string, value: string) {
    setAnswers((prev) => ({ ...prev, [questionId]: value }));
    setValidationError(null);
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    for (const q of questions) {
      if (q.required && !(answers[q.question_id] || "").trim()) {
        setValidationError(`Please answer: "${q.prompt}"`);
        return;
      }
    }
    onSubmitAnswers(answers);
  }

  return (
    <section
      aria-labelledby="clarify-heading"
      className="max-w-5xl mx-auto bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div className="rounded-xl bg-[var(--surface-subtle)] px-4 py-3.5 text-sm">
        <span className="block text-[13px] font-medium text-[var(--ink-muted)]">
          Search request
        </span>
        {roleDisplay && locationDisplay ? (
          <p className="mt-1 text-[15px] font-medium text-[var(--ink)]">
            {roleDisplay} <span className="text-[var(--ink-muted)] font-normal">in</span>{" "}
            {locationDisplay}
          </p>
        ) : (
          <p className="mt-1 text-[15px] font-medium text-[var(--ink)]">{run.request_text}</p>
        )}
      </div>

      <div className="prose-measure">
        <h2
          id="clarify-heading"
          className="text-xl sm:text-2xl font-semibold text-[var(--ink)] tracking-[-0.015em]"
        >
          Quick clarification before searching
        </h2>
        <p className="text-[15px] text-[var(--ink-secondary)] mt-1.5 leading-6">
          No job listings have been fetched yet. Answer these targeted questions so the search
          targets the right discipline and market on this same thread.
        </p>
      </div>

      {(validationError || error) && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger-ink)]"
        >
          {validationError || error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-6">
        <div className="divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
          {questions.map((q, idx) => {
            const current = answers[q.question_id] || "";
            return (
              <div key={q.question_id} className="py-5">
                <fieldset className="space-y-3">
                  <legend className="text-base font-medium text-[var(--ink)] float-left w-full mb-1">
                    {idx + 1}. {q.prompt}
                  </legend>
                  <div className="clear-both" />
                  {q.rationale && (
                    <p className="text-sm text-[var(--ink-secondary)] leading-6 !mt-0 prose-measure">
                      {q.rationale}
                    </p>
                  )}

                  <div className="flex flex-wrap gap-2">
                    {q.options.map((opt) => {
                      const active = current.toLowerCase() === opt.toLowerCase();
                      return (
                        <button
                          key={opt}
                          type="button"
                          aria-pressed={active}
                          onClick={() => setAnswer(q.question_id, opt)}
                          className={`h-10 rounded-lg border px-4 text-sm transition-colors duration-150 cursor-pointer ${
                            active
                              ? "bg-[var(--primary)] text-white border-[var(--primary)] font-medium"
                              : "bg-[var(--surface)] text-[var(--ink)] border-[var(--border)] hover:bg-[var(--surface-subtle)] hover:border-[var(--border-strong)]"
                          }`}
                        >
                          {opt}
                        </button>
                      );
                    })}
                  </div>

                  {q.allow_free_text && (
                    <div className="pt-1.5 max-w-xl">
                      <label
                        htmlFor={`answer-${q.question_id}`}
                        className="block text-[13px] font-medium text-[var(--ink-muted)] mb-1.5"
                      >
                        Or enter a specific value
                      </label>
                      <input
                        id={`answer-${q.question_id}`}
                        type="text"
                        value={current}
                        onChange={(e) => setAnswer(q.question_id, e.target.value)}
                        placeholder="Custom answer or select an option above"
                        className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
                      />
                    </div>
                  )}
                </fieldset>
              </div>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
          >
            Cancel run
          </button>

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white font-medium text-sm px-5 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            <span>{submitting ? "Resuming thread..." : "Continue research"}</span>
            <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>
      </form>
    </section>
  );
}
