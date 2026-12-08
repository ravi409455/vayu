import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../auth";
import { ToastProvider } from "../../ui/kit";
import { EntryForms, EntryList } from "./EntryForms";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
const form = (over: Record<string, unknown>) => ({
  id: 1,
  key: "service_history",
  name: "Service history",
  is_active: true,
  entry_prefix: "SH",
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

describe("Entries list filters", () => {
  it("asks the server for one person's entries", async () => {
    const urls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const u = String(url);
      urls.push(u);
      if (u.includes("auth/me")) return json({ id: 9, username: "vikrant", name: "Vikrant", role: "ops", permissions: {} });
      if (u.includes("/filters")) return json({ answers: [], people: [{ id: 5, name: "Vikrant" }] });
      if (u.includes("/entries?")) return json({ count: 0, next: null, previous: null, results: [] });
      return json([form({})]);
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={["/entry-forms/1"]}>
              <Routes>
                <Route path="/entry-forms/:formId" element={<EntryList />} />
              </Routes>
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: /Anyone/ }));
    await userEvent.click(await screen.findByLabelText("Vikrant"));
    await vi.waitFor(() => expect(urls.some((u) => u.includes("by=5"))).toBe(true));
  });
});
