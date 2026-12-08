import { describe, expect, it } from "vitest";
import { allowedActions, checkedIn } from "./actions";

const all = () => true;
const of = (stage: string) => [...allowedActions({ stage } as never, all)].sort();

describe("booking actions follow the server's stage rules (F-011 / F-126)", () => {
  it("offers only what the server accepts in each stage", () => {
    expect(of("draft")).toEqual(["assign", "cancel", "reschedule", "type"]);
    expect(of("assigned")).toEqual(["assign", "cancel", "reschedule", "type"]);
    expect(of("in_progress")).toEqual(["cancel", "release"]); // no reschedule, no reassign: release first
    expect(of("submitted")).toEqual([]); // not cancelled, not reassigned
    expect(of("completed")).toEqual([]);
    expect(of("cancelled")).toEqual([]);
  });
  it("and only with the permission", () => {
    expect([...allowedActions({ stage: "draft" } as never, (p) => p === "bookings.cancel")]).toEqual(["cancel"]);
  });
  it("the Review opens from the check-in on, also after a cancel, never before it (owner 2026-12-07)", () => {
    const at = "2026-12-07T10:00:00+05:30";
    for (const stage of ["in_progress", "submitted", "completed", "cancelled"])
      expect(checkedIn({ stage, started_at: at } as never)).toBe(true);
    expect(checkedIn({ stage: "cancelled", started_at: null } as never)).toBe(false); // cancelled before arrival
    expect(checkedIn({ stage: "assigned", started_at: null } as never)).toBe(false);
  });
});
