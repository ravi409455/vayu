import { describe, expect, it } from "vitest";
import { evaluateForm, type FormSpec } from "../rules/rules";
import { parse } from "../rules/formula";
import { copiedPairs, copiedText, photoIds, words } from "./lookup";
import { insertValue, removeValue } from "./integrationDef";

describe("Lookup answers", () => {
  it("reads copied answers by part, photos as ids, and as plain words", () => {
    const v = {
      id: "b1",
      label: "AA1",
      copied: { booking: { customer_name: "Asha", paid: true }, start: { selfie: ["0b6f2c1e-9a52-4a51-8d8e-2f7a1c3d4e5f"] } },
    };
    expect(copiedPairs(v).map(([r]) => r)).toEqual(["booking.customer_name", "booking.paid", "start.selfie"]);
    expect(photoIds(copiedPairs(v)[2]![1])).toHaveLength(1);
    expect(copiedText(true, String)).toBe("Yes");
    expect(copiedText("2026-12-09T10:30:00+05:30", () => "9 Dec, 10:30 am")).toBe("9 Dec, 10:30 am");
    expect(copiedText({ lat: 1 }, String)).toBe("");
    expect(words("booking.customer_name")).toBe("Customer name");
  });

  it("a Calculation reads a copied answer as the server does", () => {
    const formula = "{start.previous_booking.copied.booking.km} * 2";
    const spec: FormSpec = {
      form: "start",
      containers: [],
      fields: [
        { key: "previous_booking", type: "lookup", section: null, visible: true, show_if: null, required: false, required_if: null },
        {
          key: "twice",
          type: "calc",
          section: null,
          visible: true,
          show_if: null,
          required: false,
          required_if: null,
          tree: parse(formula),
        },
      ],
    } as unknown as FormSpec;
    const r = evaluateForm(spec, { start: { previous_booking: { id: "b1", copied: { booking: { km: 7 } } } } }, "2026-12-09");
    expect(r.calc.twice).toEqual({ value: 14 });
  });
});

describe("the integration value editor", () => {
  it("keeps | label and | text when a value is added or taken out", () => {
    const body = "Hi {{booking.city | label}} and {{start.x | text}}";
    expect(insertValue(body, 0, 2, "booking.y").value).toBe("Hi{{booking.y}} {{booking.city | label}} and {{start.x | text}}");
    expect(removeValue(body, 3)).toBe("Hi {{booking.city | label}} and ");
  });
});
