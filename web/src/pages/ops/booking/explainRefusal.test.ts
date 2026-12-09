import { describe, expect, it } from "vitest";
import { explainRefusal } from "./InspectionTab";

// a refused save says why (owner, 2026-12-09): the photo shown because Windshield has a problem
const f = (key: string, label: string, extra: Record<string, unknown> = {}) => ({
  key,
  label,
  config: {},
  required: false,
  required_if: null,
  show_if: null,
  ...extra,
});
const tree = {
  pages: [
    {
      sections: [
        {
          fields: [
            f("windshield", "Windshield", {
              config: {
                options: [
                  { key: "ok", label: "Ok" },
                  { key: "scratches", label: "Scratches" },
                ],
              },
            }),
            f("windshield_photos", "Windshield Photo", {
              required: true,
              show_if: { some: [{ var: "inspection.windshield" }, { in: [{ var: "" }, ["scratches"]] }] },
            }),
            f("odometer", "Odometer"),
          ],
        },
      ],
    },
  ],
} as never;

describe("explainRefusal", () => {
  it("names what is needed and why, and what needs a fix", () => {
    const r = explainRefusal(
      tree,
      "inspection",
      { windshield: ["scratches"] },
      { windshield_photos: "This is required.", odometer: "Too high." },
    );
    expect(r.errors.windshield_photos).toBe('Needed because Windshield is "Scratches".');
    expect(r.errors.odometer).toBe("Too high.");
    expect(r.text).toBe("Not saved: Windshield Photo is needed. Odometer needs a fix.");
  });
});
