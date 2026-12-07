import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../../auth";
import { ToastProvider } from "../../../ui/kit";
import { InspectionTab } from "./InspectionTab";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });

function mount(over: { insp?: object; stage?: string } = {}) {
  const fetched = vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async (url) =>
      String(url).includes("auth/me")
        ? json({ id: 1, username: "o", role: "ops", permissions: { "submissions.view": "all", "submissions.edit": "all" } })
        : json([]),
    );
  const page = { id: "p1", title: "Body", sections: [{ id: "s1", title: "Body", fields: [] }] };
  const trees = {
    inspection: {
      pages: [page],
      key_checks: [
        { key: "engine", label: "Engine work done" },
        { key: "price", label: "Price estimate" },
        { key: "rust", label: "Rusting in body" },
      ],
    },
    start: null,
    end: null,
  };
  const insp = {
    id: "i1",
    row_version: 1,
    status: "submitted",
    answers: { inspection: {}, start: {}, end: {} },
    scores: { key_checks: { engine: { value: "No" }, rust: { value: "Not Found" }, price: { value: "" } } },
    ...over.insp,
  };
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AuthProvider>
          <ToastProvider>
            <InspectionTab
              booking={{ id: "b1", stage: over.stage ?? "completed" } as never}
              insp={insp as never}
              trees={trees as never}
              activity={[]}
              onSaved={() => {}}
            />
          </ToastProvider>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return fetched;
}

describe("A half-done inspection (beta #19)", () => {
  it("shows the expert's progress copy read-only until Ops take it over after a confirmation", async () => {
    const fetched = mount({ insp: { status: "draft", progress_at: "2026-12-07T12:04:00+05:30" }, stage: "in_progress" });
    expect(screen.getByRole("heading", { name: /Progress copy from the expert's phone/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Complete inspection" })).toBeNull();
    await userEvent.click(await screen.findByRole("button", { name: "Take over" }));
    const dialog = await screen.findByRole("dialog", { name: "Take over from the expert?" });
    expect(within(dialog).getByText(/Call the expert first/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Take over" }));
    expect(fetched.mock.calls.some(([u, init]) => String(u).includes("bookings/b1/take-over") && init?.method === "POST")).toBe(true);
  });

  it("once taken over, Ops complete it after a confirmation", async () => {
    const fetched = mount({
      insp: { status: "draft", progress_at: "2026-12-07T12:04:00+05:30", taken_over_at: "2026-12-07T12:30:00+05:30" },
      stage: "in_progress",
    });
    expect(screen.getByRole("heading", { name: "Taken over from the expert" })).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Give back" }));
    await userEvent.click(
      within(await screen.findByRole("dialog", { name: "Give back to the expert?" })).getByRole("button", { name: "Give back" }),
    );
    expect(fetched.mock.calls.some(([u, init]) => String(u).includes("bookings/b1/give-back") && init?.method === "POST")).toBe(true);
    await userEvent.click(await screen.findByRole("button", { name: "Complete inspection" }));
    const dialog = await screen.findByRole("dialog", { name: "Complete this inspection?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Complete" }));
    expect(fetched.mock.calls.some(([u, init]) => String(u).includes("bookings/b1/complete") && init?.method === "POST")).toBe(true);
  });

  it("an inspection in progress with no copy yet can still be taken over (a lost phone)", async () => {
    mount({ insp: { status: "draft", progress_at: null }, stage: "in_progress" });
    expect(screen.getByText(/Nothing sent yet/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Take over" })).toBeInTheDocument();
  });

  it("a submitted inspection has no progress card", () => {
    mount({ insp: { progress_at: null } });
    expect(screen.queryByRole("region", { name: "Progress copy" })).toBeNull();
  });
});

describe("Key Checks on the Inspection tab", () => {
  it("the summary shows only a count; the full list opens in a pop-up that closes", async () => {
    mount();
    const summary = screen.getByRole("region", { name: "Inspection summary" });
    expect(within(summary).getByText(/of 3 filled/)).toBeInTheDocument();
    expect(within(summary).queryByText(/Engine work done/)).toBeNull();

    await userEvent.click(within(summary).getByRole("button", { name: "See all 3" }));
    const dialog = await screen.findByRole("dialog", { name: "Key Checks" });
    const filled = within(dialog).getByRole("region", { name: "Filled" });
    expect(within(filled).getByText("Engine work done")).toBeInTheDocument();
    expect(within(filled).getByText("Not Found")).toBeInTheDocument();
    const empty = within(dialog).getByRole("region", { name: "Not filled" });
    expect(within(empty).getByText("Price estimate")).toBeInTheDocument();
    expect(within(empty).getByText("—")).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "Key Checks" })).toBeNull();
  });
});
