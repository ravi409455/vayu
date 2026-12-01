import { describe, expect, it } from "vitest";
import { spanText, untilFor, when } from "./Notices";

describe("notice length", () => {
  it("1 week from a morning ends at 9 pm on the 7th day and says 7 days", () => {
    expect(untilFor("2026-12-01T08:00", 7)).toBe("2026-12-07T21:00");
    expect(spanText("2026-12-01T08:00", "2026-12-07T21:00")).toMatch(/\(7 days\)/);
  });
  it("Today written late in the evening runs to 9 pm the next day, not a few minutes", () => {
    expect(untilFor("2026-11-30T23:58", 1)).toBe("2026-12-01T21:00");
    expect(untilFor("2026-11-30T19:00", 1)).toBe("2026-12-01T21:00"); // 2 hours left: too short
    expect(untilFor("2026-11-30T08:00", 1)).toBe("2026-11-30T21:00");
    expect(spanText("2026-11-30T20:00", "2026-11-30T21:00")).toMatch(/\(1 hour\)/);
    expect(spanText("2026-11-30T20:59", "2026-11-30T21:00")).toMatch(/\(1 minute\)/);
  });
  it("an end before the start is refused", () => {
    expect(spanText("2026-12-02T08:00", "2026-12-01T08:00")).toBeNull();
  });
});

describe("when", () => {
  const now = new Date("2026-12-01T06:00:00Z");
  it("names the end's day only when it differs", () => {
    expect(when("2026-12-01T04:28:00Z", "2026-12-01T15:30:00Z", now)).toBe("Today, 9:58 am – 9:00 pm");
    expect(when("2026-12-01T04:28:00Z", "2026-12-02T15:30:00Z", now)).toBe("Today, 9:58 am – Tomorrow, 9:00 pm");
  });
});
