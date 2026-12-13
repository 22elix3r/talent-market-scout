"use client";

import {
  Activity,
  BookOpen,
  Compass,
  GitCompare,
  LogOut,
  Sliders,
} from "lucide-react";

import type { ReviewerInviteBudgetSummary } from "@/lib/api-types";

export type NavTab = "workspace" | "library" | "compare" | "preferences" | "diagnostics";

interface TopBarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  activeMode: "offline_demo" | "live_research";
  username: string;
  isReviewer?: boolean;
  reviewerInvite?: ReviewerInviteBudgetSummary | null;
  onLogout: () => void;
}

const NAV_ITEMS: { id: NavTab; label: string; icon: typeof Compass }[] = [
  { id: "workspace", label: "Workspace", icon: Compass },
  { id: "library", label: "Library", icon: BookOpen },
  { id: "compare", label: "Compare", icon: GitCompare },
  { id: "preferences", label: "Preferences", icon: Sliders },
  { id: "diagnostics", label: "Diagnostics", icon: Activity },
];

function userInitials(name: string): string {
  const cleaned = name.trim();
  if (!cleaned) return "OW";
  const parts = cleaned.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

export function TopBar({
  activeTab,
  onSelectTab,
  activeMode,
  username,
  isReviewer = false,
  reviewerInvite = null,
  onLogout,
}: TopBarProps) {
  const visibleNavItems = isReviewer
    ? NAV_ITEMS.filter((item) => item.id !== "diagnostics" && item.id !== "preferences")
    : NAV_ITEMS;

  return (
    <header className="no-print bg-[var(--surface)] border-b border-[var(--hairline)]">
      <div className="max-w-[1440px] mx-auto px-4 sm:px-6 lg:px-8 flex flex-wrap items-center justify-between gap-x-6 gap-y-0">
        {/* Brand & mode */}
        <div className="h-14 flex items-center gap-3">
          <button
            type="button"
            onClick={() => onSelectTab("workspace")}
            className="flex items-center gap-2.5 text-left cursor-pointer rounded-lg py-1 pr-1 transition-opacity duration-150 hover:opacity-85"
          >
            <span className="w-7 h-7 rounded-md bg-[var(--primary)] text-white flex items-center justify-center font-mono-code font-medium text-xs shrink-0">
              TS
            </span>
            <span className="text-[15px] font-medium text-[var(--ink)] leading-none">
              Talent Market Scout
            </span>
          </button>

          <span className="hidden sm:inline-block h-4 w-px bg-[var(--hairline)]" aria-hidden="true" />

          <span className="inline-flex items-center gap-2 text-xs text-[var(--ink-secondary)]">
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                activeMode === "live_research"
                  ? "bg-[var(--positive-ink)]"
                  : "bg-[var(--ink-muted)]"
              }`}
              aria-hidden="true"
            />
            <span>{activeMode === "live_research" ? "Live Research" : "Offline Demo"}</span>
          </span>
        </div>

        {/* Joveo-style horizontal underline navigation tabs */}
        <nav
          aria-label="Primary workspace navigation"
          className="order-3 lg:order-2 w-full lg:w-auto flex items-center gap-1 overflow-x-auto border-t border-[var(--hairline)] lg:border-t-0 -mx-4 px-4 sm:-mx-6 sm:px-6 lg:mx-0 lg:px-0"
        >
          {visibleNavItems.map(({ id, label, icon: Icon }) => {
            const selected = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                aria-current={selected ? "page" : undefined}
                onClick={() => onSelectTab(id)}
                className={`relative inline-flex items-center gap-2 h-12 lg:h-14 px-3 text-[14px] whitespace-nowrap shrink-0 transition-colors duration-150 cursor-pointer ${
                  selected
                    ? "text-[var(--ink)] font-medium"
                    : "text-[var(--ink-secondary)] font-normal hover:text-[var(--ink)]"
                }`}
              >
                <Icon
                  className={`w-4 h-4 shrink-0 ${
                    selected ? "text-[var(--accent)]" : "text-[var(--ink-muted)]"
                  }`}
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <span>{label}</span>
                {selected && (
                  <span
                    className="absolute inset-x-3 bottom-0 h-0.5 bg-[var(--accent)] rounded-t"
                    aria-hidden="true"
                  />
                )}
              </button>
            );
          })}
        </nav>

        {/* User profile & sign out (matching Joveo MOJO header utility cluster) */}
        <div className="order-2 lg:order-3 h-14 flex items-center gap-3 text-xs">
          {isReviewer && reviewerInvite && (
            <span
              data-testid="reviewer-budget-pill"
              className="hidden md:inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)] px-2.5 py-1 text-xs font-medium text-[var(--accent)] tabular-nums"
              title={`Shared live-run budget for "${reviewerInvite.label}"`}
            >
              <span>Reviewer</span>
              <span aria-hidden="true">·</span>
              <span>
                {reviewerInvite.remaining_live_runs}/{reviewerInvite.max_live_runs} live runs left
              </span>
            </span>
          )}
          <div className="hidden sm:flex items-center gap-2">
            <span
              className="w-7 h-7 rounded-full bg-[var(--ink)] text-white flex items-center justify-center font-medium text-xs tracking-normal"
              aria-hidden="true"
            >
              {isReviewer ? "RV" : userInitials(username)}
            </span>
            <span className="text-[var(--ink-secondary)]">
              {isReviewer ? "Reviewer" : username}
            </span>
          </div>
          <button
            type="button"
            onClick={onLogout}
            className="inline-flex items-center gap-1.5 h-8 rounded-lg px-2.5 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] active:scale-[0.98] transition-[background-color,color,transform] duration-150 cursor-pointer"
          >
            <LogOut className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>{isReviewer ? "End session" : "Sign out"}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
