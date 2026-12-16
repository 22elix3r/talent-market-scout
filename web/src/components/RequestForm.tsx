"use client";

import {
  AlertCircle,
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Globe,
  RotateCcw,
  Shield,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { LiveJobsProviderId, PublicConfigResponse } from "@/lib/api-client";
import type {
  CreateRunRequest,
  PreferenceSet,
  ReviewerInviteBudgetSummary,
} from "@/lib/api-types";

export interface StructuredDraftInput {
  role: string;
  location: string;
}

interface RequestFormProps {
  config: PublicConfigResponse | null;
  preferences: PreferenceSet | null;
  initialRole?: string;
  initialLocation?: string;
  defaultMode?: "offline_demo" | "live_research";
  isReviewer?: boolean;
  compact?: boolean;
  reviewerInvite?: ReviewerInviteBudgetSummary | null;
  submitting: boolean;
  error: string | null;
  onSubmit: (payload: CreateRunRequest) => void;
}

const PRESETS: {
  label: string;
  role: string;
  location: string;
  market?: "in" | "us" | "gb" | "ca" | "au";
  tag?: string;
}[] = [
  {
    label: "Engineer · Texas",
    role: "Engineer",
    location: "Texas",
    tag: "Clarification pause",
  },
  {
    label: "Data Analyst · Bangalore",
    role: "Data Analyst",
    location: "Bangalore",
  },
  {
    label: "Software Engineer · London, UK",
    role: "Software Engineer",
    location: "London, UK",
  },
  {
    label: "Data Analyst · Toronto, Canada",
    role: "Data Analyst",
    location: "Toronto, Canada",
  },
  {
    label: "DevOps Engineer · Sydney, Australia",
    role: "DevOps Engineer",
    location: "Sydney, Australia",
  },
];

const LOOKBACK_PRESETS = [7, 14, 30, 45, 60] as const;

const MARKET_OPTIONS: { value: "" | "in" | "us" | "gb" | "ca" | "au"; label: string }[] = [
  { value: "", label: "Auto-detect market" },
  { value: "in", label: "India (IN)" },
  { value: "us", label: "United States (US)" },
  { value: "gb", label: "United Kingdom (GB)" },
  { value: "ca", label: "Canada (CA)" },
  { value: "au", label: "Australia (AU)" },
];

function parseKeywordList(raw: string): string[] {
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

export function RequestForm({
  config,
  preferences,
  initialRole = "",
  initialLocation = "",
  defaultMode,
  isReviewer = false,
  compact = false,
  reviewerInvite = null,
  submitting,
  error,
  onSubmit,
}: RequestFormProps) {
  const liveCfg = config?.modes.live_research;
  const anyLiveReady = Boolean(liveCfg?.ready);
  const resolvedDefaultMode: "offline_demo" | "live_research" =
    defaultMode ?? (isReviewer || anyLiveReady ? "live_research" : "offline_demo");

  const [role, setRole] = useState(initialRole);
  const [location, setLocation] = useState(initialLocation);
  const [mode, setMode] = useState<"offline_demo" | "live_research">(resolvedDefaultMode);
  const [modeTouched, setModeTouched] = useState(false);
  const [liveProvider, setLiveProvider] = useState<LiveJobsProviderId>("adzuna");
  const [liveProviderTouched, setLiveProviderTouched] = useState(false);
  const [liveAck, setLiveAck] = useState(false);

  // Expandable optional filters
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [marketCountry, setMarketCountry] = useState<"" | "in" | "us" | "gb" | "ca" | "au">("");
  const [seniority, setSeniority] = useState<NonNullable<CreateRunRequest["seniority"]>>("any");
  const [workMode, setWorkMode] = useState<NonNullable<CreateRunRequest["work_mode"]>>("any");
  const [currency, setCurrency] = useState<"" | "INR" | "USD" | "GBP" | "CAD" | "AUD">("");
  const [lookbackDays, setLookbackDays] = useState<string>("");
  const [includeKeywordsText, setIncludeKeywordsText] = useState<string>("");
  const [excludeKeywordsText, setExcludeKeywordsText] = useState<string>("");
  const [reviewPlan, setReviewPlan] = useState<boolean>(
    Boolean(preferences?.remember_review_plan && preferences.review_plan_before_search)
  );
  const [reviewPlanTouched, setReviewPlanTouched] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setRole(initialRole);
  }, [initialRole]);

  useEffect(() => {
    setLocation(initialLocation);
  }, [initialLocation]);

  useEffect(() => {
    if (!modeTouched) {
      setMode(resolvedDefaultMode);
    }
  }, [resolvedDefaultMode, modeTouched]);

  useEffect(() => {
    if (!liveProviderTouched && liveCfg) {
      const defaultProv = liveCfg.default_live_provider ?? "adzuna";
      if (liveCfg.providers?.[defaultProv]?.ready) {
        setLiveProvider(defaultProv);
      } else if (liveCfg.providers?.adzuna?.ready) {
        setLiveProvider("adzuna");
      } else if (liveCfg.providers?.headcount_labs?.ready) {
        setLiveProvider("headcount_labs");
      } else {
        setLiveProvider(defaultProv);
      }
    }
  }, [liveCfg, liveProviderTouched]);

  useEffect(() => {
    if (!reviewPlanTouched && preferences) {
      setReviewPlan(
        Boolean(preferences.remember_review_plan && preferences.review_plan_before_search)
      );
    }
  }, [preferences, reviewPlanTouched]);

  const providerInfos = liveCfg?.providers;
  const selectedProviderInfo = providerInfos?.[liveProvider];
  const selectedProviderReady =
    selectedProviderInfo !== undefined ? selectedProviderInfo.ready : anyLiveReady;
  const selectedProviderLabel =
    selectedProviderInfo?.display_name ??
    (liveProvider === "headcount_labs" ? "Headcount Labs Jobs API" : "Adzuna Jobs API");
  const selectedDestination = selectedProviderInfo?.destination;
  const llmCredentialsReady =
    liveCfg?.llm_credentials_configured ?? Boolean(liveCfg?.credentials_configured);

  const liveLlmName =
    (
      {
        gemini: "Google Gemini",
        anthropic: "Anthropic Claude",
        openai: "OpenAI",
        groq: "Groq",
      } as Record<string, string>
    )[liveCfg?.llm_provider ?? "gemini"] ?? "the configured AI model";

  const reviewerBudgetExhausted =
    isReviewer &&
    reviewerInvite !== null &&
    reviewerInvite.max_live_runs > 0 &&
    reviewerInvite.remaining_live_runs <= 0;

  const includeKeywords = useMemo(() => parseKeywordList(includeKeywordsText), [includeKeywordsText]);
  const excludeKeywords = useMemo(() => parseKeywordList(excludeKeywordsText), [excludeKeywordsText]);

  const activeFilters = useMemo(() => {
    const chips: { key: string; label: string; kind: "Source" | "Local" | "Report"; clear: () => void }[] = [];
    if (lookbackDays.trim()) {
      chips.push({
        key: "lookback",
        label: `Last ${lookbackDays}d`,
        kind: "Source",
        clear: () => setLookbackDays(""),
      });
    }
    if (marketCountry) {
      chips.push({
        key: "market",
        label: `Market: ${marketCountry.toUpperCase()}`,
        kind: "Source",
        clear: () => setMarketCountry(""),
      });
    }
    if (seniority !== "any") {
      chips.push({
        key: "seniority",
        label: `Seniority: ${seniority}`,
        kind: "Local",
        clear: () => setSeniority("any"),
      });
    }
    if (workMode !== "any") {
      chips.push({
        key: "workMode",
        label: `Work mode: ${workMode}`,
        kind: "Local",
        clear: () => setWorkMode("any"),
      });
    }
    if (includeKeywords.length > 0) {
      chips.push({
        key: "include",
        label: `Must include: ${includeKeywords.join(", ")}`,
        kind: "Local",
        clear: () => setIncludeKeywordsText(""),
      });
    }
    if (excludeKeywords.length > 0) {
      chips.push({
        key: "exclude",
        label: `Exclude: ${excludeKeywords.join(", ")}`,
        kind: "Local",
        clear: () => setExcludeKeywordsText(""),
      });
    }
    if (currency) {
      chips.push({
        key: "currency",
        label: `Currency: ${currency}`,
        kind: "Report",
        clear: () => setCurrency(""),
      });
    }
    if (reviewPlan) {
      chips.push({
        key: "review",
        label: "Pause for plan review",
        kind: "Report",
        clear: () => {
          setReviewPlanTouched(true);
          setReviewPlan(false);
        },
      });
    }
    return chips;
  }, [
    lookbackDays,
    marketCountry,
    seniority,
    workMode,
    includeKeywords,
    excludeKeywords,
    currency,
    reviewPlan,
  ]);

  function clearAllFilters() {
    setMarketCountry("");
    setSeniority("any");
    setWorkMode("any");
    setCurrency("");
    setLookbackDays("");
    setIncludeKeywordsText("");
    setExcludeKeywordsText("");
    setReviewPlanTouched(true);
    setReviewPlan(false);
    setValidationError(null);
  }

  function handleSelectLiveProvider(nextProvider: LiveJobsProviderId) {
    setModeTouched(true);
    setMode("live_research");
    setLiveProviderTouched(true);
    if (nextProvider !== liveProvider) {
      setLiveProvider(nextProvider);
      // Explicit consent MUST reset whenever the destination provider changes
      setLiveAck(false);
    }
  }

  function handleSelectOfflineMode() {
    setModeTouched(true);
    setMode("offline_demo");
  }

  function applyPreset(preset: (typeof PRESETS)[number]) {
    setRole(preset.role);
    setLocation(preset.location);
    setValidationError(null);
  }

  function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    setValidationError(null);
    const trimmedRole = role.trim();
    const trimmedLocation = location.trim();
    if (trimmedRole.length < 2 || trimmedLocation.length < 2) {
      setValidationError("Enter both a role title and a location (at least 2 characters each).");
      return;
    }

    let parsedLookback: number | null = null;
    if (lookbackDays.trim()) {
      const n = Number(lookbackDays);
      if (!Number.isInteger(n) || n < 1 || n > 60) {
        setValidationError("Lookback window must be a whole number between 1 and 60 days.");
        return;
      }
      parsedLookback = n;
    }

    const payload: CreateRunRequest = {
      role: trimmedRole,
      location: trimmedLocation,
      request_text: `${trimmedRole} — ${trimmedLocation}`,
      market_country: marketCountry === "" ? null : marketCountry,
      seniority,
      work_mode: workMode,
      currency: currency === "" ? null : currency,
      lookback_days: parsedLookback,
      include_keywords: includeKeywords,
      exclude_keywords: excludeKeywords,
      review_plan_before_search: reviewPlan,
      mode,
      live_provider: mode === "live_research" ? liveProvider : null,
      live_disclosure_acknowledged: mode === "live_research" ? liveAck : false,
      idempotency_key: `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
    };
    onSubmit(payload);
  }

  const canSubmit =
    !submitting &&
    role.trim().length >= 2 &&
    location.trim().length >= 2 &&
    (mode === "offline_demo" || (liveAck && selectedProviderReady && !reviewerBudgetExhausted));

  return (
    <section
      aria-labelledby="request-heading"
      data-search-panel="true"
      className={`bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] ${
        compact ? "p-4 sm:p-6 space-y-3 sm:space-y-4" : "p-5 sm:p-8 space-y-4 sm:space-y-5"
      }`}
    >
      {/* Header Row: Title + Compact Source Selector */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h1
            id="request-heading"
            className={`${
              compact ? "text-lg sm:text-xl" : "text-2xl sm:text-[26px]"
            } font-medium text-[var(--ink)] tracking-[-0.02em] leading-snug`}
          >
            {compact ? "Run a live market search" : "Research a talent market"}
          </h1>
          {!compact && (
            <p className="mt-1 text-[15px] text-[var(--ink-secondary)] prose-measure">
              Enter a role and location across India, the US, UK, Canada, or Australia. Every pay
              band, skill rank, and employer count links back to its underlying job ads.
            </p>
          )}
        </div>

        {/* Compact Source & Mode Switcher */}
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <div
            role="radiogroup"
            aria-label="Live jobs source"
            className="inline-flex items-center rounded-lg border border-[var(--border)] bg-[var(--canvas)] p-1 gap-1"
          >
            {(
              [
                { id: "adzuna" as const, short: "Adzuna" },
                { id: "headcount_labs" as const, short: "Headcount Labs" },
              ] as const
            ).map((opt) => {
              const info = providerInfos?.[opt.id];
              const isProvReady = info ? info.ready : anyLiveReady && opt.id === "adzuna";
              const isSelected = mode === "live_research" && liveProvider === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="radio"
                  aria-checked={isSelected}
                  data-live-provider={opt.id}
                  onClick={() => handleSelectLiveProvider(opt.id)}
                  className={`inline-flex items-center gap-2 h-8 rounded-md px-3 text-[13px] transition-colors duration-150 cursor-pointer whitespace-nowrap ${
                    isSelected
                      ? "bg-[var(--surface)] text-[var(--ink)] font-medium shadow-[0_1px_2px_rgba(15,23,42,0.08)]"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                  }`}
                >
                  <span
                    className={`w-2 h-2 rounded-full shrink-0 ${
                      isProvReady ? "bg-[var(--positive-ink)]" : "bg-[var(--ink-muted)]"
                    }`}
                    aria-hidden="true"
                  />
                  <span>{opt.short}</span>
                </button>
              );
            })}
          </div>

          {(!isReviewer || reviewerBudgetExhausted) && (
            <button
              type="button"
              aria-pressed={mode === "offline_demo"}
              data-mode-option="offline_demo"
              onClick={handleSelectOfflineMode}
              className={`inline-flex items-center gap-1.5 h-10 rounded-lg border px-3 text-[13px] transition-colors duration-150 cursor-pointer whitespace-nowrap ${
                mode === "offline_demo"
                  ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)] font-medium"
                  : "border-[var(--border)] bg-[var(--surface)] text-[var(--ink-secondary)] hover:text-[var(--ink)] hover:bg-[var(--canvas)]"
              }`}
            >
              <Shield className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
              <span>Offline Demo</span>
            </button>
          )}
        </div>
      </div>

      {/* Main Search Form — Role & Location side-by-side on desktop, stacked on mobile */}
      <form onSubmit={handleFormSubmit} className="space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
          <div className="md:col-span-5">
            <label
              htmlFor="role-input"
              className="block text-sm font-medium text-[var(--ink)] mb-1.5"
            >
              Role or job title
            </label>
            <input
              id="role-input"
              type="text"
              required
              value={role}
              onChange={(e) => {
                setRole(e.target.value);
                setValidationError(null);
              }}
              placeholder="e.g. Software Engineer, Data Analyst, or VP, Engineering"
              className="w-full h-11 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div className="md:col-span-5">
            <label
              htmlFor="location-input"
              className="block text-sm font-medium text-[var(--ink)] mb-1.5"
            >
              Location
            </label>
            <input
              id="location-input"
              type="text"
              required
              value={location}
              onChange={(e) => {
                setLocation(e.target.value);
                setValidationError(null);
              }}
              placeholder="e.g. Austin, TX, Bangalore, or Texas"
              className="w-full h-11 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div className="md:col-span-2">
            <button
              type="button"
              aria-expanded={filtersOpen}
              aria-controls="optional-filters-panel"
              onClick={() => setFiltersOpen((prev) => !prev)}
              className={`w-full h-11 inline-flex items-center justify-center gap-2 rounded-lg border px-3 text-sm font-medium transition-colors duration-150 cursor-pointer whitespace-nowrap ${
                filtersOpen || activeFilters.length > 0
                  ? "border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "border-[var(--border)] bg-[var(--surface)] text-[var(--ink)] hover:bg-[var(--canvas)]"
              }`}
            >
              <SlidersHorizontal className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
              <span>Filters{activeFilters.length > 0 ? ` (${activeFilters.length})` : ""}</span>
              {filtersOpen ? (
                <ChevronUp className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <ChevronDown className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>

        {/* Compact Preset Chips (Zero Auto-Spend; single horizontal row on mobile so submit fits first screen) */}
        <div className="flex items-center gap-2 text-[13px] overflow-x-auto flex-nowrap sm:flex-wrap pb-0.5">
          <span className="text-[var(--ink-muted)] font-medium shrink-0">Examples:</span>
          {PRESETS.map((preset) => {
            const isEngineerTexas = preset.role === "Engineer" && preset.location === "Texas";
            const isCurrent =
              role.trim().toLowerCase() === preset.role.toLowerCase() &&
              location.trim().toLowerCase() === preset.location.toLowerCase();
            return (
              <button
                key={preset.label}
                type="button"
                onClick={() => applyPreset(preset)}
                className={`inline-flex items-center gap-1.5 h-8 rounded-lg border px-3 text-[13px] shrink-0 whitespace-nowrap transition-colors duration-150 cursor-pointer ${
                  isCurrent
                    ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)] font-medium"
                    : isEngineerTexas
                      ? "border-[var(--accent-border)] bg-[var(--surface)] text-[var(--ink)] hover:bg-[var(--accent-soft)]/60"
                      : "border-[var(--hairline)] bg-[var(--canvas)] text-[var(--ink-secondary)] hover:border-[var(--border)] hover:text-[var(--ink)]"
                }`}
              >
                <span>{preset.label}</span>
                {preset.tag && (
                  <span className="text-[13px] text-[var(--accent)] font-normal">
                    · {preset.tag}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {/* Active Filter Summary Strip (when collapsed or open) */}
        {activeFilters.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 pt-1 text-[13px]">
            <span className="text-[var(--ink-muted)]">Applied:</span>
            {activeFilters.map((chip) => (
              <span
                key={chip.key}
                className="inline-flex items-center gap-1.5 rounded-md border border-[var(--hairline)] bg-[var(--canvas)] px-2.5 py-1 text-[13px] text-[var(--ink)]"
              >
                <span className="text-[13px] font-mono-code text-[var(--ink-muted)]">
                  {chip.kind}
                </span>
                <span>{chip.label}</span>
                <button
                  type="button"
                  onClick={chip.clear}
                  aria-label={`Remove ${chip.label}`}
                  className="text-[var(--ink-muted)] hover:text-[var(--ink)] cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
                </button>
              </span>
            ))}
            <button
              type="button"
              onClick={clearAllFilters}
              className="inline-flex items-center gap-1 text-[13px] font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)] px-1.5 py-1 cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" strokeWidth={1.5} aria-hidden="true" />
              <span>Clear filters</span>
            </button>
          </div>
        )}

        {/* Expandable Optional Filters Panel (Source vs Local vs Reporting clearly separated) */}
        {filtersOpen && (
          <div
            id="optional-filters-panel"
            className="rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-4 sm:p-5 space-y-5"
          >
            {/* Group 1: Source search parameters */}
            <div className="space-y-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-sm font-medium text-[var(--ink)]">Source search parameters</h2>
                <span className="text-[13px] text-[var(--ink-muted)]">
                  Sent directly to the jobs provider query
                </span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                <div className="lg:col-span-2 space-y-2">
                  <label
                    htmlFor="filter-lookback-custom"
                    className="block text-[13px] font-medium text-[var(--ink-secondary)]"
                  >
                    Lookback window (1–60 days)
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    {LOOKBACK_PRESETS.map((days) => {
                      const active = lookbackDays === String(days);
                      return (
                        <button
                          key={days}
                          type="button"
                          onClick={() => setLookbackDays(active ? "" : String(days))}
                          className={`h-9 rounded-lg border px-3 text-[13px] tabular-nums transition-colors duration-150 cursor-pointer ${
                            active
                              ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)] font-medium"
                              : "border-[var(--border)] bg-[var(--surface)] text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                          }`}
                        >
                          {days}d
                        </button>
                      );
                    })}
                    <input
                      id="filter-lookback-custom"
                      type="number"
                      min={1}
                      max={60}
                      value={lookbackDays}
                      onChange={(e) => setLookbackDays(e.target.value)}
                      placeholder={
                        preferences?.remember_lookback_days && preferences.default_lookback_days
                          ? `Default (${preferences.default_lookback_days}d)`
                          : "Custom (30)"
                      }
                      aria-label="Custom lookback days (1 to 60)"
                      className="w-36 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm tabular-nums text-[var(--ink)] placeholder:text-[var(--ink-muted)]"
                    />
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="filter-market-country"
                    className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-2"
                  >
                    Market disambiguation
                  </label>
                  <select
                    id="filter-market-country"
                    value={marketCountry}
                    onChange={(e) =>
                      setMarketCountry(
                        e.target.value as "" | "in" | "us" | "gb" | "ca" | "au"
                      )
                    }
                    className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
                  >
                    {MARKET_OPTIONS.map((opt) => (
                      <option key={opt.value || "auto"} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>

            {/* Group 2: Local evidence filters */}
            <div className="pt-4 border-t border-[var(--hairline)] space-y-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-sm font-medium text-[var(--ink)]">Local evidence filters</h2>
                <span className="text-[13px] text-[var(--ink-muted)]">
                  Applied deterministically to fetched postings; excluded rows remain inspectable
                </span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <div>
                  <label
                    htmlFor="req-seniority"
                    className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                  >
                    Seniority
                  </label>
                  <select
                    id="req-seniority"
                    value={seniority}
                    onChange={(e) =>
                      setSeniority(e.target.value as NonNullable<CreateRunRequest["seniority"]>)
                    }
                    className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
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
                    className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                  >
                    Work mode
                  </label>
                  <select
                    id="req-work-mode"
                    value={workMode}
                    onChange={(e) =>
                      setWorkMode(e.target.value as NonNullable<CreateRunRequest["work_mode"]>)
                    }
                    className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
                  >
                    <option value="any">Any work mode</option>
                    <option value="remote">Remote</option>
                    <option value="hybrid">Hybrid</option>
                    <option value="onsite">On-site</option>
                  </select>
                </div>

                <div>
                  <label
                    htmlFor="filter-include-keywords"
                    className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                  >
                    Must include keywords
                  </label>
                  <input
                    id="filter-include-keywords"
                    type="text"
                    value={includeKeywordsText}
                    onChange={(e) => setIncludeKeywordsText(e.target.value)}
                    placeholder="e.g. Python, SQL"
                    className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)]"
                  />
                </div>

                <div>
                  <label
                    htmlFor="filter-exclude-keywords"
                    className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                  >
                    Exclude keywords
                  </label>
                  <input
                    id="filter-exclude-keywords"
                    type="text"
                    value={excludeKeywordsText}
                    onChange={(e) => setExcludeKeywordsText(e.target.value)}
                    placeholder="e.g. intern, contract"
                    className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)]"
                  />
                </div>
              </div>
            </div>

            {/* Group 3: Reporting & workflow settings */}
            <div className="pt-4 border-t border-[var(--hairline)] space-y-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-sm font-medium text-[var(--ink)]">
                  Reporting &amp; workflow settings
                </h2>
                <span className="text-[13px] text-[var(--ink-muted)]">
                  Controls pay currency normalization and search-plan pause
                </span>
              </div>
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div className="w-full sm:w-64">
                  <label
                    htmlFor="req-currency"
                    className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                  >
                    Reporting currency
                  </label>
                  <select
                    id="req-currency"
                    value={currency}
                    onChange={(e) =>
                      setCurrency(e.target.value as "" | "INR" | "USD" | "GBP" | "CAD" | "AUD")
                    }
                    className="w-full h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
                  >
                    <option value="">
                      {preferences?.remember_currency && preferences.default_currency
                        ? `Saved default (${preferences.default_currency})`
                        : "Market default (auto)"}
                    </option>
                    <option value="INR">INR (₹)</option>
                    <option value="USD">USD ($)</option>
                    <option value="GBP">GBP (£)</option>
                    <option value="CAD">CAD (C$)</option>
                    <option value="AUD">AUD (A$)</option>
                  </select>
                </div>

                <label className="inline-flex items-center gap-2.5 h-9 text-sm text-[var(--ink)] cursor-pointer">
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
                  <span>Review search plan before fetching</span>
                </label>

                {activeFilters.length > 0 && (
                  <button
                    type="button"
                    onClick={clearAllFilters}
                    className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)] cursor-pointer"
                  >
                    <RotateCcw className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
                    <span>Reset filters</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Actionable Status Alerts (Budget / Missing Key / Validation / API Error) */}
        {(validationError || error) && (
          <div
            role="alert"
            className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger-ink)] flex items-start gap-2.5"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" strokeWidth={1.5} aria-hidden="true" />
            <span>{validationError || error}</span>
          </div>
        )}

        {mode === "live_research" && reviewerBudgetExhausted && (
          <div
            role="status"
            className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] px-4 py-3 text-sm text-[var(--warn-ink)]"
          >
            This reviewer invitation has used all {reviewerInvite?.max_live_runs} shared live runs.
            You can continue exploring the completed live briefs below, review your saved runs in
            Library, or run Offline Demo mode.
          </div>
        )}

        {mode === "live_research" && !reviewerBudgetExhausted && !selectedProviderReady && (
          <div
            role="status"
            className="rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] px-4 py-3 text-sm text-[var(--warn-ink)]"
          >
            {!liveCfg?.enabled
              ? "Live Research is disabled on this server."
              : !selectedProviderInfo?.credentials_configured
                ? `${selectedProviderLabel} credentials are not configured on the worker.`
                : !llmCredentialsReady
                  ? `${liveLlmName} credentials are not configured on the worker.`
                  : `${selectedProviderLabel} is currently unavailable.`}{" "}
            Select another ready provider or use Offline Demo.
          </div>
        )}

        {/* Consent & Primary Submit Bar */}
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 pt-3 border-t border-[var(--hairline)]">
          {mode === "live_research" ? (
            <div className="space-y-1.5 min-w-0 flex-1">
              <label className="inline-flex items-start gap-2.5 text-sm text-[var(--ink)] cursor-pointer">
                <input
                  id="live-consent-checkbox"
                  type="checkbox"
                  checked={liveAck}
                  onChange={(e) => setLiveAck(e.target.checked)}
                  className="mt-1 h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)] shrink-0"
                />
                <span className="leading-snug">
                  Send query terms to{" "}
                  <strong className="font-medium">{selectedProviderLabel}</strong> and redacted ad
                  snippets to <strong className="font-medium">{liveLlmName}</strong> for this run
                </span>
              </label>

              <details className="pl-6 text-[13px] text-[var(--ink-secondary)]">
                <summary className="cursor-pointer font-medium text-[var(--accent)] hover:underline select-none">
                  Data use, run limits &amp; licensing
                </summary>
                <div className="mt-2 rounded-xl border border-[var(--hairline)] bg-[var(--canvas)] p-3.5 space-y-1.5 leading-5 prose-measure">
                  <p>
                    <strong className="font-medium text-[var(--ink)]">Data sent:</strong> Only
                    approved search terms, city/region scope, and redacted job titles/snippets
                    (emails and phone numbers stripped). Never switches providers or falls back to
                    synthetic fixtures automatically.
                  </p>
                  <p>
                    <strong className="font-medium text-[var(--ink)]">Run caps:</strong> Max{" "}
                    <span className="tabular-nums">{liveCfg?.limits.max_rows_per_run ?? 300}</span>{" "}
                    rows,{" "}
                    <span className="tabular-nums">
                      {liveCfg?.limits.max_model_calls_per_run ?? 30}
                    </span>{" "}
                    model calls, and $
                    <span className="tabular-nums">{liveCfg?.limits.max_run_cost_usd ?? 1.5}</span>{" "}
                    per run.
                  </p>
                  {selectedDestination?.rate_limits && (
                    <p>
                      <strong className="font-medium text-[var(--ink)]">Quota &amp; pacing:</strong>{" "}
                      {selectedDestination.rate_limits}
                    </p>
                  )}
                  {selectedDestination?.license_note && (
                    <p>
                      <strong className="font-medium text-[var(--ink)]">
                        Licensing &amp; attribution:
                      </strong>{" "}
                      {selectedDestination.license_note}
                    </p>
                  )}
                </div>
              </details>
            </div>
          ) : (
            <p className="text-sm text-[var(--ink-secondary)] flex items-center gap-2">
              <Shield className="w-4 h-4 text-[var(--ink-muted)] shrink-0" strokeWidth={1.5} aria-hidden="true" />
              <span>Offline Demo runs synthetic postings locally with zero outbound API calls.</span>
            </p>
          )}

          <button
            type="submit"
            disabled={!canSubmit}
            className="inline-flex items-center justify-center gap-2 h-11 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white font-medium text-[15px] px-5 shrink-0 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer whitespace-nowrap"
          >
            {mode === "live_research" ? (
              <Globe className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
            ) : null}
            <span>
              {submitting
                ? "Starting research..."
                : mode === "live_research"
                  ? "Start live research"
                  : "Run Offline Demo"}
            </span>
            <ArrowRight className="w-4 h-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>
      </form>
    </section>
  );
}
