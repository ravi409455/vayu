import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../../../ui/kit";
import type { FormField, Inspection } from "../../../api/types";
import { CalcOverwrite } from "./CalcOverwrite";

afterEach(() => vi.restoreAllMocks());

const FEE = { key: "fee", label: "Total fee", type: "calc", config: { money: true, overwrite: true } } as unknown as FormField;
const insp = (overrides: Record<string, unknown> = {}) => ({ id: "i1", row_version: 4, overrides }) as unknown as Inspection;

function mount(i: Inspection) {
  const bodies: unknown[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
    bodies.push(JSON.parse(String(init?.body)));
    return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
  });
  const onSaved = vi.fn();
  render(
    <ToastProvider>
      <CalcOverwrite f={FEE} part="inspection" insp={i} onSaved={onSaved} />
    </ToastProvider>,
  );
  return { bodies, onSaved };
}

describe("Ops type over a Calculation", () => {
  it("sends the typed number for this question and part", async () => {
    const { bodies, onSaved } = mount(insp());
    expect(screen.queryByText("Back to calculated")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Type over" }));
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: "New value for Total fee" }), "999");
    await userEvent.click(save);
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(bodies).toEqual([{ calc: { inspection: { fee: 999 } }, row_version: 4 }]);
  });

  it("goes back to the calculated value", async () => {
    const { bodies } = mount(insp({ calc: { inspection: { fee: 999 } } }));
    expect(screen.getByText("Typed over by Ops")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back to calculated" }));
    await waitFor(() => expect(bodies).toEqual([{ calc: { inspection: { fee: null } }, row_version: 4 }]));
  });

  it("can be cancelled", async () => {
    mount(insp());
    await userEvent.click(screen.getByRole("button", { name: "Type over" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Type over" })).toBeInTheDocument();
  });
});
