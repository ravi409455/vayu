import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../../../ui/kit";
import type { Booking, FormVersion } from "../../../api/types";
import { parse } from "../../../rules/formula";
import { ReviewFormTab } from "./ReviewFormTab";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});
const json = (x: unknown, status = 200) => new Response(JSON.stringify(x), { status, headers: { "Content-Type": "application/json" } });

const field = (key: string, label: string, type: string, config: Record<string, unknown> = {}) => ({
  id: key.length,
  section: 1,
  key,
  label,
  helper_text: "",
  type,
  config,
  required: false,
  required_if: null,
  show_if: null,
  visible: true,
  order: 0,
  is_system: false,
  access: {},
  locked: false,
  library: null,
  level: "edit",
});
const FEE = "IF({review.tshirt}, 50, 0) + {review.conveyance}";
const TREE = {
  id: 9,
  pages: [
    {
      id: 1,
      title: "Review",
      sections: [
        {
          id: 1,
          title: "Pay",
          fields: [
            field("tshirt", "Wore the T-shirt?", "yes_no"),
            field("selfie", "Selfie", "show_answer", { source: "start.note" }),
            field("conveyance", "Conveyance", "currency"),
            field("total", "Total fee", "calc", { formula: FEE, ast: parse(FEE), money: true }),
          ],
        },
      ],
    },
  ],
  checks: [],
} as unknown as FormVersion;
const START = { pages: [{ id: 2, title: "Check-in", sections: [{ id: 2, title: "S", fields: [field("note", "Note", "short_text")] }] }] };

function renderTab(onUnsaved?: (n: number) => void) {
  return render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <ToastProvider>
          <ReviewFormTab
            booking={{ id: "b1", stage: "completed", answers: {} } as unknown as Booking}
            insp={{ answers: { start: { note: "Looks fine" } } } as never}
            trees={{ start: START, inspection: null, end: null } as never}
            bookingTree={null}
            onUnsaved={onUnsaved}
          />
          <a href="/ops/today">Today</a>
        </ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

function mount(review: Record<string, unknown> | { status: number; body: unknown }, onUnsaved?: (n: number) => void) {
  const sent: unknown[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const u = String(url);
    if (u.includes("/review") && init?.method === "PATCH") {
      sent.push(JSON.parse(String(init.body)));
      return json({ ...(review as object), answers: { tshirt: true, conveyance: 120, total: 170 }, row_version: 2 });
    }
    if (u.includes("/review")) return "status" in review ? json(review.body, review.status as number) : json(review);
    if (u.includes("form-versions/9")) return json(TREE);
    return json({ results: [], next: null });
  });
  renderTab(onUnsaved);
  return sent;
}

/** Ops press Save. */
const save = () => userEvent.click(screen.getByRole("button", { name: "Save" }));

const REVIEW = { open: true, version: 9, answers: {}, defaults: { tshirt: true }, overrides: {}, row_version: 1, last: null };

describe("the Review tab", () => {
  it("locks what this person may only view, and works a fee out from the expert's rate", async () => {
    const rate = "{expert.travel_rate} * 10";
    const tree = structuredClone(TREE) as unknown as { pages: { sections: { fields: unknown[] }[] }[] };
    tree.pages[0]!.sections[0]!.fields.push(
      field("km", "km to here", "number"),
      field("pay", "Pay", "calc", { formula: rate, ast: parse(rate), money: true }),
    );
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
      String(url).includes("form-versions/9")
        ? json(tree)
        : json({ ...REVIEW, answers: { km: 6 }, view_only: ["km"], expert: { travel_rate: 4 } }),
    );
    render(
      <MemoryRouter>
        <QueryClientProvider client={new QueryClient()}>
          <ToastProvider>
            <ReviewFormTab
              booking={{ id: "b1", stage: "completed", answers: {} } as unknown as Booking}
              insp={undefined}
              trees={{ start: null, inspection: null, end: null } as never}
              bookingTree={null}
            />
          </ToastProvider>
        </QueryClientProvider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("spinbutton", { name: "km to here" })).toBeDisabled();
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toBeEnabled();
    expect(screen.getByText("₹40")).toBeInTheDocument();
  });

  it("shows a suggestion, works the fee out live and saves only when Ops press Save", async () => {
    const sent = mount(REVIEW);
    expect(await screen.findByText("Suggested · saved with your next change")).toBeInTheDocument();
    expect(screen.getByText("Looks fine")).toBeInTheDocument(); // Show answer: the check-in's note
    expect(screen.getByText(/Waiting for Conveyance/)).toBeInTheDocument();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await userEvent.type(screen.getByRole("spinbutton", { name: "Conveyance" }), "120");
    expect(screen.getByText("₹170")).toBeInTheDocument();
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });
    expect(sent).toEqual([]); // nothing until Save, however long Ops wait
    expect(screen.getByText("1 change not saved")).toBeInTheDocument();
    await save();
    await waitFor(() => expect(sent).toEqual([{ answers: { tshirt: true, conveyance: 120 }, row_version: 1 }]));
  });

  it("asks before a change not saved is lost: the booking's tabs are told, a link out asks", async () => {
    const told: number[] = [];
    const sent = mount(REVIEW, (n) => told.push(n));
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "42");
    expect(told.at(-1)).toBe(1); // a tab switch on the booking page asks first
    fireEvent.click(screen.getByRole("link", { name: "Today" }));
    expect(await screen.findByText("Discard 1 change?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(42);
    await save();
    await waitFor(() => expect(sent).toHaveLength(1));
    await waitFor(() => expect(told.at(-1)).toBe(0));
  });

  it("a save that fails says Not saved, keeps the change, and Save tries again", async () => {
    const sent = mount(REVIEW);
    const before = (
      globalThis.fetch as unknown as { getMockImplementation: () => (u: unknown, i?: RequestInit) => Promise<Response> }
    ).getMockImplementation();
    let down = true;
    vi.mocked(globalThis.fetch).mockImplementation(async (url, init) =>
      init?.method === "PATCH" && down ? json({ code: "SERVER", detail: "Something went wrong." }, 500) : before(url, init),
    );
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "42");
    await save();
    expect(await screen.findByText("Not saved: The server had a problem. Try again in a moment.")).toBeInTheDocument(); // with the reason
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(42);
    down = false;
    await save();
    await waitFor(() => expect(sent).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Changes not saved" })).toBeNull()); // saved: the bar goes
  });

  it("shows the save bar only while something is changed, and Discard asks, then drops the changes", async () => {
    const sent = mount({ ...REVIEW, defaults: {} });
    const box = await screen.findByRole("spinbutton", { name: "Conveyance" });
    expect(screen.queryByRole("region", { name: "Changes not saved" })).toBeNull(); // nothing changed: no bar
    await userEvent.type(box, "42");
    expect(screen.getByRole("region", { name: "Changes not saved" })).toHaveTextContent("1 change not saved");
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(await screen.findByText("Discard 1 change?")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Discard" }).at(-1)!);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Changes not saved" })).toBeNull());
    expect(box).toHaveValue(null); // back to what is saved
    expect(sent).toEqual([]);
  });

  /** Every Save is beaten by someone else's (409); the Review then reads as [then] ("down": it fails). */
  function beaten(first: Record<string, unknown>, then: Record<string, unknown> | "down") {
    const sent: unknown[] = [];
    let after = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      if (u.includes("/review") && init?.method === "PATCH") {
        sent.push(JSON.parse(String(init.body)));
        after = true;
        return json({ code: "STALE_REVIEW", detail: "Someone else saved this Review meanwhile." }, 409);
      }
      if (u.includes("/review")) {
        if (after && then === "down") return json({ code: "X", detail: "down" }, 500);
        return json({ ...REVIEW, defaults: {}, ...first, ...(after ? (then as object) : {}) });
      }
      if (u.includes("form-versions/9")) return json(TREE);
      return json({ results: [], next: null });
    });
    renderTab();
    return sent;
  }

  it("when someone else saved meanwhile, their answer shows and Ops' other changes are kept", async () => {
    const sent = beaten({}, { answers: { conveyance: 300 }, row_version: 2 });
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "42");
    await userEvent.click(screen.getByRole("radio", { name: "No" }));
    await save();
    expect(await screen.findByText(/Someone else changed Conveyance meanwhile; their answer is shown/)).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(300); // theirs, never overwritten
    expect(screen.getByRole("radio", { name: "No" })).toBeChecked(); // Ops' other change kept
    expect(sent).toHaveLength(1);
  });

  it("on a Review nobody saved yet (row version 0), a colleague's first save is never overwritten", async () => {
    beaten({ row_version: 0 }, { answers: { conveyance: 300 }, row_version: 1 });
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "42");
    await save();
    expect(await screen.findByText(/Someone else changed Conveyance meanwhile/)).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(300);
  });

  it("a colleague only confirming a suggestion is not a change of theirs: Ops' answer stays", async () => {
    beaten({ defaults: { tshirt: true } }, { answers: { tshirt: true }, row_version: 2 });
    await userEvent.click(await screen.findByRole("radio", { name: "No" }));
    await save();
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
    expect(screen.getByRole("radio", { name: "No" })).toBeChecked();
    expect(screen.queryByText(/Someone else changed/)).toBeNull();
  });

  it("a failed reload keeps the form and its changes, and leaving still asks", async () => {
    beaten({}, "down");
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "42");
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await save();
    for (let i = 0; i < 5; i++)
      await act(async () => {
        vi.advanceTimersByTime(3_000); // the reload is tried again, and fails again
      });
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(42);
    fireEvent.click(screen.getByRole("link", { name: "Today" }));
    expect(await screen.findByText("Discard 1 change?")).toBeInTheDocument();
  });

  it("if the Review closes while changes wait, leaving still asks", async () => {
    beaten({}, { open: false, row_version: 2 });
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "42");
    await save();
    expect(await screen.findByText("Not open yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Today" }));
    expect(await screen.findByText("Discard 1 change?")).toBeInTheDocument();
  });

  it("a change made again while its save was on its way is Ops' own, never taken for someone else's", async () => {
    const sent: { answers: Record<string, unknown>; row_version: number }[] = [];
    let release!: () => void;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      if (u.includes("/review") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body)) as { answers: Record<string, unknown>; row_version: number };
        sent.push(body);
        if (sent.length === 1) {
          await new Promise<void>((r) => (release = r));
          return json({ ...REVIEW, defaults: {}, answers: { conveyance: 10 }, row_version: 2 });
        }
        if (sent.length === 2) return json({ code: "STALE_REVIEW", detail: "Someone else saved this Review meanwhile." }, 409);
        return json({ ...REVIEW, defaults: {}, answers: { conveyance: 100 }, row_version: 4 });
      }
      if (u.includes("/review"))
        return json({ ...REVIEW, defaults: {}, ...(sent.length >= 2 ? { answers: { conveyance: 10, total: 60 }, row_version: 3 } : {}) });
      if (u.includes("form-versions/9")) return json(TREE);
      return json({ results: [], next: null });
    });
    renderTab();
    const box = await screen.findByRole("spinbutton", { name: "Conveyance" });
    await userEvent.type(box, "10");
    await save();
    await userEvent.type(box, "0"); // 100, while 10 is on its way
    await act(async () => release());
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
    await save(); // beaten by a recalculation (total), nobody touched Conveyance
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(100); // still Ops' own
    expect(screen.queryByText(/Someone else changed/)).toBeNull();
  });

  it("a newer Review that left Ops' questions alone (a recalculation) keeps every change; Save then goes", async () => {
    const sent: { row_version: number }[] = [];
    let recalculated = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      if (u.includes("/review") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body)) as { row_version: number };
        sent.push(body);
        if (body.row_version === 1) {
          recalculated = true;
          return json({ code: "STALE_REVIEW", detail: "Someone else saved this Review meanwhile." }, 409);
        }
        return json({ ...REVIEW, defaults: {}, answers: { conveyance: 42, total: 42 }, row_version: 3 });
      }
      if (u.includes("/review"))
        return json({ ...REVIEW, defaults: {}, ...(recalculated ? { answers: { total: 99 }, row_version: 2 } : {}) });
      if (u.includes("form-versions/9")) return json(TREE);
      return json({ results: [], next: null });
    });
    renderTab();
    await userEvent.type(await screen.findByRole("spinbutton", { name: "Conveyance" }), "42");
    await save();
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
    expect(screen.getByRole("spinbutton", { name: "Conveyance" })).toHaveValue(42); // kept
    await save();
    await waitFor(() => expect(sent.map((b) => b.row_version)).toEqual([1, 2])); // the newer version, no overwrite
  });

  it("a shown answer set editable is changed here and sent to the original question", async () => {
    const sent = mount({ ...REVIEW, defaults: {}, editable_sources: ["start.note"] });
    const box = await screen.findByRole("textbox", { name: "Note" });
    expect(box).toHaveValue("Looks fine");
    expect(screen.getByText("From Check-in · changing it changes the check-in answer")).toBeInTheDocument();
    await userEvent.clear(box);
    await userEvent.type(box, "Dent");
    await save();
    await waitFor(() => expect(sent).toEqual([{ answers: {}, sources: { "start.note": ["Looks fine", "Dent"] }, row_version: 1 }]));
  });

  async function refusedWith(code: string, detail: string, status: number) {
    const sent = mount({ ...REVIEW, defaults: {}, editable_sources: ["start.note"] });
    const box = await screen.findByRole("textbox", { name: "Note" });
    const before = (
      globalThis.fetch as unknown as { getMockImplementation: () => (u: unknown, i?: RequestInit) => Promise<Response> }
    ).getMockImplementation();
    vi.mocked(globalThis.fetch).mockImplementation(async (url, init) =>
      init?.method === "PATCH" ? (sent.push(JSON.parse(String(init.body))), json({ code, detail }, status)) : before(url, init),
    );
    await userEvent.type(box, "!");
    await save();
    return sent;
  }

  it("a change its form needs more for waits with the reason, goes along with the next one, and can be undone", async () => {
    const sent = await refusedWith("SOURCE_NEEDS_MORE", "Its own form also needs: Photo. Fill it in on the Inspection tab.", 400);
    expect(await screen.findByText(/Not saved yet · Its own form also needs: Photo/)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Note" })).toHaveValue("Looks fine!"); // kept, not thrown away
    await userEvent.type(screen.getByRole("textbox", { name: "Note" }), "?");
    await save();
    await waitFor(() => expect(sent.at(-1)).toMatchObject({ sources: { "start.note": ["Looks fine", "Looks fine!?"] } }));
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.getByRole("textbox", { name: "Note" })).toHaveValue("Looks fine");
    expect(screen.queryByText(/Not saved yet/)).toBeNull();
  });

  it("a change refused for good goes back at once", async () => {
    await refusedWith("STALE_ANSWER", "Someone changed this answer since you opened it.", 409);
    expect((await screen.findAllByText(/Someone changed this answer/)).length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Note" })).toHaveValue("Looks fine"));
  });

  it("a shown answer not editable for this person stays read-only", async () => {
    mount({ ...REVIEW, editable_sources: [] });
    expect(await screen.findByText("Looks fine")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Note" })).toBeNull();
  });

  it("a suggestion Ops changed is no longer called a suggestion", async () => {
    mount(REVIEW);
    expect(await screen.findByText("Suggested · saved with your next change")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "No" }));
    expect(screen.queryByText("Suggested · saved with your next change")).toBeNull();
  });

  it("saves one at a time and keeps what was typed while a save was on its way", async () => {
    const sent: { answers: Record<string, unknown>; row_version: number }[] = [];
    let release!: () => void;
    let n = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      if (u.includes("/review") && init?.method === "PATCH") {
        sent.push(JSON.parse(String(init.body)));
        n += 1;
        if (n === 1) await new Promise<void>((r) => (release = r)); // the first save is slow
        return json({ ...REVIEW, defaults: {}, answers: {}, row_version: n + 1 });
      }
      if (u.includes("/review")) return json({ ...REVIEW, defaults: {} });
      if (u.includes("form-versions/9")) return json(TREE);
      return json({ results: [], next: null });
    });
    render(
      <MemoryRouter>
        <QueryClientProvider client={new QueryClient()}>
          <ToastProvider>
            <ReviewFormTab
              booking={{ id: "b1", stage: "completed", answers: {} } as unknown as Booking}
              trees={{ start: START, inspection: null, end: null } as never}
              bookingTree={null}
            />
          </ToastProvider>
        </QueryClientProvider>
      </MemoryRouter>,
    );
    const box = await screen.findByRole("spinbutton", { name: "Conveyance" });
    await userEvent.type(box, "12");
    await save();
    await waitFor(() => expect(sent).toHaveLength(1));
    await userEvent.type(box, "0"); // typed while the first save is still on its way
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled(); // one save at a time
    await act(async () => release());
    await save();
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toEqual({ answers: { conveyance: 120 }, row_version: 2 });
  });

  it("says once who changed the Review last, not under each answer", async () => {
    mount({
      ...REVIEW,
      defaults: {},
      answers: { tshirt: true, conveyance: 5, total: 55 },
      last: { by: "Asha", at: "2026-12-02T09:00:00Z" },
    });
    expect(await screen.findByText(/^Last changed by Asha · /)).toBeInTheDocument();
    expect(screen.queryByText(/^by Asha/)).toBeNull();
  });

  it("shows the number Ops typed over, not the calculated one", async () => {
    mount({ ...REVIEW, defaults: {}, answers: { conveyance: 5, total: 999 }, overrides: { calc: { total: 999 } } });
    expect(await screen.findByText("₹999")).toBeInTheDocument();
  });

  it("works a formula out from the booking's timing", async () => {
    const tree = {
      ...TREE,
      pages: [
        {
          ...TREE.pages[0]!,
          sections: [
            {
              ...TREE.pages[0]!.sections[0]!,
              fields: [field("late", "Late fee", "calc", { ast: parse("IF({timing.late}, 0, 50)"), money: true })],
            },
          ],
        },
      ],
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const u = String(url);
      if (u.includes("/review")) return json({ ...REVIEW, defaults: {} });
      if (u.includes("form-versions/9")) return json(tree);
      return json({ results: [], next: null });
    });
    const timing = { late_minutes: 12, duration_minutes: 40, late: true, quick: false };
    render(
      <MemoryRouter>
        <QueryClientProvider client={new QueryClient()}>
          <ToastProvider>
            <ReviewFormTab
              booking={{ id: "b1", stage: "completed", answers: {}, timing } as unknown as Booking}
              trees={{ start: START, inspection: null, end: null } as never}
              bookingTree={null}
            />
          </ToastProvider>
        </QueryClientProvider>
      </MemoryRouter>,
    );
    expect(await screen.findByText("₹0")).toBeInTheDocument();
  });

  it("waits for the booking to be completed", async () => {
    mount({ ...REVIEW, open: false });
    expect(await screen.findByText("The Review opens once the expert has checked in and any conflict is settled.")).toBeInTheDocument();
  });

  it("says when there is no Review form yet", async () => {
    mount({ status: 409, body: { code: "NO_REVIEW_FORM", detail: "Publish the Review form first." } });
    expect(await screen.findByText("No Review form yet")).toBeInTheDocument();
  });
});
