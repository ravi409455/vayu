import { cleanup, render, screen, waitFor } from "@testing-library/react";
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
            {
              field: "inspection.tyres",
              label: "Tyres",
              type: "single_choice",
              form: "PDI",
              options: [
                { value: "critical", label: "Critical" },
                { value: "ok", label: "OK" },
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
  it("several questions, each with several answers, matching all or any of them", async () => {
    const calls = serve({ "bookings.view": "all", "submissions.view": "all" });
    const u = userEvent.setup();
    show();
    // "+ Answer" is always there; until one type is picked its pop-over only says to pick one
    await u.click(await screen.findByRole("button", { name: "Answer" }));
    expect(screen.getByRole("dialog", { name: /answer/ })).toHaveTextContent(/Pick a Type first/);
    await tick(u, /^Type:/, "PDI");
    await u.click(screen.getByRole("button", { name: "Answer" }));
    await u.selectOptions(await screen.findByLabelText("Question"), "end.payment_verified");
    expect(calls.some((c) => c.includes("answer-fields?type=pdi"))).toBe(true);
    expect(screen.getByRole("group", { name: "Answers to match" })).toHaveTextContent("Not filled");
    await u.click(screen.getByRole("checkbox", { name: "Mismatch" }));
    await u.click(screen.getByRole("checkbox", { name: "Not filled" }));
    await u.keyboard("{Escape}");
    const sent = (a: unknown) => encodeURIComponent(JSON.stringify(a));
    await waitFor(() =>
      expect(calls.some((c) => c.includes(`answers=${sent([["end.payment_verified", "mismatch,__none__"]])}`))).toBe(true),
    );
    // a second question: the first is no longer offered
    await u.click(screen.getByRole("button", { name: "Answer" }));
    expect(screen.queryByRole("option", { name: "Payment verified?" })).toBeNull();
    await u.selectOptions(screen.getByLabelText("Question"), "inspection.tyres");
    await u.click(screen.getByRole("checkbox", { name: "Critical" }));
    await u.keyboard("{Escape}");
    const both = sent([
      ["end.payment_verified", "mismatch,__none__"],
      ["inspection.tyres", "critical"],
    ]);
    await waitFor(() => expect(calls.some((c) => c.includes(`answers=${both}`) && c.includes("match=all"))).toBe(true));
    expect(screen.getByRole("button", { name: "Payment verified? is Mismatch or Not filled" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Match any" }));
    await waitFor(() => expect(calls.some((c) => c.includes(`answers=${both}`) && c.includes("match=any"))).toBe(true));
    // a chip changes its answers in place; its × removes it
    await u.click(screen.getByRole("button", { name: "Tyres is Critical" }));
    await u.click(screen.getByRole("checkbox", { name: "OK" }));
    expect(await screen.findByRole("button", { name: "Tyres is Critical or OK" })).toBeInTheDocument();
    await u.keyboard("{Escape}");
    await u.click(screen.getByRole("button", { name: "Remove Tyres is Critical or OK" }));
    expect(screen.queryByRole("button", { name: /^Tyres is/ })).toBeNull();
    expect(screen.queryByRole("group", { name: "Match" })).toBeNull(); // one question: nothing to match
  });
  it("a saved answer filter whose question or answer is gone, or that the person may no longer see, is left out", async () => {
    const savedF = {
      type: "pdi",
      answers: [
        ["inspection.gone", "x"],
        ["inspection.tyres", "critical,old"],
      ],
      match: "all",
    };
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      // the page may read its key before sign-in answers (vayu:bookings:undefined): serve both
      getItem: (k: string) => (k.startsWith("vayu:bookings:") && !k.endsWith(":layout") ? JSON.stringify(savedF) : (store.get(k) ?? null)),
      setItem: (k: string, v: string) => store.set(k, v),
      removeItem: (k: string) => store.delete(k),
    });
    localStorage.setItem("vayu:bookings:1", JSON.stringify(savedF));
    let calls = serve({ "bookings.view": "all", "submissions.view": "all" });
    show("/bookings");
    const kept = encodeURIComponent(JSON.stringify([["inspection.tyres", "critical"]]));
    await waitFor(() => expect(calls.some((c) => c.includes(`answers=${kept}`))).toBe(true));
    expect(calls.some((c) => c.includes("inspection.gone") || c.includes("old"))).toBe(false);
    cleanup();
    vi.restoreAllMocks();
    localStorage.setItem("vayu:bookings:1", JSON.stringify(savedF));
    calls = serve({ "bookings.view": "all" }); // no longer sees answers: the list still loads
    show("/bookings");
    await waitFor(() => expect(calls.some((c) => c.includes("/bookings?"))).toBe(true));
    expect(calls.some((c) => c.includes("answers="))).toBe(false);
    vi.unstubAllGlobals();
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
  it("a tab shows in the filters line as a chip; its × goes back to All", async () => {
    serve({ "bookings.view": "all" });
    const u = userEvent.setup();
    show("/bookings?view=unassigned&all=1");
    const line = await screen.findByRole("status", { name: "Filters on" });
    expect(line).toHaveTextContent(/Unassigned/);
    await u.click(screen.getByRole("button", { name: "Remove Unassigned" }));
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("button", { name: "Remove Unassigned" })).toBeNull();
    // Clear all clears the tab too
    await u.click(screen.getByRole("tab", { name: /^Uploading/ }));
    await u.click(screen.getByRole("button", { name: "Clear all" }));
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  });
  it("an old Today link opens All with the Date on Today", async () => {
    serve({ "bookings.view": "all" });
    show("/bookings?view=today");
    expect(await screen.findByLabelText("Date")).toHaveValue("today");
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  });
});
