import { describe, expect, it } from "vitest";
import { spanText, untilFor } from "./Notices";

describe("notice length", () => {
  it("1 week from a morning ends at 9 pm on the 7th day and says 7 days", () => {
    expect(untilFor("2026-12-01T08:00", 7)).toBe("2026-12-07T21:00");
    expect(spanText("2026-12-01T08:00", "2026-12-07T21:00")).toMatch(/\(7 days\)/);
  });
  it("Today after 9 pm still ends after it starts", () => {
    expect(untilFor("2026-11-30T21:57", 1)).toBe("2026-11-30T23:59");
    expect(spanText("2026-11-30T21:57", "2026-11-30T23:59")).toMatch(/\(2 hours\)/);
  });
  it("an end before the start is refused", () => {
    expect(spanText("2026-12-02T08:00", "2026-12-01T08:00")).toBeNull();
  });
});
