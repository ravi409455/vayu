import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { StaleDialog } from "./StaleDialog";

describe("StaleDialog (web review GAP-1)", () => {
  it("Esc only closes it; the edits are kept (never thrown away)", async () => {
    const onReload = vi.fn();
    const onKeep = vi.fn();
    render(
      <StaleDialog
        info={{ by: "Priya", at: "", keys: ["door"], rowVersion: 3 }}
        mine={["bonnet"]}
        onRetry={vi.fn()}
        onReload={onReload}
        onKeep={onKeep}
      />,
    );
    expect(screen.getByText("Priya changed this")).toBeInTheDocument();
    fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));   // what Esc does to a <dialog>
    expect(onKeep).toHaveBeenCalled();
    expect(onReload).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Discard mine and reload" }));
    expect(onReload).toHaveBeenCalledTimes(1);
  });
});
