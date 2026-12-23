import { describe, expect, it } from "vitest";
import { CATEGORY_LABELS, categoryLabel } from "./labels";

describe("categoryLabel", () => {
  it("names a built-in category", () => {
    expect(categoryLabel("air_conditioner")).toBe("Air conditioner");
    expect(categoryLabel("other")).toBe("Other");
  });

  it("shows a typed category as typed", () => {
    expect(categoryLabel("Hot tub")).toBe("Hot tub");
  });

  it("has a label for every key the server sends", () => {
    expect(CATEGORY_LABELS.snow_blower).toBe("Snow blower");
    expect(Object.keys(CATEGORY_LABELS)).toHaveLength(25);
  });
});
