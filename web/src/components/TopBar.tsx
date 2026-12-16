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
import { formatShortDate } from "@/lib/format";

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
      <div className="scout-shell flex flex-wrap items-center justify-between gap-x-6 gap-y-0">
        {/* Brand & mode */}
        <div className="h-[60px] flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={() => onSelectTab("workspace")}
            className="flex items-center gap-2.5 text-left cursor-pointer rounded-lg py-1 pr-1 transition-opacity duration-150 hover:opacity-85 shrink-0"
          >
            <span className="w-8 h-8 rounded-lg bg-[var(--primary)] text-white flex items-center justify-center font-mono-code font-medium text-[13px] shrink-0">
              TS
            </span>
            <span className="text-[16px] font-medium text-[var(--ink)] leading-none whitespace-nowrap">
              Talent Market Scout
            </span>
          </button>

          <span
            className="hidden sm:inline-block h-4 w-px bg-[var(--hairline)] shrink-0"
            aria-hidden="true"
          />

          <span className="hidden sm:inline-flex items-center gap-2 text-[13px] text-[var(--ink-secondary)] whitespace-nowrap">
            <span
              className={`w-2 h-2 rounded-full shrink-0 ${
                activeMode === "live_research"
                  ? "bg-[var(--positive-ink)]"
                  : "bg-[var(--ink-muted)]"
              }`}
              aria-hidden="true"
            />
            <span>{activeMode === "live_research" ? "Live Research" : "Offline Demo"}</span>
          </span>
        </div>

        {/* Horizontal underline navigation tabs */}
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
                className={`relative inline-flex items-center gap-2 h-12 lg:h-[60px] px-3.5 text-[15px] whitespace-nowrap shrink-0 transition-colors duration-150 cursor-pointer ${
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

        {/* Account utility cluster */}
        <div className="order-2 lg:order-3 h-[60px] flex items-center gap-3 text-sm shrink-0">
          {isReviewer && reviewerInvite && (
            <span
              data-testid="reviewer-budget-pill"
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-1 text-[13px] font-medium text-[var(--accent)] tabular-nums whitespace-nowrap"
              title={
                reviewerInvite.max_live_runs <= 0
                  ? `Unlimited live runs for "${reviewerInvite.label}" (${reviewerInvite.live_runs_used} run${reviewerInvite.live_runs_used === 1 ? "" : "s"} used) · expires ${formatShortDate(reviewerInvite.expires_at_utc)}`
                  : `Shared live-run budget for "${reviewerInvite.label}" · expires ${formatShortDate(reviewerInvite.expires_at_utc)}`
              }
            >
              <span className="hidden sm:inline">Reviewer</span>
              <span className="hidden sm:inline" aria-hidden="true">
                ·
              </span>
              <span>
                {reviewerInvite.max_live_runs <= 0
                  ? "Unlimited live runs"
                  : `${reviewerInvite.remaining_live_runs}/${reviewerInvite.max_live_runs} live runs left`}
              </span>
            </span>
          )}
          <div className="hidden md:flex items-center gap-2">
            <span
              className="w-8 h-8 rounded-full bg-[var(--ink)] text-white flex items-center justify-center font-medium text-[13px]"
              aria-hidden="true"
            >
              {isReviewer ? "RV" : userInitials(username)}
            </span>
            <span className="text-[14px] text-[var(--ink-secondary)] max-w-[140px] truncate">
              {isReviewer ? "Reviewer" : username}
            </span>
          </div>
          <button
            type="button"
            onClick={onLogout}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg px-3 text-[14px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] active:scale-[0.98] transition-[background-color,color,transform] duration-150 cursor-pointer whitespace-nowrap"
          >
            <LogOut className="w-4 h-4 text-[var(--ink-muted)]" strokeWidth={1.5} aria-hidden="true" />
            <span>{isReviewer ? "End session" : "Sign out"}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
