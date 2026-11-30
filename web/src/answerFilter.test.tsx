import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "./auth";
import { Bookings } from "./pages/ops/Bookings";
import { ToastProvider } from "./ui/kit";

afterEach(() => vi.restoreAllMocks());

function serve(perms: Record<string, string>) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
    const u = String(url);
    calls.push(u);
    const body = u.includes("auth/me")
      ? { id: 1, username: "ops", name: "Priya", role: "ops", permissions: perms }
      : u.includes("answer-fields")
        ? [
            {
              field: "end.payment_verified",
              label: "Payment verified?",
              type: "single_choice",
              form: "Wrap-up",
              options: [
                { value: "verified", label: "Verified" },
                { value: "mismatch", label: "Mismatch" },
              ],
            },
          ]
        : u.includes("inspection-types")
          ? [{ key: "pdi", label: "PDI", available: true }]
          : u.includes("/bookings?") || u.endsWith("/bookings")
            ? { count: 0, next: null, previous: null, results: [] }
            : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  return calls;
}

/** Tick values in a several-values filter: open its box, tick each, close it. */
async function tick(u: ReturnType<typeof userEvent.setup>, box: RegExp, ...names: string[]) {
  await u.click(await screen.findByRole("button", { name: box }));
  for (const n of names) await u.click(screen.getByRole("checkbox", { name: n }));
  await u.keyboard("{Escape}");
}

function show(at = "/bookings?view=all") {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[at]}>
        <AuthProvider>
          <ToastProvider>
            <Bookings />
          </ToastProvider>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("filter bookings by an answer (generic: payments are ordinary fields)", () => {
  it("picks a field, then a value or 'Not filled', and asks the server for exactly that", async () => {
    const calls = serve({ "bookings.view": "all", "submissions.view": "all" });
    const u = userEvent.setup();
    show();
    // "+ Answer" is always there; until a type is picked its pop-over only says to pick one
    await u.click(await screen.findByRole("button", { name: "Answer" }));
    expect(screen.getByRole("dialog", { name: /answer/ })).toHaveTextContent(/Pick a Type first/);
    await tick(u, /^Type:/, "PDI");
    await u.click(screen.getByRole("button", { name: "Answer" }));
    await u.selectOptions(await screen.findByLabelText("Answer"), "end.payment_verified");
    expect(calls.some((c) => c.includes("answer-fields?type=pdi"))).toBe(true);
    expect(screen.getByRole("group", { name: "Answer value" })).toHaveTextContent("Not filled");
    expect(calls.some((c) => c.includes("answer="))).toBe(false); // waits for a value
    await u.click(screen.getByRole("checkbox", { name: "Mismatch" })); // several answers: any of them
    await u.click(screen.getByRole("checkbox", { name: "Not filled" }));
    await waitFor(() =>
      expect(calls.some((c) => c.includes("answer=end.payment_verified") && c.includes("value=mismatch%2C__none__"))).toBe(true),
    );
    await u.keyboard("{Escape}");
    // the pick shows as a chip; its × removes it
    expect(screen.getByRole("button", { name: "Payment verified? is Mismatch or Not filled" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Remove the answer filter" }));
    expect(screen.getByRole("button", { name: "Answer" })).toBeInTheDocument();
  });
  it("is not offered to someone who may not see inspection answers", async () => {
    const calls = serve({ "bookings.view": "all" });
    show();
    await screen.findByLabelText("Filter bookings");
    expect(screen.queryByRole("button", { name: "Answer" })).toBeNull();
    expect(calls.some((c) => c.includes("answer-fields"))).toBe(false);
  });
});

describe("typing in the Bookings filter (F-085)", () => {
  it("asks the server once typing pauses, not once per letter", async () => {
    const calls = serve({ "bookings.view": "all" });
    const u = userEvent.setup();
    show();
    const box = await screen.findByLabelText("Filter bookings");
    await waitFor(() => expect(calls.some((c) => c.includes("/bookings?"))).toBe(true));
    await u.type(box, "Sharma");
    await waitFor(() => expect(calls.some((c) => c.includes("search=Sharma"))).toBe(true));
    const partial = calls.filter((c) => /search=S(h|ha|har|harm)?(&|$)/.test(c));
    expect(partial).toEqual([]); // no request for "S", "Sh", … "Sharm"
  });
  it("shows every filter on every tab; changing the tab's own stage moves to All", async () => {
    const calls = serve({ "bookings.view": "all", "submissions.view": "all" });
    const u = userEvent.setup();
    show("/bookings?view=unassigned");
    expect(await screen.findByRole("button", { name: "Stage: Unassigned" })).toBeInTheDocument(); // the tab's own stage
    await tick(u, /^Stage:/, "Completed"); // ticking more moves to All with both
    await waitFor(() => expect(calls.some((c) => c.includes("stage=draft%2Ccompleted"))).toBe(true));
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  });
  it("the Date filter starts at Today and applies to every tab; tabs are status only", async () => {
    const calls = serve({ "bookings.view": "all" });
    const u = userEvent.setup();
    show("/bookings");
    const date = await screen.findByLabelText("Date");
    expect(date).toHaveValue("today");
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("tab", { name: /^Today/ })).toBeNull();
    const t = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
    await waitFor(() => expect(calls.some((c) => c.includes(`date_from=${t}`) && c.includes("upcoming=1"))).toBe(true)); // a tab's count
    await u.selectOptions(date, "custom");
    expect(screen.getByLabelText("From")).toBeInTheDocument();
    await u.selectOptions(date, "any");
    await u.click(screen.getByRole("tab", { name: /^Upcoming/ }));
    await waitFor(() => expect(calls.at(-1)).toMatch(/upcoming=1/));
    expect(calls.filter((c) => c.includes("upcoming=1")).at(-1)).not.toMatch(/date_from/);
  });
  it("says what is filtered, with a × on each filter and Clear all", async () => {
    const calls = serve({ "bookings.view": "all" });
    const u = userEvent.setup();
    show("/bookings");
    const line = await screen.findByRole("status", { name: "Filters on" });
    expect(line).toHaveTextContent(/Showing .* bookings:/);
    expect(screen.getByRole("button", { name: "Remove Today" })).toBeInTheDocument();
    await tick(u, /^Type:/, "PDI");
    expect(screen.getByRole("button", { name: "Remove PDI" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Remove Today" }));
    expect(screen.getByLabelText("Date")).toHaveValue("any");
    await u.click(screen.getByRole("button", { name: "Clear all" }));
    expect(screen.queryByRole("status", { name: "Filters on" })).toBeNull();
    await waitFor(() => expect(calls.at(-1)).not.toMatch(/type=|date_from/));
  });
  it("an old Today link opens All with the Date on Today", async () => {
    serve({ "bookings.view": "all" });
    show("/bookings?view=today");
    expect(await screen.findByLabelText("Date")).toHaveValue("today");
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  });
});
