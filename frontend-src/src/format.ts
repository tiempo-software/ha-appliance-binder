import type { Appliance } from "./types";

// An ISO date as the browser's locale writes it: "Mar 12, 2026".
export const formatDate = (iso: string | null, language: string) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(language, { year: "numeric", month: "short", day: "numeric" }) : "";

// Today's date as YYYY-MM-DD in Home Assistant's time zone, so a task logged
// from a phone in another zone lands on the same day the server uses.
export function todayIn(timeZone: string | undefined): string {
  try {
    return new Date().toLocaleDateString("sv-SE", timeZone ? { timeZone } : undefined);
  } catch {
    return new Date().toLocaleDateString("sv-SE");
  }
}

export function warrantyText(a: Appliance): string {
  if (a.warranty_days_left === null || a.warranty_end === null) return "";
  if (a.warranty_days_left < 0) return `Warranty ended ${Math.abs(a.warranty_days_left)} days ago`;
  if (a.warranty_days_left === 0) return "Warranty ends today";
  return `Warranty ends in ${a.warranty_days_left} days`;
}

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
