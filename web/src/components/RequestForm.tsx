"use client";

import { AlertTriangle, ArrowLeft, ArrowRight, ArrowUpRight, Globe, Shield } from "lucide-react";
import { useEffect, useState } from "react";
import type { LiveJobsProviderId, PublicConfigResponse } from "@/lib/api-client";
import type { CreateRunRequest, PreferenceSet, ReviewerInviteBudgetSummary } from "@/lib/api-types";

interface RequestFormProps {
  config: PublicConfigResponse | null;
  preferences: PreferenceSet | null;
  initialRequestText?: string;
  defaultMode?: "offline_demo" | "live_research";
  isReviewer?: boolean;
  reviewerInvite?: ReviewerInviteBudgetSummary | null;
  onBackToSample?: () => void;
  submitting: boolean;
  error: string | null;
  onSubmit: (payload: CreateRunRequest) => void;
}

const EXAMPLES = [
  {
    label: "Data Analyst, Bangalore",
    subtitle: "Clear intake · resolves Bangalore to Bengaluru, India (INR) and runs directly",
    text: "Data Analyst, Bangalore",
  },
  {
    label: "Engineer, Texas",
    subtitle: "Ambiguous intake · pauses to confirm discipline and statewide vs city scope",
    text: "Engineer, Texas",
  },
];

const GLOBAL_PRESETS = [
  "Software Engineer, London, UK",
  "Data Analyst, Toronto, Canada",
  "DevOps Engineer, Sydney, Australia",
];

export function RequestForm({
  config,
  preferences,
  initialRequestText = "",
  defaultMode = "offline_demo",
  isReviewer = false,
  reviewerInvite = null,
  onBackToSample,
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
  const [reviewPlanTouched, setReviewPlanTouched] = useState(false);
  const [mode, setMode] = useState<"offline_demo" | "live_research">(defaultMode);
  const [liveProvider, setLiveProvider] = useState<LiveJobsProviderId>("adzuna");
  const [liveProviderTouched, setLiveProviderTouched] = useState(false);
  const [liveAck, setLiveAck] = useState(false);

  useEffect(() => {
    setRequestText(initialRequestText);
  }, [initialRequestText]);

  useEffect(() => {
    setMode(defaultMode);
  }, [defaultMode]);

  useEffect(() => {
    if (!liveProviderTouched && config?.modes.live_research) {
      const live = config.modes.live_research;
      const defaultProv = live.default_live_provider ?? "adzuna";
      if (live.providers?.[defaultProv]?.ready) {
        setLiveProvider(defaultProv);
      } else if (live.providers?.adzuna?.ready) {
        setLiveProvider("adzuna");
      } else if (live.providers?.headcount_labs?.ready) {
        setLiveProvider("headcount_labs");
      } else {
        setLiveProvider(defaultProv);
      }
    }
  }, [config, liveProviderTouched]);

  useEffect(() => {
    if (!reviewPlanTouched && preferences) {
      setReviewPlan(
        Boolean(preferences.remember_review_plan && preferences.review_plan_before_search)
      );
    }
  }, [preferences, reviewPlanTouched]);

  const liveCfg = config?.modes.live_research;
  const anyLiveReady = Boolean(liveCfg?.ready);
  const providerInfos = liveCfg?.providers;
  const selectedProviderInfo = providerInfos?.[liveProvider];
  const selectedProviderReady =
    selectedProviderInfo !== undefined ? selectedProviderInfo.ready : anyLiveReady;
  const selectedProviderLabel =
    selectedProviderInfo?.display_name ??
    (liveProvider === "headcount_labs" ? "Headcount Labs Jobs API" : "Adzuna Jobs API");
  const selectedDestination = selectedProviderInfo?.destination;
  const llmCredentialsReady = liveCfg?.llm_credentials_configured ?? Boolean(liveCfg?.credentials_configured);
  const liveProviderMap: Record<string, string> = {
    gemini: "Google Gemini",
    anthropic: "Anthropic Claude",
    openai: "OpenAI",
    groq: "Groq",
  };
  const liveLlmName =
    liveProviderMap[liveCfg?.llm_provider ?? "gemini"] ?? "Configured LLM";

  function handleSelectLiveProvider(nextProvider: LiveJobsProviderId) {
    setLiveProviderTouched(true);
    if (nextProvider !== liveProvider) {
      setLiveProvider(nextProvider);
      setLiveAck(false);
    }
  }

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
      live_provider: mode === "live_research" ? liveProvider : null,
      live_disclosure_acknowledged: mode === "live_research" ? liveAck : false,
      idempotency_key: `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
    };
    onSubmit(payload);
  }

  const reviewerBudgetExhausted =
    isReviewer && reviewerInvite !== null && reviewerInvite.remaining_live_runs <= 0;
  const displayedExamples = isReviewer ? [EXAMPLES[1], EXAMPLES[0]] : EXAMPLES;

  return (
    <section
      aria-labelledby="request-heading"
      className="max-w-4xl mx-auto bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 space-y-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <h1
            id="request-heading"
            className="text-2xl sm:text-[28px] font-medium text-[var(--ink)] tracking-[-0.02em] leading-tight"
          >
            {isReviewer
              ? "Run a live talent market brief"
              : "Build a client-ready talent market brief"}
          </h1>
          <p className="mt-2 text-sm text-[var(--ink-secondary)] leading-6">
            {isReviewer
              ? "Live Research is preselected with one configured live jobs provider per run. Try “Engineer, Texas” to experience the LangGraph clarification pause and same-thread resume, or enter any custom role and location across IN, US, GB, CA, or AU."
              : "Enter a role and location across India, the United States, UK, Canada, or Australia. Every demand count, pay band, and skill ranking links back to the underlying job postings and exclusions."}
          </p>
        </div>
        {onBackToSample && (
          <button
            type="button"
            onClick={onBackToSample}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors duration-150 shrink-0 cursor-pointer"
          >
            <ArrowLeft className="w-3.5 h-3.5 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Back to completed live brief</span>
          </button>
        )}
      </div>

      {isReviewer && reviewerInvite && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] px-4 py-3 text-xs">
          <div className="text-[var(--ink-secondary)]">
            <span className="font-medium text-[var(--ink)]">Invitation budget ({reviewerInvite.label}):</span>{" "}
            <span className="tabular-nums font-medium text-[var(--ink)]">
              {reviewerInvite.remaining_live_runs} of {reviewerInvite.max_live_runs}
            </span>{" "}
            shared live runs remaining · Runs created here are private to your browser session.
          </div>
          {reviewerBudgetExhausted && (
            <span className="font-medium text-[var(--warn-ink)]">
              Live budget reached — supplied live briefs &amp; Offline Demo remain available
            </span>
          )}
        </div>
      )}

      {/* Explicit Mode Switcher */}
      <div
        className="grid grid-cols-1 md:grid-cols-2 gap-3"
        role="radiogroup"
        aria-label="Execution mode"
      >
        <button
          type="button"
          role="radio"
          aria-checked={mode === "offline_demo"}
          onClick={() => setMode("offline_demo")}
          className={`text-left rounded-xl border p-4 transition-colors duration-150 cursor-pointer ${
            mode === "offline_demo"
              ? "border-[var(--accent)] bg-[var(--accent-soft)]/50"
              : "border-[var(--hairline)] bg-[var(--surface)] hover:bg-[var(--canvas)]"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-2 text-sm font-medium text-[var(--ink)]">
              <Shield className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
              <span>Offline Demo</span>
            </span>
            <span className="text-xs font-mono-code text-[var(--ink-muted)]">
              Local only · Zero keys
            </span>
          </div>
          <p className="mt-2 text-xs text-[var(--ink-secondary)] leading-5">
            Deterministic synthetic job postings through the complete LangGraph workflow,
            PostgreSQL checkpoints, pause/resume protocol, and exports.
          </p>
        </button>

        <button
          type="button"
          role="radio"
          aria-checked={mode === "live_research"}
          onClick={() => setMode("live_research")}
          className={`text-left rounded-xl border p-4 transition-colors duration-150 cursor-pointer ${
            mode === "live_research"
              ? "border-[var(--accent)] bg-[var(--accent-soft)]/50"
              : "border-[var(--hairline)] bg-[var(--surface)] hover:bg-[var(--canvas)]"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-2 text-sm font-medium text-[var(--ink)]">
              <Globe className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
              <span>Live Research</span>
            </span>
            <span
              className={`inline-flex items-center gap-1.5 text-xs ${
                anyLiveReady ? "text-[var(--positive-ink)]" : "text-[var(--ink-muted)]"
              }`}
            >
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  anyLiveReady ? "bg-[var(--positive-ink)]" : "bg-[var(--ink-muted)]"
                }`}
                aria-hidden="true"
              />
              <span>{anyLiveReady ? "Live source ready" : "Keys not configured"}</span>
            </span>
          </div>
          <p className="mt-2 text-xs text-[var(--ink-secondary)] leading-5">
            Choose one live jobs provider (Adzuna or Headcount Labs) plus {liveLlmName}. Never
            switches sources or falls back to fixtures automatically.
          </p>
        </button>
      </div>

      {/* Explicit Live Provider Selector + Chosen Destination Disclosure */}
      {mode === "live_research" && (
        <div className="space-y-3">
          <div className="space-y-2">
            <p className="text-xs font-medium text-[var(--ink-secondary)]">
              Live jobs source (one provider per run)
            </p>
            <div
              className="grid grid-cols-1 md:grid-cols-2 gap-3"
              role="radiogroup"
              aria-label="Live jobs provider"
            >
              {(
                [
                  {
                    id: "adzuna" as const,
                    name: "Adzuna Jobs API",
                    summary: "Page-based search across IN, US, GB, CA, AU (excludes predicted pay).",
                    defaultEnv: ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"],
                  },
                  {
                    id: "headcount_labs" as const,
                    name: "Headcount Labs Jobs API",
                    summary:
                      "Cursor-paged ATS job index across IN, US, GB, CA, AU with source dates & employer pay (ODbL 1.0).",
                    defaultEnv: ["HEADCOUNT_LABS_API_KEY"],
                  },
                ] as const
              ).map((opt) => {
                const info = providerInfos?.[opt.id];
                const isSelected = liveProvider === opt.id;
                const isProvReady = info ? info.ready : anyLiveReady && opt.id === "adzuna";
                const credsPresent = info
                  ? info.credentials_configured
                  : anyLiveReady && opt.id === "adzuna";
                return (
                  <button
                    key={opt.id}
                    type="button"
                    role="radio"
                    aria-checked={isSelected}
                    data-live-provider={opt.id}
                    onClick={() => handleSelectLiveProvider(opt.id)}
                    className={`text-left rounded-xl border p-3.5 transition-colors duration-150 cursor-pointer ${
                      isSelected
                        ? "border-[var(--accent)] bg-[var(--accent-soft)]/45"
                        : "border-[var(--hairline)] bg-[var(--canvas)] hover:bg-[var(--surface-subtle)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium text-[var(--ink)]">{opt.name}</span>
                      <span
                        className={`inline-flex items-center gap-1.5 text-xs ${
                          isProvReady ? "text-[var(--positive-ink)]" : "text-[var(--ink-muted)]"
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${
                            isProvReady ? "bg-[var(--positive-ink)]" : "bg-[var(--ink-muted)]"
                          }`}
                          aria-hidden="true"
                        />
                        <span>
                          {isProvReady
                            ? "Ready"
                            : credsPresent
                              ? "LLM key missing"
                              : "Key missing"}
                        </span>
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs text-[var(--ink-secondary)] leading-5">
                      {opt.summary}
                    </p>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 text-sm text-[var(--warn-ink)]">
            <div className="flex items-start gap-3">
              <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" strokeWidth={1.5} aria-hidden="true" />
              <div className="space-y-2">
                <p className="font-medium text-[var(--ink)]">
                  Live Research outbound disclosure · {selectedProviderLabel}
                </p>
                <p className="text-xs leading-5 text-[var(--ink-secondary)]">
                  This run will send approved job query terms only to{" "}
                  <strong className="font-medium text-[var(--ink)]">{selectedProviderLabel}</strong>
                  {selectedDestination?.endpoint ? (
                    <>
                      {" "}
                      (
                      <code className="font-mono-code text-[var(--ink)]">
                        {selectedDestination.endpoint}
                      </code>
                      )
                    </>
                  ) : null}{" "}
                  and stripped request/snippet fields (with emails and phone numbers redacted) to{" "}
                  <strong className="font-medium text-[var(--ink)]">{liveLlmName}</strong> (
                  <code className="font-mono-code text-[var(--ink)]">{liveCfg?.model_id}</code>).
                  Enforced ceilings: max{" "}
                  <span className="tabular-nums">{liveCfg?.limits.max_rows_per_run ?? 300}</span>{" "}
                  rows,{" "}
                  <span className="tabular-nums">
                    {liveCfg?.limits.max_model_calls_per_run ?? 30}
                  </span>{" "}
                  model calls, $
                  <span className="tabular-nums">{liveCfg?.limits.max_run_cost_usd ?? 1.5}</span>{" "}
                  per run.
                </p>
                {selectedDestination?.rate_limits && (
                  <p className="text-xs leading-5 text-[var(--ink-secondary)]">
                    <strong className="font-medium text-[var(--ink)]">Quota &amp; pacing:</strong>{" "}
                    {selectedDestination.rate_limits}
                  </p>
                )}
                {selectedDestination?.license_note && (
                  <p className="text-xs leading-5 text-[var(--ink-secondary)]">
                    <strong className="font-medium text-[var(--ink)]">Data terms:</strong>{" "}
                    {selectedDestination.license_note}
                  </p>
                )}
                {!selectedProviderReady && (
                  <p className="text-xs font-medium text-[var(--danger-ink)]">
                    {!liveCfg?.enabled
                      ? "Live Research is disabled (SCOUT_ALLOW_LIVE_RESEARCH=false). "
                      : !selectedProviderInfo?.credentials_configured
                        ? `Worker is missing ${(selectedProviderInfo?.required_env_vars ?? [liveProvider === "headcount_labs" ? "HEADCOUNT_LABS_API_KEY" : "ADZUNA_APP_ID, ADZUNA_APP_KEY"]).join(" and ")} for ${selectedProviderLabel}. `
                        : !llmCredentialsReady
                          ? `Worker is missing an LLM API key for ${liveLlmName}. `
                          : `Credentials are not active for ${selectedProviderLabel}. `}
                    Configure worker keys in <code className="font-mono-code">.env</code> or
                    switch to Offline Demo (Scout will not switch providers automatically).
                  </p>
                )}
                <label className="inline-flex items-center gap-2 text-xs font-medium text-[var(--ink)] cursor-pointer pt-1">
                  <input
                    type="checkbox"
                    checked={liveAck}
                    onChange={(e) => setLiveAck(e.target.checked)}
                    className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
                  />
                  <span>
                    I understand outbound search terms and minimized text will be sent to{" "}
                    {selectedProviderLabel} and {liveLlmName}
                  </span>
                </label>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Runnable Examples */}
      <div className="space-y-3">
        <p className="text-xs font-medium text-[var(--ink-muted)]">
          {isReviewer ? "Featured live workflow & guided examples" : "Try a guided example"}
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {displayedExamples.map((ex) => {
            const isFeatured = isReviewer && ex.text === "Engineer, Texas";
            return (
              <button
                key={ex.label}
                type="button"
                onClick={() => setRequestText(ex.text)}
                className={`group text-left rounded-xl border p-4 transition-colors duration-150 cursor-pointer ${
                  isFeatured
                    ? "border-[var(--accent-border)] bg-[var(--accent-soft)]/50 hover:bg-[var(--accent-soft)]"
                    : "border-[var(--hairline)] bg-[var(--canvas)] hover:bg-[var(--surface-subtle)] hover:border-[var(--border)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2 text-sm font-medium text-[var(--ink)]">
                  <span className="inline-flex items-center gap-2">
                    <span>{ex.label}</span>
                    {isFeatured && (
                      <span className="rounded-md bg-[var(--surface)] border border-[var(--accent-border)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--accent)]">
                        Recommended
                      </span>
                    )}
                  </span>
                  <ArrowUpRight
                    className="w-4 h-4 text-[var(--ink-muted)] group-hover:text-[var(--ink)] shrink-0 transition-colors duration-150"
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                </div>
                <p className="mt-1 text-xs text-[var(--ink-secondary)] leading-5">
                  {isFeatured
                    ? "Demonstrates LangGraph clarification pause, refresh-safe same-thread resume, and a real jobs API call"
                    : ex.subtitle}
                </p>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--ink-muted)]">
          <span>More markets</span>
          {GLOBAL_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={() => setRequestText(preset)}
              className="rounded-md border border-[var(--hairline)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] hover:border-[var(--border)] px-2.5 py-1 text-xs text-[var(--ink-secondary)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
            >
              {preset}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger-ink)]"
        >
          {error}
        </div>
      )}

      <form onSubmit={handleFormSubmit} className="space-y-5 pt-2 border-t border-[var(--hairline)]">
        <div>
          <label
            htmlFor="hiring-request-input"
            className="block text-[13px] font-medium text-[var(--ink)] mb-2"
          >
            Hiring request (role and location)
          </label>
          <textarea
            id="hiring-request-input"
            rows={3}
            required
            value={requestText}
            onChange={(e) => setRequestText(e.target.value)}
            placeholder="Data Analyst, Bangalore or Engineer, Texas"
            className="w-full rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-3 text-[15px] text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
          />
        </div>

        {/* Optional Constraints */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div>
            <label
              htmlFor="req-seniority"
              className="block text-xs font-medium text-[var(--ink-secondary)] mb-2"
            >
              Seniority (optional)
            </label>
            <select
              id="req-seniority"
              value={seniority}
              onChange={(e) =>
                setSeniority(e.target.value as NonNullable<CreateRunRequest["seniority"]>)
              }
              className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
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
            <label
              htmlFor="req-work-mode"
              className="block text-xs font-medium text-[var(--ink-secondary)] mb-2"
            >
              Work mode (optional)
            </label>
            <select
              id="req-work-mode"
              value={workMode}
              onChange={(e) =>
                setWorkMode(e.target.value as NonNullable<CreateRunRequest["work_mode"]>)
              }
              className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            >
              <option value="any">Any work mode</option>
              <option value="remote">Remote</option>
              <option value="hybrid">Hybrid</option>
              <option value="onsite">On-site</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="req-currency"
              className="block text-xs font-medium text-[var(--ink-secondary)] mb-2"
            >
              Currency (optional)
            </label>
            <select
              id="req-currency"
              value={currency}
              onChange={(e) =>
                setCurrency(e.target.value as "" | "INR" | "USD" | "GBP" | "CAD" | "AUD")
              }
              className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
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
            <label
              htmlFor="req-lookback"
              className="block text-xs font-medium text-[var(--ink-secondary)] mb-2"
            >
              Lookback window (days)
            </label>
            <select
              id="req-lookback"
              value={lookbackDays}
              onChange={(e) => setLookbackDays(e.target.value)}
              className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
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

        <div className="flex flex-wrap items-center justify-between gap-4 pt-4 border-t border-[var(--hairline)]">
          <label className="inline-flex items-center gap-2 text-sm text-[var(--ink-secondary)] cursor-pointer">
            <input
              id="review-plan-toggle"
              type="checkbox"
              checked={reviewPlan}
              onChange={(e) => {
                setReviewPlanTouched(true);
                setReviewPlan(e.target.checked);
              }}
              className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
            />
            <span>Review search plan before searching</span>
          </label>

          <button
            type="submit"
            disabled={
              submitting ||
              !requestText.trim() ||
              (mode === "live_research" &&
                (!liveAck || !selectedProviderReady || reviewerBudgetExhausted))
            }
            className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white font-medium text-sm px-5 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            <span>{submitting ? "Starting research..." : "Research market"}</span>
            <ArrowRight className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>
      </form>
    </section>
  );
}
