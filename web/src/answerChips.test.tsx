// Multi-choice answers on the web look as on the expert's phone (owner, 2026-12-09): up to 8 answers
// are coloured chips; past 8, one box with the chosen answers that opens a list with ticks.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import type { FormField, Option } from "./api/types";
import { FieldInput } from "./ui/FieldInputs";
import type { RenderProps } from "./ui/FormRenderer";

const field = (options: Option[]): FormField =>
  ({
    id: 1,
    section: 1,
    key: "door",
    label: "Front Door",
    helper_text: "",
    type: "multi_choice",
    required: false,
    required_if: null,
    show_if: null,
    visible: true,
    order: 0,
    is_system: false,
    access: {},
    locked: false,
    library: null,
    config: { options },
  }) as FormField;
const opt = (label: string, extra: Partial<Option> = {}): Option => ({ key: label.toLowerCase().replace(/ /g, "_"), label, ...extra });
const SHORT = [opt("Ok", { alone: true, tone: "ok" }), opt("Damaged", { is_defect: true, severity: "major" })];
const LONG = [
  opt("Ok", { alone: true }),
  ...["Repainted", "Minor Scratches", "Minor Dents", "Panel Gaps", "Major Scratches", "Major Dents", "Rusted", "Replaced"].map((l) =>
    opt(l, { is_defect: true, severity: "minor" }),
  ),
];

function Q({ options }: { options: Option[] }) {
  const [v, setV] = useState<unknown>([]);
  return (
    <QueryClientProvider client={new QueryClient()}>
      <FieldInput f={field(options)} value={v} derived={null} required={false} readOnly={false} onChange={setV} p={{} as RenderProps} />
    </QueryClientProvider>
  );
}

describe("multi-choice answers on the web", () => {
  it("up to 8 answers are chips that take the answer's colour", async () => {
    render(<Q options={SHORT} />);
    const ok = screen.getByRole("checkbox", { name: "Ok" });
    expect(ok).toHaveClass("choice", "ok");
    await userEvent.click(screen.getByRole("checkbox", { name: "Damaged" }));
    expect(screen.getByRole("checkbox", { name: "Damaged" })).toHaveAttribute("aria-checked", "true");
  });

  it("past 8 answers: one box with the chosen answers, a list with ticks behind it", async () => {
    render(<Q options={LONG} />);
    expect(screen.queryByRole("checkbox", { name: "Ok" })).toBeNull();
    const box = screen.getByRole("button", { name: /Front Door: nothing chosen/ });
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("checkbox", { name: "Rusted" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Repainted" }));
    expect(screen.getByRole("button", { name: "Front Door: Rusted, Repainted" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Ok" })); // "Only this"
    expect(screen.getByRole("button", { name: "Front Door: Ok" })).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Find in Front Door" }), "dent");
    expect(screen.getAllByRole("checkbox").map((c) => c.closest("label")!.textContent)).toEqual(["Minor Dents", "Major Dents"]);
  });
});
