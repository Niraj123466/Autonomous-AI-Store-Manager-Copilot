export type BadgeTone = "green" | "amber" | "red" | "blue" | "slate";

const TONE_CLASSES: Record<BadgeTone, string> = {
  green: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  amber: "bg-amber-50 text-amber-700 ring-amber-600/20",
  red: "bg-rose-50 text-rose-700 ring-rose-600/20",
  blue: "bg-sky-50 text-sky-700 ring-sky-600/20",
  slate: "bg-slate-100 text-slate-700 ring-slate-500/20",
};

export function inferBadgeTone(value: string): BadgeTone {
  const normalized = value.toLowerCase().replace(/^exec:\s*/, "").trim();
  if (
    ["active", "healthy", "approved", "completed", "resolved", "ok", "success"].includes(
      normalized
    )
  ) {
    return "green";
  }
  if (
    [
      "paused",
      "pending",
      "pending_confirmation",
      "pending_approval",
      "awaiting_h_approval",
      "awaiting_task_completion",
      "degraded",
      "medium",
      "acknowledged",
      "reconciliation_required",
    ].includes(normalized)
  ) {
    return "amber";
  }
  if (
    [
      "critical",
      "high",
      "rejected",
      "failed",
      "failure",
      "unreachable",
      "expired",
      "blocked",
    ].includes(normalized)
  ) {
    return "red";
  }
  if (["executing", "queued", "in_progress", "open", "read_only"].includes(normalized)) {
    return "blue";
  }
  return "slate";
}

export function StatusBadge({ label, tone }: { label: string; tone?: BadgeTone }) {
  const resolved = tone ?? inferBadgeTone(label);
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${TONE_CLASSES[resolved]}`}
    >
      {label}
    </span>
  );
}

