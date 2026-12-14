"use client";

import { RotateCcw, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { PreferenceSet } from "@/lib/api-types";
import { formatDateTime } from "@/lib/format";

interface PreferencesPanelProps {
  preferences: PreferenceSet | null;
  onUpdated: (prefs: PreferenceSet) => void;
}

export function PreferencesPanel({ preferences, onUpdated }: PreferencesPanelProps) {
  const [rememberCurrency, setRememberCurrency] = useState(false);
  const [defaultCurrency, setDefaultCurrency] = useState<"INR" | "USD" | "GBP" | "CAD" | "AUD">(
    "USD"
  );
  const [rememberWindow, setRememberWindow] = useState(false);
  const [defaultWindow, setDefaultWindow] = useState<number>(30);
  const [rememberReview, setRememberReview] = useState(false);
  const [reviewEnabled, setReviewEnabled] = useState(false);

  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!preferences) return;
    setRememberCurrency(Boolean(preferences.remember_currency));
    setDefaultCurrency(
      (preferences.default_currency as "INR" | "USD" | "GBP" | "CAD" | "AUD") || "USD"
    );
    setRememberWindow(Boolean(preferences.remember_lookback_days));
    setDefaultWindow(preferences.default_lookback_days || 30);
    setRememberReview(Boolean(preferences.remember_review_plan));
    setReviewEnabled(Boolean(preferences.review_plan_before_search));
  }, [preferences]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await scoutApi.updatePreferences({
        remember_currency: rememberCurrency,
        default_currency: rememberCurrency ? defaultCurrency : null,
        remember_lookback_days: rememberWindow,
        default_lookback_days: rememberWindow ? defaultWindow : null,
        remember_review_plan: rememberReview,
        review_plan_before_search: rememberReview ? reviewEnabled : null,
      });
      onUpdated(updated);
      setNotice("Default research settings saved.");
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to save defaults");
    } finally {
      setSaving(false);
    }
  }

  async function handleReset() {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const cleared = await scoutApi.resetPreferences();
      onUpdated(cleared);
      setNotice("All default research settings cleared.");
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to reset defaults");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      aria-labelledby="prefs-heading"
      className="bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-6 sm:p-8 max-w-3xl space-y-6"
    >
      <div className="prose-measure">
        <h1
          id="prefs-heading"
          className="text-2xl font-semibold text-[var(--ink)] tracking-[-0.02em]"
        >
          Default research settings
        </h1>
        <p className="text-[15px] text-[var(--ink-secondary)] mt-1.5 leading-6">
          Choose optional defaults applied to new searches. Precedence is always strict:{" "}
          <strong className="font-semibold text-[var(--ink)]">
            per-search filter &gt; saved default &gt; market default
          </strong>
          . Role queries and locations are never remembered automatically.
        </p>
      </div>

      {notice && (
        <div
          role="status"
          className="rounded-xl bg-[var(--positive-bg)] p-3.5 text-sm text-[var(--positive-ink)]"
        >
          {notice}
        </div>
      )}
      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] p-3.5 text-sm text-[var(--danger-ink)]"
        >
          {error}
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-6">
        <div className="divide-y divide-[var(--hairline)] border-t border-b border-[var(--hairline)]">
          {/* Currency Preference */}
          <div className="py-5 space-y-3">
            <label className="inline-flex items-center gap-2.5 text-[15px] font-medium text-[var(--ink)] cursor-pointer">
              <input
                type="checkbox"
                checked={rememberCurrency}
                onChange={(e) => setRememberCurrency(e.target.checked)}
                className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
              />
              <span>Set a default pay currency</span>
            </label>
            <p className="pl-6 text-[13px] text-[var(--ink-muted)]">
              When disabled, each search automatically uses the target market&apos;s local currency.
            </p>
            {rememberCurrency && (
              <div className="pl-6 pt-1">
                <label
                  htmlFor="pref-currency"
                  className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                >
                  Default currency
                </label>
                <select
                  id="pref-currency"
                  value={defaultCurrency}
                  onChange={(e) =>
                    setDefaultCurrency(e.target.value as "INR" | "USD" | "GBP" | "CAD" | "AUD")
                  }
                  className="h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)]"
                >
                  <option value="INR">INR (₹)</option>
                  <option value="USD">USD ($)</option>
                  <option value="GBP">GBP (£)</option>
                  <option value="CAD">CAD (C$)</option>
                  <option value="AUD">AUD (A$)</option>
                </select>
              </div>
            )}
          </div>

          {/* Lookback Window Preference */}
          <div className="py-5 space-y-3">
            <label className="inline-flex items-center gap-2.5 text-[15px] font-medium text-[var(--ink)] cursor-pointer">
              <input
                type="checkbox"
                checked={rememberWindow}
                onChange={(e) => setRememberWindow(e.target.checked)}
                className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
              />
              <span>Set a default lookback window</span>
            </label>
            <p className="pl-6 text-[13px] text-[var(--ink-muted)]">
              Controls how many trailing days of postings are requested when no lookback is entered.
            </p>
            {rememberWindow && (
              <div className="pl-6 pt-1">
                <label
                  htmlFor="pref-window"
                  className="block text-[13px] font-medium text-[var(--ink-secondary)] mb-1.5"
                >
                  Default lookback days (1–60)
                </label>
                <input
                  id="pref-window"
                  type="number"
                  min={1}
                  max={60}
                  value={defaultWindow}
                  onChange={(e) => setDefaultWindow(Number(e.target.value))}
                  className="w-36 h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm tabular-nums text-[var(--ink)]"
                />
              </div>
            )}
          </div>

          {/* Plan Review Preference */}
          <div className="py-5 space-y-3">
            <label className="inline-flex items-center gap-2.5 text-[15px] font-medium text-[var(--ink)] cursor-pointer">
              <input
                type="checkbox"
                checked={rememberReview}
                onChange={(e) => setRememberReview(e.target.checked)}
                className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
              />
              <span>Set a default search-plan review preference</span>
            </label>
            {rememberReview && (
              <div className="pl-6 pt-1">
                <label className="inline-flex items-center gap-2.5 text-sm text-[var(--ink-secondary)] cursor-pointer">
                  <input
                    type="checkbox"
                    checked={reviewEnabled}
                    onChange={(e) => setReviewEnabled(e.target.checked)}
                    className="h-4 w-4 rounded border-[var(--border-strong)] accent-[var(--primary)]"
                  />
                  <span>Pause to review &amp; edit the search plan before fetching job listings</span>
                </label>
              </div>
            )}
          </div>
        </div>

        {preferences?.updated_at_utc && (
          <p className="text-[13px] font-mono-code text-[var(--ink-muted)] tabular-nums">
            Last updated {formatDateTime(preferences.updated_at_utc)}
          </p>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleReset()}
            className="inline-flex items-center gap-2 h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] transition-colors duration-150 cursor-pointer"
          >
            <RotateCcw className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>Reset all defaults</span>
          </button>

          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 h-10 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-45 text-white font-medium text-sm px-5 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            <Save className="w-4 h-4" strokeWidth={1.5} aria-hidden="true" />
            <span>{saving ? "Saving..." : "Save defaults"}</span>
          </button>
        </div>
      </form>
    </section>
  );
}
