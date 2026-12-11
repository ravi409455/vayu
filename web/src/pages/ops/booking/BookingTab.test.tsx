import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../../auth";
import { ToastProvider } from "../../../ui/kit";
import { BookingTab } from "./BookingTab";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
const text = (key: string, label: string) => ({
  key,
  label,
  type: "short_text",
  visible: true,
  required: false,
  config: {},
  helper_text: "",
});

describe("booking section edits (web review UI-AB-3)", () => {
  it("are not dropped without asking: the page hears of them and another section's Edit asks first", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
      String(url).includes("auth/me")
        ? json({ id: 1, username: "o", role: "ops", permissions: { "bookings.view": "all", "bookings.edit": "all" } })
        : json([]),
    );
    const tree = {
      pages: [
        {
          id: 1,
          title: "Booking",
          sections: [
            { id: 10, title: "Customer", fields: [text("customer_name", "Customer name")] },
            { id: 11, title: "Place", fields: [text("address", "Address")] },
          ],
        },
      ],
    };
    const unsaved = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <AuthProvider>
            <ToastProvider>
              <BookingTab
                booking={{ id: "b1", stage: "assigned", row_version: 1, answers: { customer_name: "Asha", address: "MG Road" } } as never}
                tree={tree as never}
                onSaved={() => {}}
                onUnsaved={unsaved}
              />
            </ToastProvider>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const u = userEvent.setup();
    const edits = await screen.findAllByRole("button", { name: "Edit" });
    await u.click(edits[0]!);
    const name = screen.getByDisplayValue("Asha");
    await u.clear(name);
    await u.type(name, "Asha Rao");
    expect(unsaved).toHaveBeenLastCalledWith(1);
    await u.click(screen.getByRole("button", { name: "Edit" })); // the Place section
    expect(screen.getByText("Discard 1 change?")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(screen.getByDisplayValue("Asha Rao")).toBeInTheDocument();
    const closing = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(closing);
    expect(closing.defaultPrevented).toBe(true);
  });
});
