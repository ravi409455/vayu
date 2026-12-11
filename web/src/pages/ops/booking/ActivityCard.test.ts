import { describe, expect, it } from "vitest";
import { activityDetails, activityText } from "./ActivityCard";

describe("activity lines", () => {
  const by = { id: 1, name: "Priya", role: "ops" };
  const line = (r: Partial<Parameters<typeof activityText>[0]>) =>
    activityText(
      { at: "", kind: "changed", by, changes: {}, keys: [], ...r },
      () => "Ravi",
      (k) => (k === "customer_name" ? "Customer name" : k),
      (k) => String(k).toUpperCase(),
    );
  it("says what happened in words", () => {
    expect(line({ kind: "created" })).toBe("Created by Priya");
    expect(line({ changes: { assigned_expert: [null, 5] } })).toBe("Assigned to Ravi by Priya");
    expect(line({ changes: { assigned_expert: [4, 5] } })).toBe("Reassigned to Ravi by Priya");
    expect(line({ changes: { stage: ["submitted", "completed"] }, by: null })).toBe("Completed: every file uploaded");
    expect(line({ changes: { stage: ["in_progress", "assigned"] } })).toBe("Force-released by Priya");
    expect(line({ changes: { stage: ["assigned", "cancelled"] } })).toBe("Cancelled by Priya");
    expect(line({ kind: "taken_over" })).toBe("Priya took the inspection over from the expert");
    expect(line({ kind: "accepted", changes: { slot: "2026-10-14 15:30" as never } })).toMatch(/^Priya accepted the booking for .+3:30/);
    expect(line({ kind: "denied", changes: { reason: "too far" as never } })).toBe("Priya denied the booking · “too far”");
    expect(line({ kind: "denied", changes: { reason: "" as never, voice: { id: "v", seconds: 74 } as never } })).toBe(
      "Priya denied the booking · Voice note 1:14",
    );
    expect(line({ changes: { inspection_time: ["10:00", "11:00"], asked_again: true as never } })).toMatch(/expert asked to answer again$/);
    expect(line({ kind: "given_back" })).toBe("Priya gave the inspection back to the expert");
    expect(
      activityText(
        { at: "", kind: "changed", by, changes: { stage: ["assigned", "cancelled"] }, keys: [] },
        String,
        String,
        String,
        "Customer cancelled",
      ),
    ).toBe("Cancelled by Priya · Reason: Customer cancelled");
    expect(line({ kind: "edited", keys: ["customer_name"] })).toBe("Priya changed Customer name");
    expect(line({ kind: "inspection_edited", keys: ["inspection.a", "inspection.b"] })).toBe("Priya changed 2 answers");
    expect(line({ changes: { inspection_type: ["pdi", "ev"] } })).toBe("Type changed to EV by Priya");
    expect(line({ kind: "media_replaced", keys: ["inspection.odometer_photo"] })).toBe(
      "Priya replaced a file in inspection.odometer_photo",
    );
    expect(line({ kind: "media_added", keys: ["inspection.clip"] })).toBe("Priya added a file to inspection.clip");
    expect(
      line({ kind: "key_checks_changed", keys: ["check.accident"], changes: { "check.accident": ["None seen", "Minor, rear"] } }),
    ).toBe("Priya changed check.accident: None seen → Minor, rear");
    expect(line({ kind: "key_checks_changed", keys: ["check.odo"], changes: { "check.odo": ["", null] } })).toBe(
      "Priya changed check.odo: empty → empty",
    );
    expect(line({ kind: "report_downloaded", changes: { revision: 3 } as never })).toBe("Priya downloaded the report");
    expect(line({ kind: "report_shared", changes: { revision: 3, how: "check_link" } as never })).toBe(
      "Priya copied the report's check link",
    );
  });
  it("check-in, the Start tap and a corrected start read as words", () => {
    expect(line({ changes: { stage: ["assigned", "in_progress"] } })).toBe("Checked in by Priya");
    expect(line({ changes: { began_at: [null, "2026-11-29T06:00:00Z"] } })).toBe("Inspection started 11:30 am");
    expect(
      line({
        kind: "start_corrected",
        changes: { began_at: ["2026-11-29T06:00:00Z", "2026-11-29T06:10:00Z"], reason: "Phone was off" } as never,
      }),
    ).toBe("Start time corrected 11:30 am → 11:40 am by Priya · Reason: Phone was off");
    expect(
      activityDetails(
        { at: "", kind: "start_corrected", by, changes: { began_at: ["a", "b"] }, keys: [] },
        () => "",
        (k) => k,
        (k) => String(k),
      ),
    ).toEqual([]);
  });
});

describe("what changed, on hover", () => {
  const by = { id: 1, name: "Priya", role: "ops" };
  const details = (r: Partial<Parameters<typeof activityDetails>[0]>) =>
    activityDetails(
      { at: "", kind: "edited", by, changes: {}, keys: [], ...r },
      () => "Ravi",
      (k) => ({ customer_phone: "Customer phone", "inspection.odometer": "Odometer" })[k] ?? k,
      (k) => String(k).toUpperCase(),
    );
  it("lists each changed value as old → new", () => {
    expect(details({ changes: { customer_phone: ["9800000000", "9700000000"] } })).toEqual(["Customer phone: 9800000000 → 9700000000"]);
    expect(details({ kind: "inspection_edited", changes: { "inspection.odometer": [42000, 42100] } })).toEqual(["Odometer: 42000 → 42100"]);
  });
  it("says empty, Yes/No, joins lists and names people and types", () => {
    expect(details({ changes: { note: [null, "Scratch"], ok: [false, true], colours: [["red"], ["red", "blue"]] } })).toEqual([
      "note: empty → Scratch",
      "ok: No → Yes",
      "colours: red → red, blue",
    ]);
    expect(details({ kind: "changed", changes: { assigned_expert: [4, 5], inspection_type: ["pdi", "ev"] } })).toEqual([
      "assigned_expert: Ravi → Ravi",
      "inspection_type: PDI → EV",
    ]);
    expect(details({ kind: "changed", changes: { assigned_expert: [null, 5] } })).toEqual([]); // the line says it
  });
  it("leaves out what the line already says and rows with no values", () => {
    expect(details({ kind: "changed", changes: { stage: ["assigned", "in_progress"] } })).toEqual([]);
    expect(details({ kind: "key_checks_changed", changes: { "check.a": ["x", "y"] } })).toEqual([]);
    expect(details({ keys: ["customer_name"] })).toEqual([]); // an old row: only the field name was kept
  });

  it("names a choice by its label, not its key (owner 2026-12-08)", () => {
    const got = activityDetails(
      {
        at: "",
        kind: "review_edited",
        by,
        keys: [],
        changes: { "review.outcome": ["cancelled_after_wait", "completed"], "review.tags": [["a"], ["a", "b"]] },
      },
      () => "Ravi",
      (k) => k,
      (k) => String(k),
      (_k, v) => ({ cancelled_after_wait: "Cancelled after waiting", completed: "Completed", a: "A", b: "B" })[String(v)],
    );
    expect(got).toEqual(["review.outcome: Cancelled after waiting → Completed", "review.tags: A → A, B"]);
  });
});
