"use client";

import { AlertCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { ScoutApiError, scoutApi } from "@/lib/api-client";
import type { AuthStatusResponse } from "@/lib/api-types";

interface AuthGateProps {
  ownerInitialized: boolean;
  hostedInvitesEnabled?: boolean;
  onAuthenticated: (status: AuthStatusResponse) => void;
}

const INVITE_ERROR_COPY: Record<string, { title: string; detail: string }> = {
  invite_expired: {
    title: "Reviewer invitation expired",
    detail:
      "This invitation link has passed its expiry time. Ask the workspace owner for a fresh link to continue reviewing.",
  },
  invite_revoked: {
    title: "Reviewer invitation revoked",
    detail:
      "The workspace owner revoked this reviewer link. Request a new invitation link if review is still needed.",
  },
  invite_not_found: {
    title: "Reviewer invitation not recognized",
    detail: "Verify the full link URL or ask the workspace owner for a valid invitation.",
  },
  session_expired: {
    title: "Reviewer session ended",
    detail: "Your reviewer session expired or was revoked. Open an active reviewer link or sign in as the owner.",
  },
};

export function AuthGate({
  ownerInitialized,
  hostedInvitesEnabled = false,
  onAuthenticated,
}: AuthGateProps) {
  const [setupCode, setSetupCode] = useState("");
  const [username, setUsername] = useState("owner");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inviteNotice, setInviteNotice] = useState<{ title: string; detail: string } | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const code = params.get("invite_error");
    if (code) {
      setInviteNotice(
        INVITE_ERROR_COPY[code] ?? {
          title: "Reviewer access unavailable",
          detail: "Open a valid reviewer invitation link or sign in with the owner account.",
        }
      );
    }
  }, []);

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
        setError("Unable to reach the Talent Market Scout service");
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
      <div className="w-full max-w-[460px] bg-[var(--surface)] border border-[var(--hairline)] rounded-2xl shadow-[var(--shadow-sheet)] p-8">
        <div className="flex items-center gap-3 mb-6">
          <span className="w-10 h-10 rounded-lg bg-[var(--primary)] text-white flex items-center justify-center font-mono-code font-medium text-sm shrink-0">
            TS
          </span>
          <div>
            <h1 className="text-xl font-medium text-[var(--ink)] leading-tight">
              Talent Market Scout
            </h1>
            <p className="text-sm text-[var(--ink-secondary)] mt-1">
              {ownerInitialized
                ? "Owner sign-in for your research workspace"
                : "Initialize your owner account"}
            </p>
          </div>
        </div>

        {inviteNotice && (
          <div
            role="alert"
            className="mb-5 rounded-xl border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 text-sm text-[var(--warn-ink)] flex items-start gap-2.5"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" strokeWidth={1.5} aria-hidden="true" />
            <div className="space-y-1">
              <p className="font-medium text-[var(--ink)]">{inviteNotice.title}</p>
              <p className="text-[13px] text-[var(--ink-secondary)] leading-5">
                {inviteNotice.detail}
              </p>
            </div>
          </div>
        )}

        {!ownerInitialized && (
          <div className="mb-6 rounded-xl bg-[var(--surface-subtle)] p-4 text-sm text-[var(--ink-secondary)] leading-6">
            Run <code className="font-mono-code text-[var(--ink)] font-medium">uv run scout owner init</code> or{" "}
            <code className="font-mono-code text-[var(--ink)] font-medium">make setup</code> in your
            terminal to generate a one-time setup code.
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-5 rounded-xl bg-[var(--danger-bg)] border border-[var(--danger-border)] p-3.5 text-sm text-[var(--danger-ink)]"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {!ownerInitialized && (
            <div>
              <label
                htmlFor="setup-code"
                className="block text-sm font-medium text-[var(--ink)] mb-1.5"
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
                className="w-full h-11 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] font-mono-code text-[var(--ink)] placeholder:text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors duration-150"
              />
            </div>
          )}

          <div>
            <label
              htmlFor="auth-username"
              className="block text-sm font-medium text-[var(--ink)] mb-1.5"
            >
              Username
            </label>
            <input
              id="auth-username"
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              className="w-full h-11 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          <div>
            <label
              htmlFor="auth-password"
              className="block text-sm font-medium text-[var(--ink)] mb-1.5"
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
              className="w-full h-11 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
            />
          </div>

          {!ownerInitialized && (
            <div>
              <label
                htmlFor="auth-confirm-password"
                className="block text-sm font-medium text-[var(--ink)] mb-1.5"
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
                className="w-full h-11 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] hover:border-[var(--border-strong)] transition-colors duration-150"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full h-11 mt-2 rounded-lg bg-[var(--primary)] hover:bg-[var(--primary-hover)] disabled:opacity-50 text-white font-medium text-[15px] px-4 active:scale-[0.985] transition-[background-color,transform] duration-150 cursor-pointer"
          >
            {submitting
              ? "Verifying..."
              : ownerInitialized
                ? "Sign in"
                : "Initialize workspace"}
          </button>
        </form>

        <p className="mt-6 pt-4 border-t border-[var(--hairline)] text-[13px] text-[var(--ink-muted)] leading-5">
          {hostedInvitesEnabled
            ? "Recruiters with a reviewer invitation link enter directly without signing in. Owner sessions use Argon2id, HTTP-only cookies, and CSRF protection."
            : "Workspace sessions are secured with Argon2id, HTTP-only SameSite cookies, and CSRF protection."}
        </p>
      </div>
    </main>
  );
}
