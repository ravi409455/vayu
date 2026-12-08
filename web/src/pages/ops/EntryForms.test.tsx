import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../../ui/kit";
import { EntryForms } from "./EntryForms";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
const form = (over: Record<string, unknown>) => ({
  id: 1,
  key: "service_history",
  name: "Service history",
  is_active: true,
  entry_prefix: "SH",
  entry_columns: [],
  can: { fill: true, see: true, edit: true, archive: true, delete: false },
  entries: 42,
  my_drafts: 1,
  last_at: null,
  version: 3,
  ...over,
});

function show(forms: unknown[]) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => json(forms));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter>
          <EntryForms />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("Work → Forms", () => {
  it("shows each form with its counts and New entry only where the person may fill it", async () => {
    show([form({}), form({ id: 2, name: "Vendor payments", can: { fill: false, see: true }, my_drafts: 0 })]);
    expect(await screen.findByText("Service history")).toBeInTheDocument();
    expect(screen.getByText(/42 entries · 1 draft of yours/)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "New entry" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "See entries" })).toHaveLength(2);
  });

  it("offers no New entry on a switched-off form", async () => {
    show([form({ is_active: false })]);
    expect(await screen.findByText("Switched off")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New entry" })).not.toBeInTheDocument();
  });
});
