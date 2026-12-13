"use client";

import {
  Activity,
  BookOpen,
  Compass,
  GitCompare,
  LogOut,
  Sliders,
} from "lucide-react";

export type NavTab = "workspace" | "library" | "compare" | "preferences" | "diagnostics";

interface TopBarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  activeMode: "offline_demo" | "live_research";
  username: string;
  onLogout: () => void;
}

const NAV_ITEMS: { id: NavTab; label: string; icon: typeof Compass }[] = [
  { id: "workspace", label: "Workspace", icon: Compass },
  { id: "library", label: "Library", icon: BookOpen },
  { id: "compare", label: "Compare", icon: GitCompare },
  { id: "preferences", label: "Preferences", icon: Sliders },
  { id: "diagnostics", label: "Diagnostics", icon: Activity },
];

export function TopBar({
  activeTab,
  onSelectTab,
  activeMode,
  username,
  onLogout,
}: TopBarProps) {
  return (
    <header className="no-print sticky top-0 z-30 bg-white border-b border-slate-200">
      <div className="max-w-[1440px] mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => onSelectTab("workspace")}
            className="flex items-center gap-2.5 text-left cursor-pointer"
          >
            <span className="w-8 h-8 rounded-lg bg-[#0F1D3A] text-white flex items-center justify-center font-bold text-sm">
              TS
            </span>
            <span>
              <span className="block text-sm font-bold text-[#0F1D3A] leading-tight">
                Talent Market Scout
              </span>
              <span className="block text-xs text-slate-600 leading-tight">
                Evidence-backed hiring briefs
              </span>
            </span>
          </button>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
              activeMode === "live_research"
                ? "bg-emerald-50 text-emerald-900 border-emerald-300"
                : "bg-indigo-50 text-indigo-950 border-indigo-200"
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                activeMode === "live_research" ? "bg-emerald-600" : "bg-indigo-600"
              }`}
              aria-hidden="true"
            />
            {activeMode === "live_research" ? "Live Research" : "Offline Demo"}
          </span>
        </div>

        <nav aria-label="Primary workspace navigation" className="flex flex-wrap items-center gap-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const selected = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                aria-current={selected ? "page" : undefined}
                onClick={() => onSelectTab(id)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors cursor-pointer ${
                  selected
                    ? "bg-[#EEF2FF] text-[#3730A3]"
                    : "text-slate-700 hover:bg-slate-100 hover:text-[#0F1D3A]"
                }`}
              >
                <Icon className="w-4 h-4" aria-hidden="true" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-2 text-xs text-slate-600">
          <span className="hidden sm:inline font-medium text-slate-700">{username}</span>
          <button
            type="button"
            onClick={onLogout}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <LogOut className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Sign out</span>
          </button>
        </div>
      </div>
    </header>
  );
}
