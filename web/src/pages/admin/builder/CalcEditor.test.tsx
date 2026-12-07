import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CalcEditor } from "./CalcEditor";
import { parse } from "../../../rules/formula";
import { evaluateForm } from "../../../rules/rules";
import { CalcOutcome, fmtCalc } from "../../../ui/Calc";
import type { FormField } from "../../../api/types";

const CHOICES = [
  { value: "review.conveyance", label: "review: Conveyance", type: "currency" },
  { value: "review.tshirt", label: "review: Wore the T-shirt?", type: "yes_no" },
  { value: "review.photo", label: "review: T-shirt photo", type: "photo" },
  { value: "booking.city", label: "booking: City", type: "master_list" },
  {
    value: "review.outcome",
    label: "review: What happened?",
    type: "single_choice",
    options: [
      { key: "completed", label: "Completed" },
      { key: "cancelled", label: "Cancelled on arrival" },
    ],
  },
];

function Harness({ initial, onCfg }: { initial: Record<string, unknown>; onCfg: (c: Record<string, unknown>) => void }) {
  const [cfg, set] = useState(initial);
  return (
    <CalcEditor
      cfg={cfg}
      setCfg={(p) => {
        const next = { ...cfg, ...p };
        set(next);
        onCfg(next);
      }}
      choices={CHOICES}
      own="review"
      fieldKey="fee"
    />
  );
}

describe("the Calculation editor", () => {
  it("shows question names, stores references, and suggests questions after {", async () => {
    const onCfg = vi.fn();
    render(<Harness initial={{ formula: "400 + {review.conveyance}", decimals: 0, money: true }} onCfg={onCfg} />);
    const box = screen.getByRole("textbox", { name: "Formula" });
    expect(box).toHaveValue("400 + {Conveyance}");
    await userEvent.type(box, " + IF({{wore");
    expect(screen.getByRole("listbox", { name: "Questions" })).toHaveTextContent("Wore the T-shirt?");
    expect(screen.queryByText("T-shirt photo")).toBeNull(); // a photo is no number or yes/no
    await userEvent.keyboard("{Enter}");
    expect(box).toHaveValue("400 + {Conveyance} + IF({Wore the T-shirt?}");
    await userEvent.type(box, ", 50, 0)");
    expect(onCfg).toHaveBeenLastCalledWith(expect.objectContaining({ formula: "400 + {review.conveyance} + IF({review.tshirt}, 50, 0)" }));
    // try it: conveyance 100 (the example) and T-shirt Yes -> 550
    expect(screen.getByText("₹550")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Example: Wore the T-shirt?" }), "No");
    expect(screen.getByText("₹500")).toBeInTheDocument();
  });

  it("tries a choose-one question by picking one of its answers", async () => {
    render(<Harness initial={{ formula: 'IF({review.outcome} = "cancelled", 200, 400)', decimals: 0, money: true }} onCfg={() => {}} />);
    const pick = screen.getByRole("combobox", { name: "Example: What happened?" });
    expect(screen.getByText("— waiting for an empty answer")).toBeInTheDocument(); // nothing picked yet
    await userEvent.selectOptions(pick, "Cancelled on arrival");
    expect(screen.getByText("₹200")).toBeInTheDocument();
    await userEvent.selectOptions(pick, "Completed");
    expect(screen.getByText("₹400")).toBeInTheDocument();
  });

  it("says when a name or the formula is wrong", async () => {
    render(<Harness initial={{ formula: "1" }} onCfg={() => {}} />);
    const box = screen.getByRole("textbox", { name: "Formula" });
    await userEvent.clear(box);
    await userEvent.type(box, "{{Conveyence} + 1");
    expect(screen.getByText(/No question is called “Conveyence”/)).toBeInTheDocument();
    await userEvent.clear(box);
    await userEvent.type(box, "1 +");
    expect(screen.getByText("The formula ends too early.")).toBeInTheDocument();
  });

  it("shows other forms' names once they load, and keeps a bad name to be refused on save", async () => {
    const setCfg = vi.fn();
    const cfg = { formula: "{booking.city} + 1" };
    const { rerender } = render(<CalcEditor cfg={cfg} setCfg={setCfg} choices={[]} own="review" fieldKey="fee" />);
    expect(screen.getByRole("textbox", { name: "Formula" })).toHaveValue("{booking.city} + 1");
    rerender(<CalcEditor cfg={cfg} setCfg={setCfg} choices={CHOICES} own="review" fieldKey="fee" />);
    const box = screen.getByRole("textbox", { name: "Formula" });
    expect(box).toHaveValue("{Booking · City} + 1");
    await userEvent.clear(box);
    await userEvent.type(box, "{{Nope}");
    expect(setCfg).toHaveBeenLastCalledWith({ formula: "{Nope}" });
  });

  it("offers no overwrite on the booking form", () => {
    render(<CalcEditor cfg={{ formula: "1" }} setCfg={() => {}} choices={[]} own="booking" fieldKey="fee" />);
    expect(screen.queryByRole("switch", { name: "Overwrite allowed" })).toBeNull();
    expect(screen.getByRole("switch", { name: "Money" })).toBeInTheDocument();
  });
});

describe("a Calculation while filling and reading", () => {
  const spec = (formula: string, extra = {}) => ({
    form: "inspection",
    containers: [{ id: "p", kind: "page" as const }],
    fields: [
      { key: "km", type: "number", section: "p" },
      { key: "grade", type: "single_choice", section: "p", options: [{ key: "not_ok", label: "Not OK" }] },
      { key: "fee", type: "calc", section: "p", tree: parse(formula), ...extra },
      { key: "twice", type: "calc", section: "p", tree: parse("{inspection.fee} * 2") },
    ],
  });
  it("is worked out as the server does, live", () => {
    const r = evaluateForm(
      spec('{inspection.km} * 2 + IF({inspection.grade} = "not ok", 1, 0)'),
      { inspection: { km: 3, grade: "not_ok" } },
      "2026-12-02",
    );
    expect(r.calc).toEqual({ fee: { value: 7 }, twice: { value: 14 } });
    const waiting = evaluateForm(spec("{inspection.km} + {start.x}"), { inspection: {} }, "2026-12-02");
    expect(waiting.calc.fee).toEqual({ waiting: ["inspection.km", "start.x"] });
    const hidden = evaluateForm(spec("1", { visible: false }), {}, "2026-12-02");
    expect(hidden.calc).toEqual({ fee: null, twice: { waiting: ["inspection.fee"] } });
  });
  it("reads as a number, a wait or why not", () => {
    const f = { key: "fee", label: "Fee", config: { money: true } } as unknown as FormField;
    expect(fmtCalc(f, 1500)).toBe("₹1,500");
    expect(fmtCalc({ config: {} }, 2.5)).toBe("2.5");
    const { rerender } = render(<CalcOutcome f={f} outcome={{ value: 670 }} names={{}} />);
    expect(screen.getByText("₹670")).toBeInTheDocument();
    rerender(<CalcOutcome f={f} outcome={{ waiting: ["review.km", "booking.city"] }} names={{ "review.km": "Km" }} />);
    expect(screen.getByText("Waiting for Km, Booking: city")).toBeInTheDocument();
    rerender(<CalcOutcome f={f} outcome={{ error: "DIVIDE_BY_ZERO" }} names={{}} />);
    expect(screen.getByText("Can't work this out: it would divide by zero.")).toBeInTheDocument();
    rerender(<CalcOutcome f={f} outcome={null} names={{}} />);
    expect(screen.getByText("Not worked out yet.")).toBeInTheDocument();
  });
});
