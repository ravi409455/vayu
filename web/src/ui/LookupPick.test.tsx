import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FormField } from "../api/types";
import type { RenderProps } from "./FormRenderer";
import { LookupPick } from "./LookupPick";

afterEach(() => vi.restoreAllMocks());
const f = { key: "previous_booking", label: "Previous booking", type: "lookup", config: {} } as unknown as FormField;
const SELFIE = "0b6f2c1e-9a52-4a51-8d8e-2f7a1c3d4e5f";
const PICKED = {
  id: "i1",
  label: "AA30041 · Rohit Sharma",
  copied: { booking: { customer_name: "Rohit Sharma" }, start: { selfie: [SELFIE] } },
};
const LIST = [
  { ...PICKED, at: null },
  { id: "i2", label: "AA30044 · Priya Mehta", copied: { booking: { customer_name: "Priya Mehta" } }, at: null },
];

function mount(p: Partial<RenderProps>, readOnly = false) {
  const onChange = vi.fn();
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async () => new Response(JSON.stringify(LIST), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <LookupPick f={f} value={PICKED} readOnly={readOnly} onChange={onChange} p={p as RenderProps} />
    </QueryClientProvider>,
  );
  return onChange;
}

describe("a Lookup question", () => {
  it("lets Ops pick again from the expert's list, with what it copies", async () => {
    const onChange = mount({ lookupFor: "insp1", bookingId: "b1", kind: "start" });
    const box = await screen.findByRole("combobox", { name: "Previous booking" });
    await waitFor(() => expect(box).toBeEnabled());
    expect(globalThis.fetch).toHaveBeenCalledWith(
      expect.stringContaining("inspections/insp1/lookup/start/previous_booking"),
      expect.anything(),
    );
    await userEvent.selectOptions(box, "i2");
    expect(onChange).toHaveBeenCalledWith({
      id: "i2",
      label: "AA30044 · Priya Mehta",
      copied: { booking: { customer_name: "Priya Mehta" } },
    });
    expect(screen.getByText("Customer name")).toBeInTheDocument();
  });

  it("only shows the answer where the list is the phone's", () => {
    mount({}, true);
    expect(screen.getByText("AA30041 · Rohit Sharma")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Selfie 1 of 1" })).toBeInTheDocument(); // a copied photo
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(globalThis.fetch).not.toHaveBeenCalledWith(expect.stringContaining("/lookup/"), expect.anything()); // no list here
  });
});
