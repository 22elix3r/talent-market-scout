function currencySymbol(currency: string): string {
  switch (currency.toUpperCase()) {
    case "INR":
      return "₹";
    case "GBP":
      return "£";
    case "CAD":
      return "C$";
    case "AUD":
      return "A$";
    default:
      return "$";
  }
}

function formatDecimalHalfUp(value: number, places: number): string {
  const factor = 10 ** places;
  return (Math.round((value + Number.EPSILON) * factor) / factor).toFixed(places);
}

export function formatMoney(amount: number | null | undefined, currency: string): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) {
    return "Unavailable";
  }
  const rounded = Math.round(amount);
  const code = currency.toUpperCase();
  if (code === "INR") {
    if (rounded >= 10_000_000) {
      return `₹${formatDecimalHalfUp(rounded / 10_000_000, 2)} Cr`;
    }
    if (rounded >= 100_000) {
      return `₹${formatDecimalHalfUp(rounded / 100_000, 1)} LPA`;
    }
    return `₹${rounded.toLocaleString("en-IN")}`;
  }
  const locale = code === "GBP" ? "en-GB" : "en-US";
  return `${currencySymbol(code)}${rounded.toLocaleString(locale)}`;
}

export function formatMoneyExact(amount: number | null | undefined, currency: string): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) {
    return "Unavailable";
  }
  const rounded = Math.round(amount);
  const code = currency.toUpperCase();
  if (code === "INR") {
    return `₹${rounded.toLocaleString("en-IN")}`;
  }
  const locale = code === "GBP" ? "en-GB" : "en-US";
  return `${currencySymbol(code)}${rounded.toLocaleString(locale)}`;
}

export function formatPct(ratio: number | null | undefined): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) {
    return "—";
  }
  return `${(ratio * 100).toFixed(1)}%`;
}

export function formatWholePct(ratio: number | null | undefined): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) {
    return "—";
  }
  return `${Math.round(ratio * 100)}%`;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

/** Quiet text color for confidence labels (no boxed pill clutter) */
export function confidenceTextClasses(level: string): string {
  if (level === "High") {
    return "text-[var(--positive-ink)]";
  }
  if (level === "Medium") {
    return "text-[var(--warn-ink)]";
  }
  return "text-[var(--ink-muted)]";
}

/** Quiet semantic dot color for hiring outlook */
export function outlookDotClasses(label: string): string {
  if (label === "Favourable") {
    return "bg-[var(--positive-ink)]";
  }
  if (label === "Hard to fill") {
    return "bg-[var(--danger-ink)]";
  }
  return "bg-[var(--accent)]";
}

/** Quiet text color for run/record statuses (used without heavy badge boxes) */
export function statusTextClasses(status: string): string {
  if (status === "completed" || status === "included") {
    return "text-[var(--positive-ink)]";
  }
  if (
    status === "partial" ||
    status === "insufficient_evidence" ||
    status === "uncertain" ||
    status === "unprocessed"
  ) {
    return "text-[var(--warn-ink)]";
  }
  if (status === "running" || status === "awaiting_answers" || status === "awaiting_approval") {
    return "text-[var(--accent)]";
  }
  if (status === "failed" || status === "retryable_error") {
    return "text-[var(--danger-ink)]";
  }
  return "text-[var(--ink-muted)]";
}

export function statusDotClasses(status: string): string {
  if (status === "completed" || status === "included") {
    return "bg-[var(--positive-ink)]";
  }
  if (
    status === "partial" ||
    status === "insufficient_evidence" ||
    status === "uncertain" ||
    status === "unprocessed"
  ) {
    return "bg-[var(--warn-ink)]";
  }
  if (status === "running" || status === "awaiting_answers" || status === "awaiting_approval") {
    return "bg-[var(--accent)]";
  }
  if (status === "failed" || status === "retryable_error") {
    return "bg-[var(--danger-ink)]";
  }
  return "bg-[var(--ink-muted)]";
}

export function humanizeStatus(status: string): string {
  const map: Record<string, string> = {
    queued: "Queued",
    running: "Researching",
    awaiting_answers: "Needs clarification",
    awaiting_approval: "Review search plan",
    completed: "Completed",
    partial: "Partial data",
    insufficient_evidence: "Insufficient evidence",
    retryable_error: "Retryable error",
    failed: "Action needed",
    cancelled: "Cancelled",
    expired: "Expired",
  };
  return map[status] ?? status;
}

export function humanizeStage(stage: string | null | undefined): string {
  if (!stage) return "Queued";
  const base = stage.split(":")[0];
  const map: Record<string, string> = {
    queued: "Queued",
    running: "Starting run",
    interpret_request: "Interpreting request",
    clarify_interrupt: "Needs clarification",
    plan_search: "Planning search",
    plan_review_interrupt: "Review search plan",
    select_search: "Selecting search query",
    execute_search: "Fetching postings",
    normalize_dedupe: "Normalizing postings",
    analyze_batch: "Analyzing postings",
    analyze_sequential: "Analyzing postings",
    merge_analyses: "Checking coverage",
    broaden_scope: "Broadening search",
    compute_metrics: "Computing metrics",
    compose_brief: "Drafting brief",
    render_outputs: "Rendering brief",
    completed: "Finalizing brief",
  };
  if (map[base]) return map[base];
  return base.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function humanizeInclusion(status: string): string {
  const map: Record<string, string> = {
    included: "Included",
    excluded: "Excluded",
    uncertain: "Uncertain",
    duplicate: "Duplicate",
    unprocessed: "Unprocessed",
  };
  return map[status] ?? status;
}
