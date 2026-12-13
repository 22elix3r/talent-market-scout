"use client";

import { AlertTriangle, ArrowRight, Globe, Shield, Sparkles } from "lucide-react";
import { useState } from "react";
import type { PublicConfigResponse } from "@/lib/api-client";
import type { CreateRunRequest, PreferenceSet } from "@/lib/api-types";

interface RequestFormProps {
  config: PublicConfigResponse | null;
  preferences: PreferenceSet | null;
  initialRequestText?: string;
  submitting: boolean;
  error: string | null;
  onSubmit: (payload: CreateRunRequest) => void;
}

const EXAMPLES = [
  {
    label: "Data Analyst, Bangalore",
    subtitle: "Clear intake · resolves Bangalore → Bengaluru, India (INR) and runs directly",
    text: "Data Analyst, Bangalore",
  },
  {
    label: "Engineer, Texas",
    subtitle: "Ambiguous intake · pauses to ask engineering discipline & statewide vs city",
    text: "Engineer, Texas",
  },
];

export function RequestForm({
  config,
  preferences,
  initialRequestText = "",
  submitting,
  error,
  onSubmit,
}: RequestFormProps) {
  const [requestText, setRequestText] = useState(initialRequestText);
  const [seniority, setSeniority] = useState<NonNullable<CreateRunRequest["seniority"]>>("any");
  const [workMode, setWorkMode] = useState<NonNullable<CreateRunRequest["work_mode"]>>("any");
  const [currency, setCurrency] = useState<"" | "INR" | "USD" | "GBP" | "CAD" | "AUD">("");
  const [lookbackDays, setLookbackDays] = useState<string>("");
  const [reviewPlan, setReviewPlan] = useState<boolean>(
    Boolean(preferences?.remember_review_plan && preferences.review_plan_before_search)
  );
  const [mode, setMode] = useState<"offline_demo" | "live_research">("offline_demo");
  const [liveAck, setLiveAck] = useState(false);

  const liveReady = Boolean(config?.modes.live_research.ready);
  const liveProviderMap: Record<string, string> = {
    gemini: "Google Gemini",
    anthropic: "Anthropic Claude",
    openai: "OpenAI",
    groq: "Groq",
  };
  const liveLlmName =
    liveProviderMap[config?.modes.live_research.llm_provider ?? "gemini"] ?? "Configured LLM";

  function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!requestText.trim()) return;

    const payload: CreateRunRequest = {
      request_text: requestText.trim(),
      seniority,
      work_mode: workMode,
      currency: currency === "" ? null : currency,
      lookback_days: lookbackDays ? Number(lookbackDays) : null,
      review_plan_before_search: reviewPlan,
      mode,
      live_disclosure_acknowledged: mode === "live_research" ? liveAck : false,
      idempotency_key: `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
    };
    onSubmit(payload);
  }

  return (
    <section
      aria-labelledby="request-heading"
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8"
    >
      <div className="max-w-3xl">
        <h1 id="request-heading" className="text-2xl font-bold text-[#0F1D3A] tracking-tight">
          Build a client-ready talent market brief
        </h1>
        <p className="mt-1.5 text-sm text-slate-600">
          Enter a role and location across India, the United States, UK, Canada, or Australia. Every
          demand count, pay band, and skill ranking links directly back to the underlying job
          postings and exclusions.
        </p>
      </div>

      {/* Explicit Mode Switcher */}
      <div className="mt-6 grid grid-cols-1 md:grid-cols-2 gap-3" role="radiogroup" aria-label="Execution mode">
        <button
          type="button"
          role="radio"
          aria-checked={mode === "offline_demo"}
          onClick={() => setMode("offline_demo")}
          className={`text-left rounded-lg border p-3.5 transition-colors cursor-pointer ${
            mode === "offline_demo"
              ? "border-[#3730A3] bg-[#EEF2FF]/70"
              : "border-slate-200 bg-white hover:bg-slate-50"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-[#0F1D3A]">
              <Shield className="w-4 h-4 text-[#3730A3]" aria-hidden="true" />
              Offline Demo
            </span>
            <span className="text-xs font-medium text-indigo-900 bg-white border border-indigo-200 rounded-full px-2 py-0.5">
              Zero keys · Local only
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Deterministic synthetic job postings through the complete LangGraph workflow,
            PostgreSQL checkpoints, pause/resume protocol and exports. Zero outbound traffic.
          </p>
        </button>

        <button
          type="button"
          role="radio"
          aria-checked={mode === "live_research"}
          onClick={() => setMode("live_research")}
          className={`text-left rounded-lg border p-3.5 transition-colors cursor-pointer ${
            mode === "live_research"
              ? "border-emerald-700 bg-emerald-50/70"
              : "border-slate-200 bg-white hover:bg-slate-50"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-[#0F1D3A]">
              <Globe className="w-4 h-4 text-emerald-700" aria-hidden="true" />
              Live Research
            </span>
            <span
              className={`text-xs font-medium rounded-full border px-2 py-0.5 ${
                liveReady
                  ? "bg-emerald-100 text-emerald-900 border-emerald-300"
                  : "bg-slate-100 text-slate-700 border-slate-300"
              }`}
            >
              {liveReady ? "Keys ready" : "Keys not configured"}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Sends approved search terms to Adzuna and minimized inputs to {liveLlmName}. Never
            silently switches to fixtures if a live provider fails.
          </p>
        </button>
      </div>

      {/* Live Privacy & Spend Disclosure */}
      {mode === "live_research" && (
        <div className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0 text-amber-700" aria-hidden="true" />
            <div className="space-y-2">
              <p className="font-semibold">Live Research outbound disclosure</p>
              <p className="text-xs leading-relaxed">
                This run will send approved job query terms to{" "}
                <strong>Adzuna Search API</strong> and stripped request/snippet fields (with emails
                and phone numbers redacted) to <strong>{liveLlmName}</strong> (
                <code className="font-mono-code">{config?.modes.live_research.model_id}</code>).
                Enforced ceilings: max{" "}
                {config?.modes.live_research.limits.max_rows_per_run ?? 300} rows,{" "}
                {config?.modes.live_research.limits.max_model_calls_per_run ?? 30} model calls, $
                {config?.modes.live_research.limits.max_run_cost_usd ?? 1.5} per run.
              </p>
              {!liveReady && (
                <p className="text-xs font-medium text-rose-800">
                  Live credentials are not currently active in worker configuration. Set{" "}
                  <code className="font-mono-code">SCOUT_ALLOW_LIVE_RESEARCH=true</code> and keys in{" "}
                  <code className="font-mono-code">.env</code>, or switch back to Offline Demo.
                </p>
              )}
              <label className="inline-flex items-center gap-2 text-xs font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={liveAck}
                  onChange={(e) => setLiveAck(e.target.checked)}
                  className="rounded border-amber-500"
                />
                <span>
                  I understand outbound search terms and minimized text will be sent to Adzuna and{" "}
                  {liveLlmName}.
                </span>
              </label>
            </div>
          </div>
        </div>
      )}

      {/* Runnable Examples */}
      <div className="mt-6">
        <span className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
          Try a guided example
        </span>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {EXAMPLES.map((ex) => (
            <button
              key={ex.label}
              type="button"
              onClick={() => setRequestText(ex.text)}
              className="text-left rounded-lg border border-slate-200 hover:border-[#3730A3] hover:bg-slate-50 p-3 transition-colors cursor-pointer"
            >
              <div className="flex items-center gap-1.5 text-sm font-semibold text-[#0F1D3A]">
                <Sparkles className="w-3.5 h-3.5 text-[#3730A3]" aria-hidden="true" />
                <span>{ex.label}</span>
              </div>
              <p className="mt-0.5 text-xs text-slate-600">{ex.subtitle}</p>
            </button>
          ))}
        </div>
        <div className="mt-2.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <span className="font-medium">More global markets:</span>
          {[
            "Software Engineer, London, UK",
            "Data Analyst, Toronto, Canada",
            "DevOps Engineer, Sydney, Australia",
          ].map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={() => setRequestText(preset)}
              className="rounded-full border border-slate-200 bg-slate-50 hover:border-[#3730A3] hover:text-[#3730A3] px-2.5 py-0.5 font-medium text-slate-700 transition-colors cursor-pointer"
            >
              {preset}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-5 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-900"
        >
          {error}
        </div>
      )}

      <form onSubmit={handleFormSubmit} className="mt-6 space-y-5">
        <div>
          <label
            htmlFor="hiring-request-input"
            className="block text-sm font-semibold text-[#0F1D3A] mb-1.5"
          >
            Hiring request (role and location)
          </label>
          <textarea
            id="hiring-request-input"
            rows={3}
            required
            value={requestText}
            onChange={(e) => setRequestText(e.target.value)}
            placeholder="e.g. Data Analyst, Bangalore — or Engineer, Texas"
            className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-base text-[#0F1D3A] placeholder:text-slate-400"
          />
        </div>

        {/* Optional Constraints */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div>
            <label htmlFor="req-seniority" className="block text-xs font-semibold text-slate-700 mb-1">
              Seniority (optional)
            </label>
            <select
              id="req-seniority"
              value={seniority}
              onChange={(e) =>
                setSeniority(e.target.value as NonNullable<CreateRunRequest["seniority"]>)
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
            >
              <option value="any">Any level</option>
              <option value="intern">Intern</option>
              <option value="junior">Junior</option>
              <option value="mid">Mid-level</option>
              <option value="senior">Senior</option>
              <option value="lead">Lead</option>
              <option value="staff">Staff / Principal</option>
              <option value="manager">Manager</option>
            </select>
          </div>

          <div>
            <label htmlFor="req-work-mode" className="block text-xs font-semibold text-slate-700 mb-1">
              Work mode (optional)
            </label>
            <select
              id="req-work-mode"
              value={workMode}
              onChange={(e) =>
                setWorkMode(e.target.value as NonNullable<CreateRunRequest["work_mode"]>)
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
            >
              <option value="any">Any work mode</option>
              <option value="remote">Remote</option>
              <option value="hybrid">Hybrid</option>
              <option value="onsite">On-site</option>
            </select>
          </div>

          <div>
            <label htmlFor="req-currency" className="block text-xs font-semibold text-slate-700 mb-1">
              Currency (optional)
            </label>
            <select
              id="req-currency"
              value={currency}
              onChange={(e) =>
                setCurrency(e.target.value as "" | "INR" | "USD" | "GBP" | "CAD" | "AUD")
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
            >
              <option value="">
                {preferences?.remember_currency && preferences.default_currency
                  ? `Saved preference (${preferences.default_currency})`
                  : "Market default (auto)"}
              </option>
              <option value="INR">INR (₹)</option>
              <option value="USD">USD ($)</option>
              <option value="GBP">GBP (£)</option>
              <option value="CAD">CAD (C$)</option>
              <option value="AUD">AUD (A$)</option>
            </select>
          </div>

          <div>
            <label htmlFor="req-lookback" className="block text-xs font-semibold text-slate-700 mb-1">
              Lookback window (days)
            </label>
            <select
              id="req-lookback"
              value={lookbackDays}
              onChange={(e) => setLookbackDays(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#0F1D3A]"
            >
              <option value="">
                {preferences?.remember_lookback_days && preferences.default_lookback_days
                  ? `Saved preference (${preferences.default_lookback_days}d)`
                  : "Default (30 days)"}
              </option>
              <option value="14">Last 14 days</option>
              <option value="30">Last 30 days</option>
              <option value="45">Last 45 days</option>
              <option value="60">Last 60 days</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 pt-2 border-t border-slate-100">
          <label className="inline-flex items-center gap-2.5 text-sm text-slate-700 cursor-pointer">
            <input
              id="review-plan-toggle"
              type="checkbox"
              checked={reviewPlan}
              onChange={(e) => setReviewPlan(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-[#3730A3]"
            />
            <span>Review search plan before searching</span>
          </label>

          <button
            type="submit"
            disabled={
              submitting ||
              !requestText.trim() ||
              (mode === "live_research" && (!liveAck || !liveReady))
            }
            className="inline-flex items-center gap-2 rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 text-white font-semibold text-sm px-5 py-2.5 transition-colors cursor-pointer"
          >
            <span>{submitting ? "Starting research..." : "Research market"}</span>
            <ArrowRight className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </form>
    </section>
  );
}
