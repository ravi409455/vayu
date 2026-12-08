import { describe, expect, it } from "vitest";
import { dateRange, viewQuery } from "./bookingViews";
import { dayWindow } from "./schedule";

const NOW = new Date(2026, 10, 23, 14, 20); // Mon 23 Nov 2026, 2:20 pm

describe("booking views", () => {
  it("each saved view asks the server for the right slice", () => {
    expect(viewQuery("today", NOW)).toEqual({ date_from: "2026-11-23", date_to: "2026-11-23", order: "schedule" });
    expect(viewQuery("unassigned", NOW)).toMatchObject({ stage: "draft" });
    expect(viewQuery("uploading", NOW)).toEqual({ stage: "submitted" });
    expect(viewQuery("upcoming", NOW)).toEqual({ upcoming: "1", order: "schedule" });
    expect(viewQuery("all", NOW)).toEqual({});
  });
  it("each Date choice covers the right days (India's today)", () => {
    const none = { from: "", to: "" };
    expect(dateRange("today", none, NOW)).toEqual({ date_from: "2026-11-23", date_to: "2026-11-23" });
    expect(dateRange("tomorrow", none, NOW)).toEqual({ date_from: "2026-11-24", date_to: "2026-11-24" });
    expect(dateRange("next7", none, NOW)).toEqual({ date_from: "2026-11-23", date_to: "2026-11-29" });
    expect(dateRange("yesterday", none, NOW)).toEqual({ date_from: "2026-11-22", date_to: "2026-11-22" });
    expect(dateRange("last7", none, NOW)).toEqual({ date_from: "2026-11-17", date_to: "2026-11-23" });
    expect(dateRange("month", none, NOW)).toEqual({ date_from: "2026-11-01", date_to: "2026-11-30" });
    expect(dateRange("month", none, new Date(2028, 1, 10, 12))).toEqual({ date_from: "2028-02-01", date_to: "2028-02-29" });
    expect(dateRange("custom", { from: "2026-11-01", to: "" }, NOW)).toEqual({ date_from: "2026-11-01" });
    expect(dateRange("any", none, NOW)).toEqual({});
  });
  it("the schedule spans at least 9 am to 9 pm and grows to fit early or late jobs", () => {
    expect(dayWindow([])).toEqual([9, 21]);
    expect(
      dayWindow([
        { start: 7.5, end: 8.5 },
        { start: 20.25, end: 21.25 },
      ]),
    ).toEqual([7, 22]);
  });
});
