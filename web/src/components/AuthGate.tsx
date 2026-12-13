"use client";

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
      setError("Passwords do not match");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters long");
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
        setError("Unable to reach the local Scout service");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main
      id="main-content"
      tabIndex={-1}
      className="min-h-screen flex items-center justify-center px-4 py-12 bg-[var(--canvas)] focus:outline-none"
    >
      <div className="w-full max-w-[420px] bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-8">
        <div className="flex items-center gap-3 mb-6">
          <span className="w-9 h-9 rounded-lg bg-[var(--primary)] text-white flex items-center justify-center font-mono-code font-medium text-xs shrink-0">
            TS
          </span>
          <div>
            <h1 className="text-lg font-medium text-[var(--ink)] leading-tight">
              Talent Market Scout
            </h1>
            <p className="text-[13px] text-[var(--ink-secondary)] mt-1">
              {ownerInitialized
                ? "Sign in to your local research workspace"
                : "Initialize your local owner account"}
            </p>
          </div>
        </div>

        {!ownerInitialized && (
          <div className="mb-6 rounded-lg bg-[var(--surface-subtle)] p-4 text-[13px] text-[var(--ink-secondary)] leading-5">
            Run <code className="font-mono-code text-[var(--ink)] font-medium">uv run scout owner init</code> or{" "}
            <code className="font-mono-code text-[var(--ink)] font-medium">make setup</code> in your
            terminal to generate a one-time setup code.
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-5 rounded-lg bg-[var(--danger-bg)] border border-[var(--danger-border)] p-3 text-[13px] text-[var(--danger-ink)]"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {!ownerInitialized && (
            <div>
              <label
                htmlFor="setup-code"
                className="block text-[13px] font-medium text-[var(--ink)] mb-2"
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
                className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm font-mono-code text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
              />
            </div>
          )}

          <div>
            <label
              htmlFor="auth-username"
              className="block text-[13px] font-medium text-[var(--ink)] mb-2"
            >
              Local username
            </label>
            <input
              id="auth-username"
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div>
            <label
              htmlFor="auth-password"
              className="block text-[13px] font-medium text-[var(--ink)] mb-2"
            >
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
              className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          {!ownerInitialized && (
            <div>
              <label
                htmlFor="auth-confirm-password"
                className="block text-[13px] font-medium text-[var(--ink)] mb-2"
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
                className="w-full h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full h-10 mt-2 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-50 text-white font-medium text-sm px-4 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            {submitting
              ? "Verifying..."
              : ownerInitialized
                ? "Sign in"
                : "Initialize local workspace"}
          </button>
        </form>

        <p className="mt-6 pt-4 border-t border-[var(--hairline)] text-xs text-[var(--ink-muted)] leading-5">
          Loopback-only workstation session secured with Argon2id, HTTP-only SameSite cookies, and
          CSRF verification.
        </p>
      </div>
    </main>
  );
}
