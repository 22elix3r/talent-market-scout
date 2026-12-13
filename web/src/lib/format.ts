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

export function formatMoney(amount: number | null | undefined, currency: string): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) {
    return "Unavailable";
  }
  const rounded = Math.round(amount);
  const code = currency.toUpperCase();
  if (code === "INR") {
    if (rounded >= 10_000_000) {
      return `₹${(rounded / 10_000_000).toFixed(2)} Cr`;
    }
    if (rounded >= 100_000) {
      return `₹${(rounded / 100_000).toFixed(1)} LPA`;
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

export function confidenceBadgeClasses(level: string): string {
  if (level === "High") {
    return "bg-emerald-50 text-emerald-900 border-emerald-300";
  }
  if (level === "Medium") {
    return "bg-amber-50 text-amber-900 border-amber-300";
  }
  return "bg-slate-100 text-slate-800 border-slate-300";
}

export function outlookBadgeClasses(label: string): string {
  if (label === "Favourable") {
    return "bg-emerald-50 text-emerald-900 border-emerald-300";
  }
  if (label === "Hard to fill") {
    return "bg-rose-50 text-rose-900 border-rose-300";
  }
  return "bg-indigo-50 text-indigo-950 border-indigo-300";
}

export function statusBadgeClasses(status: string): string {
  if (status === "completed") return "bg-emerald-50 text-emerald-900 border-emerald-300";
  if (status === "partial" || status === "insufficient_evidence") {
    return "bg-amber-50 text-amber-900 border-amber-300";
  }
  if (status === "awaiting_answers" || status === "awaiting_approval") {
    return "bg-indigo-50 text-indigo-900 border-indigo-300";
  }
  if (status === "failed" || status === "retryable_error") {
    return "bg-rose-50 text-rose-900 border-rose-300";
  }
  return "bg-slate-100 text-slate-700 border-slate-300";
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
