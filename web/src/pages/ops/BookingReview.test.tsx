// The Review on the booking page (owner, 2026-12-11: saved when Ops press Save): leaving the booking
// any way (Back, the search, a button) asks first, and a change never travels to another booking.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, Route, RouterProvider, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../auth";
import { ToastProvider } from "../../ui/kit";
import { BookingPage } from "./Booking";

afterEach(() => vi.restoreAllMocks());
// the data router makes a Request with the test page's AbortSignal, which Node's Request refuses (a test-only
// mismatch between jsdom and Node): the moves here need no signal
const NodeRequest = globalThis.Request;
beforeAll(() => {
  globalThis.Request = class extends NodeRequest {
    constructor(input: RequestInfo | URL, init?: RequestInit) {
      super(input, { ...init, signal: undefined });
    }
  };
});
afterAll(() => {
  globalThis.Request = NodeRequest;
});
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const PERMS = ["bookings.view", "review.fill", "submissions.view"];
const ME = { id: 1, username: "o", name: "O", role: "ops", permissions: Object.fromEntries(PERMS.map((p) => [p, "all"])) };
const TREE = {
  id: 9,
  pages: [
    {
      id: 1,
      title: "R",
      sections: [
        {
          id: 1,
          title: "Pay",
          fields: [
            {
              id: 1,
              section: 1,
              key: "conveyance",
              label: "Conveyance",
              helper_text: "",
              type: "currency",
              config: {},
              required: false,
              visible: true,
              level: "edit",
            },
          ],
        },
      ],
    },
  ],
  checks: [],
};
const REVIEW = { open: true, version: 9, answers: {}, defaults: {}, overrides: {}, row_version: 1, last: null };
const booking = (id: string) => ({ id, booking_id: id.toUpperCase(), stage: "completed", inspection_type: "pdi", answers: {}, alerts: [] });

/** Moves the page to another booking as Back or the search does (no link click to guard). */
function Go() {
  const navigate = useNavigate();
  return (
    <>
      <button onClick={() => navigate("/bookings/b2")}>to b2</button>
      <output aria-label="at">{useLocation().pathname}</output>
      <button onClick={() => navigate("/bookings/b1")}>to b1</button>
    </>
  );
}

function mount() {
  const patches: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input).split("?")[0]!;
    if (url.includes("auth/me")) return json(ME);
    if (init?.method === "PATCH") {
      patches.push(url);
      return json({ ...REVIEW, row_version: 2 });
    }
    if (url.endsWith("/review")) return json(REVIEW);
    if (url.includes("form-versions/9")) return json(TREE);
    const one = url.match(/bookings\/(b\d)$/);
    if (one) return json(booking(one[1]!));
    if (url.endsWith("/activity") || url.endsWith("inspection-types")) return json([]);
    return json({ results: [], next: null });
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider
        router={createMemoryRouter(
          [
            {
              path: "*",
              element: (
                <AuthProvider>
                  <ToastProvider>
                    <Go />
                    <Routes>
                      <Route path="/bookings/:id" element={<BookingPage />} />
                    </Routes>
                  </ToastProvider>
                </AuthProvider>
              ),
            },
          ],
          { initialEntries: ["/bookings/b1"] },
        )}
      />
    </QueryClientProvider>,
  );
  return patches;
}

describe("the Review on the booking page", () => {
  it("asks before leaving for another booking, and never carries a change there", async () => {
    const patches = mount();
    await userEvent.click(await screen.findByRole("tab", { name: "Review" }));
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "999");
    await userEvent.click(screen.getByRole("button", { name: "to b2" })); // as Back or the search would
    expect(await screen.findByText("Discard 1 change?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(999); // still on b1
    await userEvent.click(screen.getByRole("button", { name: "to b2" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Discard" }));
    await waitFor(() => expect(screen.getByLabelText("at")).toHaveTextContent("/bookings/b2")); // now on b2
    await userEvent.click(await screen.findByRole("tab", { name: "Review" }));
    expect(await screen.findByRole("spinbutton", { name: "Conveyance" })).toHaveValue(null); // b2: nothing of b1's
    expect(patches).toEqual([]);
  });
});
