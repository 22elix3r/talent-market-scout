"use client";

import { HelpCircle, Send } from "lucide-react";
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
          <HelpCircle className="w-5 h-5 text-[#3730A3]" aria-hidden="true" />
        </div>
        <div>
          <h2 id="clarify-heading" className="text-xl font-bold text-[#0F1D3A]">
            Quick clarification before searching
          </h2>
          <p className="text-sm text-slate-600 mt-0.5">
            No jobs API calls have been made yet. Answer these targeted questions to resume on the
            same research thread.
          </p>
        </div>
      </div>

      {(validationError || error) && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-900"
        >
          {validationError || error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="mt-6 space-y-6">
        {questions.map((q, idx) => {
          const current = answers[q.question_id] || "";
          return (
            <fieldset
              key={q.question_id}
              className="rounded-lg border border-slate-200 p-4 space-y-3"
            >
              <legend className="text-sm font-semibold text-[#0F1D3A] px-1">
                {idx + 1}. {q.prompt}
              </legend>
              {q.rationale && <p className="text-xs text-slate-600">{q.rationale}</p>}

              <div className="flex flex-wrap gap-2">
                {q.options.map((opt) => {
                  const active = current.toLowerCase() === opt.toLowerCase();
                  return (
                    <button
                      key={opt}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setAnswer(q.question_id, opt)}
                      className={`rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors cursor-pointer ${
                        active
                          ? "bg-[#3730A3] text-white border-[#3730A3]"
                          : "bg-white text-[#0F1D3A] border-slate-300 hover:border-[#3730A3] hover:bg-indigo-50"
                      }`}
                    >
                      {opt}
                    </button>
                  );
                })}
              </div>

              {q.allow_free_text && (
                <div>
                  <label
                    htmlFor={`answer-${q.question_id}`}
                    className="block text-xs font-medium text-slate-600 mb-1"
                  >
                    Or type your own answer
                  </label>
                  <input
                    id={`answer-${q.question_id}`}
                    type="text"
                    value={current}
                    onChange={(e) => setAnswer(q.question_id, e.target.value)}
                    placeholder="Type a custom answer or select an option above"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
                  />
                </div>
              )}
            </fieldset>
          );
        })}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            Cancel run
          </button>

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 text-white font-semibold text-sm px-5 py-2.5 cursor-pointer"
          >
            <Send className="w-4 h-4" aria-hidden="true" />
            <span>{submitting ? "Resuming thread..." : "Continue research"}</span>
          </button>
        </div>
      </form>
    </section>
  );
}
