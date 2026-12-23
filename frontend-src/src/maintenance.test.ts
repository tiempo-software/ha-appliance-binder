import { describe, expect, it } from "vitest";
import { dueText } from "./maintenance";
import type { MaintenanceTask } from "./types";

const task = (days_until_due: number | null): MaintenanceTask => ({ days_until_due }) as MaintenanceTask;

describe("dueText", () => {
  it("covers every state", () => {
    expect(dueText(task(null))).toBe("Not logged yet");
    expect(dueText(task(-4))).toBe("Overdue by 4 days");
    expect(dueText(task(0))).toBe("Due today");
    expect(dueText(task(1))).toBe("Due tomorrow");
    expect(dueText(task(12))).toBe("Due in 12 days");
  });
});
