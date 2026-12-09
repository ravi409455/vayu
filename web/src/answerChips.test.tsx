// Multi-choice answers on the web look as on the expert's phone (owner, 2026-12-09): coloured chips,
// whatever the number of answers (the owner wants no dropdown for them).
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
    config: { options, display: "dropdown" },
  }) as FormField;
const opt = (label: string, extra: Partial<Option> = {}): Option => ({ key: label.toLowerCase().replace(/ /g, "_"), label, ...extra });
const LONG = [
  opt("Ok", { alone: true, tone: "ok" }),
  ...["Repainted", "Minor Scratches", "Minor Dents", "Panel Gaps", "Major Scratches", "Major Dents", "Rusted", "Replaced"].map((l) =>
    opt(l, { is_defect: true, severity: "major" }),
  ),
];

function Q() {
  const [v, setV] = useState<unknown>([]);
  return (
    <QueryClientProvider client={new QueryClient()}>
      <FieldInput f={field(LONG)} value={v} derived={null} required={false} readOnly={false} onChange={setV} p={{} as RenderProps} />
    </QueryClientProvider>
  );
}

describe("multi-choice answers on the web", () => {
  it("are chips that take the answer's colour, even past 8 answers and when set to dropdown", async () => {
    render(<Q />);
    expect(screen.getAllByRole("checkbox")).toHaveLength(9);
    expect(screen.getByRole("checkbox", { name: "Ok" })).toHaveClass("choice", "ok");
    await userEvent.click(screen.getByRole("checkbox", { name: "Rusted" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Repainted" }));
    expect(screen.getByRole("checkbox", { name: "Rusted" })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("checkbox", { name: "Ok" })); // "Only this"
    expect(
      screen
        .getAllByRole("checkbox")
        .filter((c) => c.getAttribute("aria-checked") === "true")
        .map((c) => c.textContent),
    ).toEqual(["Ok"]);
  });
});
