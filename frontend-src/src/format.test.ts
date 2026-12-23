import { describe, expect, it } from "vitest";
import { formatBytes, formatDate, nextTaskLine, todayIn, warrantyText } from "./format";
import type { Appliance, MaintenanceTask } from "./types";

const appliance = (over: Partial<Appliance>): Appliance =>
  ({
    appliance_id: "a",
    name: "Dishwasher",
    warranty_end: null,
    warranty_days_left: null,
    tasks: [],
    files: [],
    ...over,
  }) as Appliance;

const task = (over: Partial<MaintenanceTask>): MaintenanceTask =>
  ({ task_id: "t", name: "Replace filter", days_until_due: null, ...over }) as MaintenanceTask;

describe("formatBytes", () => {
  it("uses decimal units and never shows 0 KB for a real file", () => {
    expect(formatBytes(1)).toBe("1 KB");
    expect(formatBytes(412_000)).toBe("412 KB");
    expect(formatBytes(3_200_000)).toBe("3.2 MB");
    expect(formatBytes(1_100_000_000)).toBe("1.1 GB");
  });
});

describe("formatDate", () => {
  it("reads an ISO date as a local calendar day, not UTC", () => {
    expect(formatDate("2026-03-12", "en-US")).toBe("Mar 12, 2026");
    expect(formatDate(null, "en-US")).toBe("");
  });
});

describe("todayIn", () => {
  it("gives YYYY-MM-DD in the given zone and survives a bad zone", () => {
    expect(todayIn("America/Los_Angeles")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(todayIn("Not/AZone")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(todayIn(undefined)).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });
});

describe("warrantyText", () => {
  it("says nothing without warranty data", () => {
    expect(warrantyText(appliance({}))).toBe("");
  });
  it("counts days both ways", () => {
    expect(warrantyText(appliance({ warranty_end: "2026-03-12", warranty_days_left: 20 }))).toBe("Warranty ends in 20 days");
    expect(warrantyText(appliance({ warranty_end: "2026-03-12", warranty_days_left: 0 }))).toBe("Warranty ends today");
    expect(warrantyText(appliance({ warranty_end: "2026-03-12", warranty_days_left: -8 }))).toBe("Warranty ended 8 days ago");
  });
});

describe("nextTaskLine", () => {
  it("ignores tasks never logged", () => {
    expect(nextTaskLine(appliance({ tasks: [task({})] }))).toBeNull();
  });
  it("picks the soonest task and marks due and overdue", () => {
    const a = appliance({
      tasks: [task({ name: "Annual service", days_until_due: 200 }), task({ name: "Replace filter", days_until_due: 7 })],
    });
    expect(nextTaskLine(a)).toEqual({ text: "Replace filter due in 7 days", due: false });
    expect(nextTaskLine(appliance({ tasks: [task({ days_until_due: 1 })] }))).toEqual({ text: "Replace filter due tomorrow", due: false });
    expect(nextTaskLine(appliance({ tasks: [task({ days_until_due: 0 })] }))).toEqual({ text: "Replace filter due today", due: true });
    expect(nextTaskLine(appliance({ tasks: [task({ days_until_due: -1 })] }))).toEqual({ text: "Replace filter overdue by 1 day", due: true });
    expect(nextTaskLine(appliance({ tasks: [task({ days_until_due: -3 })] }))).toEqual({ text: "Replace filter overdue by 3 days", due: true });
  });
});
