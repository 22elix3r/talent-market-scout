"use client";

import { Lock, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { AuthStatusResponse } from "@/lib/api-types";

interface AuthGateProps {
  ownerInitialized: boolean;
  onAuthenticated: (status: AuthStatusResponse) => void;
}

export function AuthGate({ ownerInitialized, onAuthenticated }: AuthGateProps) {
  const [setupCode, setSetupCode] = useState("");
  const [username, setUsername] = useState("owner");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!ownerInitialized && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    setSubmitting(true);
    try {
      const resp = ownerInitialized
        ? await scoutApi.login({ username: username.trim(), password })
        : await scoutApi.setupOwner({
            setup_code: setupCode.trim(),
            username: username.trim(),
            password,
          });
      onAuthenticated(resp);
    } catch (err) {
      if (err instanceof ScoutApiError) {
        setError(`${err.message} ${err.recoveryAction}`);
      } else {
        setError("Unable to reach the local Scout service.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center px-4 py-12 bg-slate-50">
      <div className="w-full max-w-md bg-white border border-slate-200 rounded-xl shadow-sm p-8">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-10 h-10 rounded-lg bg-indigo-900 text-white flex items-center justify-center">
            {ownerInitialized ? (
              <Lock className="w-5 h-5" aria-hidden="true" />
            ) : (
              <ShieldCheck className="w-5 h-5" aria-hidden="true" />
            )}
          </div>
          <div>
            <h1 className="text-xl font-bold text-[#0F1D3A]">Talent Market Scout</h1>
            <p className="text-sm text-slate-600">
              {ownerInitialized
                ? "Sign in to your local research workspace"
                : "Initialize your local owner account"}
            </p>
          </div>
        </div>

        {!ownerInitialized && (
          <div className="mb-5 rounded-lg bg-indigo-50 border border-indigo-200 p-3.5 text-sm text-indigo-950">
            Run <code className="font-mono-code font-medium">uv run scout owner init</code> (or{" "}
            <code className="font-mono-code font-medium">make setup</code>) in your terminal to
            generate a one-time setup code.
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-lg bg-rose-50 border border-rose-200 p-3 text-sm text-rose-900"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {!ownerInitialized && (
            <div>
              <label
                htmlFor="setup-code"
                className="block text-sm font-medium text-[#0F1D3A] mb-1"
              >
                One-time terminal setup code
              </label>
              <input
                id="setup-code"
                type="text"
                required
                value={setupCode}
                onChange={(e) => setSetupCode(e.target.value)}
                placeholder="ABCD-EFGH-JKLM"
                autoComplete="one-time-code"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono-code uppercase tracking-wider text-[#0F1D3A]"
              />
            </div>
          )}

          <div>
            <label htmlFor="auth-username" className="block text-sm font-medium text-[#0F1D3A] mb-1">
              Local username
            </label>
            <input
              id="auth-username"
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
            />
          </div>

          <div>
            <label htmlFor="auth-password" className="block text-sm font-medium text-[#0F1D3A] mb-1">
              Password (8+ characters)
            </label>
            <input
              id="auth-password"
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={ownerInitialized ? "current-password" : "new-password"}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
            />
          </div>

          {!ownerInitialized && (
            <div>
              <label
                htmlFor="auth-confirm-password"
                className="block text-sm font-medium text-[#0F1D3A] mb-1"
              >
                Confirm password
              </label>
              <input
                id="auth-confirm-password"
                type="password"
                required
                minLength={8}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                autoComplete="new-password"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F1D3A]"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-[#3730A3] hover:bg-[#312E81] disabled:opacity-60 text-white font-medium text-sm py-2.5 px-4 transition-colors cursor-pointer"
          >
            {submitting
              ? "Verifying..."
              : ownerInitialized
                ? "Sign in"
                : "Initialize local workspace"}
          </button>
        </form>

        <p className="mt-6 text-xs text-slate-500">
          Loopback-only workstation session secured with Argon2id, HTTP-only SameSite cookies and
          CSRF verification.
        </p>
      </div>
    </div>
  );
}
