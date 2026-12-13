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
      setNotice("Preferences saved to your local PostgreSQL LangGraph Store.");
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to save preferences.");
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
      setNotice("All saved profile preferences cleared.");
    } catch (err) {
      setError(err instanceof ScoutApiError ? err.message : "Failed to reset preferences.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      aria-labelledby="prefs-heading"
      className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 sm:p-8 max-w-2xl space-y-6"
    >
      <div>
        <h1 id="prefs-heading" className="text-2xl font-bold text-[#0F1D3A]">
          Long-term preference memory
        </h1>
        <p className="text-sm text-slate-600 mt-1">
          Stored in a profile-namespaced PostgreSQL LangGraph Store. Precedence is always strict:{" "}
          <strong>explicit request &gt; saved preference &gt; market default</strong>. Free-form
          prompts are never stored as preferences.
        </p>
      </div>

      {notice && (
        <div role="status" className="rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900">
          {notice}
        </div>
      )}
      {error && (
        <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm text-rose-900">
          {error}
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-5">
        {/* Currency Preference */}
        <div className="rounded-lg border border-slate-200 p-4 space-y-3">
          <label className="inline-flex items-center gap-2.5 text-sm font-semibold text-[#0F1D3A] cursor-pointer">
            <input
              type="checkbox"
              checked={rememberCurrency}
              onChange={(e) => setRememberCurrency(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300"
            />
            <span>Remember default compensation currency</span>
          </label>
          {rememberCurrency && (
            <div className="pl-6">
              <label htmlFor="pref-currency" className="block text-xs text-slate-600 mb-1">
                Saved currency
              </label>
              <select
                id="pref-currency"
                value={defaultCurrency}
                onChange={(e) =>
                  setDefaultCurrency(e.target.value as "INR" | "USD" | "GBP" | "CAD" | "AUD")
                }
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-[#0F1D3A]"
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
        <div className="rounded-lg border border-slate-200 p-4 space-y-3">
          <label className="inline-flex items-center gap-2.5 text-sm font-semibold text-[#0F1D3A] cursor-pointer">
            <input
              type="checkbox"
              checked={rememberWindow}
              onChange={(e) => setRememberWindow(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300"
            />
            <span>Remember default lookback window</span>
          </label>
          {rememberWindow && (
            <div className="pl-6">
              <label htmlFor="pref-window" className="block text-xs text-slate-600 mb-1">
                Default lookback days (1–60)
              </label>
              <input
                id="pref-window"
                type="number"
                min={1}
                max={60}
                value={defaultWindow}
                onChange={(e) => setDefaultWindow(Number(e.target.value))}
                className="w-32 rounded-lg border border-slate-300 px-3 py-1.5 text-sm tabular-nums text-[#0F1D3A]"
              />
            </div>
          )}
        </div>

        {/* Plan Review Preference */}
        <div className="rounded-lg border border-slate-200 p-4 space-y-3">
          <label className="inline-flex items-center gap-2.5 text-sm font-semibold text-[#0F1D3A] cursor-pointer">
            <input
              type="checkbox"
              checked={rememberReview}
              onChange={(e) => setRememberReview(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300"
            />
            <span>Remember plan-review preference</span>
          </label>
          {rememberReview && (
            <div className="pl-6">
              <label className="inline-flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={reviewEnabled}
                  onChange={(e) => setReviewEnabled(e.target.checked)}
                />
                <span>Always pause to review &amp; edit the search plan before fetching</span>
              </label>
            </div>
          )}
        </div>

        {preferences?.updated_at_utc && (
          <p className="text-xs text-slate-500">
            Last updated: {formatDateTime(preferences.updated_at_utc)}
          </p>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleReset()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Reset all preferences</span>
          </button>

          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-50 text-white font-semibold text-sm px-5 py-2 cursor-pointer"
          >
            <Save className="w-4 h-4" aria-hidden="true" />
            <span>{saving ? "Saving..." : "Save preferences"}</span>
          </button>
        </div>
      </form>
    </section>
  );
}
