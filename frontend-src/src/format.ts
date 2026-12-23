import type { Appliance } from "./types";

// Bytes as people read them: "412 KB", "3.2 MB", "1.1 GB". Decimal units,
// the same as Home Assistant's data size sensors.
export function formatBytes(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(n / 1e3))} KB`;
}

/**
 * The soonest maintenance task as one line: "Replace filter due in 7 days".
 * Tasks never logged have no date and are left out. `due` marks today or
 * overdue, the only state that gets colour.
 */
export function nextTaskLine(a: Appliance): { text: string; due: boolean } | null {
  const dated = a.tasks.filter((t) => t.days_until_due !== null);
  if (!dated.length) return null;
  const next = dated.reduce((best, t) => ((t.days_until_due ?? 0) < (best.days_until_due ?? 0) ? t : best));
  const d = next.days_until_due ?? 0;
  if (d < 0) return { text: `${next.name} overdue by ${-d} ${d === -1 ? "day" : "days"}`, due: true };
  if (d === 0) return { text: `${next.name} due today`, due: true };
  if (d === 1) return { text: `${next.name} due tomorrow`, due: false };
  return { text: `${next.name} due in ${d} days`, due: false };
}
