import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../../../ui/kit";
import type { FormField } from "../../../api/types";
import { CalcOverwrite } from "./CalcOverwrite";
import { ApiError } from "../../../api/client";

afterEach(() => vi.restoreAllMocks());

const FEE = { key: "fee", label: "Total fee", type: "calc", config: { money: true, overwrite: true } } as unknown as FormField;
function mount(overwritten: boolean, fails = false) {
  const bodies: unknown[] = [];
  const send = async (value: number | null) => {
    bodies.push(value);
    if (fails) throw new ApiError(409, { code: "STALE_INSPECTION", detail: "Someone changed this inspection since you opened it." });
  };
  const onSaved = vi.fn();
  render(
    <ToastProvider>
      <CalcOverwrite f={FEE} overwritten={overwritten} send={send} onSaved={onSaved} />
    </ToastProvider>,
  );
  return { bodies, onSaved };
}

describe("Ops type over a Calculation", () => {
  it("sends the typed number for this question and part", async () => {
    const { bodies, onSaved } = mount(false);
    expect(screen.queryByText("Back to calculated")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Type over" }));
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: "New value for Total fee" }), "999");
    await userEvent.click(save);
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(bodies).toEqual([999]);
  });

  it("goes back to the calculated value", async () => {
    const { bodies } = mount(true);
    expect(screen.getByText("Typed over by Ops")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back to calculated" }));
    await waitFor(() => expect(bodies).toEqual([null]));
  });

  it("says when it could not be kept, and stays open", async () => {
    const { onSaved } = mount(false, true);
    await userEvent.click(screen.getByRole("button", { name: "Type over" }));
    await userEvent.type(screen.getByRole("textbox", { name: "New value for Total fee" }), "5");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/Someone changed this inspection/)).toBeInTheDocument();
    expect(onSaved).not.toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "New value for Total fee" })).toBeInTheDocument();
  });

  it("can be cancelled", async () => {
    mount(false);
    await userEvent.click(screen.getByRole("button", { name: "Type over" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Type over" })).toBeInTheDocument();
  });
});
