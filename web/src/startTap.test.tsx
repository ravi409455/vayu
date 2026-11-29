// Check-in and the inspection are two steps (owner, 2026-11-29): "Checked in" as a stage word,
// the four timing rows, the "Correct the start time" pop-up and the renamed "Arrived late".
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "./auth";
import { shownStage, STAGE_LABEL } from "./api/labels";
import type { Booking } from "./api/types";
import { viewQuery } from "./lib/bookingViews";
import { NEED_KIND } from "./lib/problems";
import { FLAG_NAME } from "./lib/timing";
import { Settings } from "./pages/admin/Settings";
import { TimingCard } from "./pages/ops/booking/TimingCard";
import { ToastProvider } from "./ui/kit";

afterEach(() => vi.restoreAllMocks());
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const PERMS = ["bookings.review_timing", "settings.view", "settings.edit", "forms.view"];
const ME = { id: 1, username: "o", name: "O", role: "admin", permissions: Object.fromEntries(PERMS.map((p) => [p, "all"])) };
function serve(routes: Record<string, (init?: RequestInit) => unknown>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    calls.push({ url, init });
    if (url.includes("auth/me")) return json(ME);
    const hit = Object.entries(routes).find(([p]) => url.split("?")[0]!.endsWith(p));
    if (!hit) return json([]);
    const out = hit[1](init);
    return out instanceof Response ? out : json(out);
  });
  return calls;
}
const shell = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <AuthProvider>
          <ToastProvider>{ui}</ToastProvider>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );

// India is +5:30: 05:52Z = 11:22 am, 06:00Z = 11:30 am, 06:35Z = 12:05 pm
const booking = (over: Partial<NonNullable<Booking["timing"]>> = {}, b: Partial<Booking> = {}) =>
  ({
    id: "b1",
    booking_id: "B1",
    stage: "submitted",
    inspection_type: "pdi",
    answers: { inspection_date: "2026-11-29", inspection_time: "11:00" },
    arrived_at: "2026-11-29T05:52:00Z",
    began_at: "2026-11-29T06:00:00Z",
    timing: {
      late_minutes: 22,
      duration_minutes: 35,
      wait_minutes: 8,
      ended_at: "2026-11-29T06:35:00Z",
      late: true,
      quick: true,
      min_minutes: 40,
      grace_minutes: 15,
      late_reviewed_by: null,
      late_reviewed_at: null,
      quick_reviewed_by: null,
      quick_reviewed_at: null,
      ...over,
    },
    ...b,
  }) as Booking;

describe("the Checked in stage word", () => {
  it("in progress without a Start tap shows as Checked in; with one, In progress", () => {
    expect(STAGE_LABEL[shownStage({ stage: "in_progress", began_at: null })]).toBe("Checked in");
    expect(STAGE_LABEL[shownStage({ stage: "in_progress", began_at: "2026-11-29T06:00:00Z" })]).toBe("In progress");
    expect(shownStage({ stage: "assigned", began_at: null })).toBe("assigned");
    expect(Object.values(STAGE_LABEL)).toEqual([
      "Unassigned",
      "Assigned",
      "Checked in",
      "In progress",
      "Uploading",
      "Completed",
      "Cancelled",
    ]);
    expect(viewQuery("checked_in")).toEqual({ stage: "checked_in", order: "schedule" });
  });
  it("the late flag is Arrived late everywhere", () => {
    expect(FLAG_NAME.late).toBe("Arrived late");
    expect(NEED_KIND.late).toBe("Arrived late");
  });
});

describe("the booking's timing line", () => {
  it("shows booked, arrived, started and finished with their notes and flags", async () => {
    serve({ "/master-lists/inspection_type/items": () => [] });
    shell(<TimingCard booking={booking()} typeLabel={(k) => String(k).toUpperCase()} onChanged={() => {}} />);
    const card = await screen.findByRole("region", { name: "Timing" });
    expect(card).toHaveTextContent("waited 8 minArrived11:22 am22 min lateNeeds review");
    expect(card).toHaveTextContent("took 35 minStarted11:30 am");
    expect(card).toHaveTextContent("Finished12:05 pmToo quick · PDI needs 40 minNeeds review");
    expect(within(card).getAllByText("Needs review")).toHaveLength(2); // red: someone must look
    expect(card.querySelectorAll(".tl-bad")).toHaveLength(2);
    expect(await within(card).findAllByRole("button", { name: "Mark reviewed" })).toHaveLength(2);
    expect(await within(card).findByRole("button", { name: "Correct time" })).toBeTruthy();
  });
  it("says not yet for a missing time, early arrivals, and the unverified clock", async () => {
    serve({});
    shell(
      <TimingCard
        booking={booking(
          { late: false, quick: false, late_minutes: -5, ended_at: null, wait_minutes: null, duration_minutes: null },
          { unverified_time: true, began_at: null, stage: "in_progress" },
        )}
        typeLabel={String}
        onChanged={() => {}}
      />,
    );
    const card = await screen.findByRole("region", { name: "Timing" });
    expect(card).toHaveTextContent("5 min early");
    expect(card.querySelector(".tl-ok")).toHaveTextContent("Arrived"); // early: green
    expect(card).toHaveTextContent("Startednot yet");
    expect(card).toHaveTextContent("Finishednot yet");
    expect(card).toHaveTextContent("waiting"); // checked in, not started
    expect(card.querySelectorAll(".tl-todo")).toHaveLength(2);
    expect(card).toHaveTextContent("Time not verified: this phone's clock wasn't checked, so the server's times are used.");
    expect(within(card).queryByRole("button", { name: "Correct time" })).toBeNull();
    expect(within(card).queryByText("Arrived late")).toBeNull();
  });
  it("shows on a booking nobody has reached yet, and a reviewed flag goes grey with who looked", async () => {
    serve({});
    const empty = { late: false, quick: false, late_minutes: null, duration_minutes: null, wait_minutes: null };
    const { unmount } = shell(
      <TimingCard
        booking={booking({ ...empty, ended_at: null }, { stage: "assigned", arrived_at: null, began_at: null })}
        typeLabel={String}
        onChanged={() => {}}
      />,
    );
    const card = await screen.findByRole("region", { name: "Timing" });
    expect(card.querySelectorAll(".tl-todo")).toHaveLength(3); // only Booked is filled
    unmount();
    shell(
      <TimingCard
        booking={booking({ quick: false, late_reviewed_by: "Asha", late_reviewed_at: "2026-11-29T07:00:00Z" })}
        typeLabel={String}
        onChanged={() => {}}
      />,
    );
    const again = await screen.findByRole("region", { name: "Timing" });
    expect(again).toHaveTextContent("Reviewed · Asha");
    expect(again.querySelectorAll(".tl-bad")).toHaveLength(0);
    expect(within(again).queryByText("Needs review")).toBeNull();
  });
  it("is left out on a cancelled booking", () => {
    serve({});
    const { container } = shell(<TimingCard booking={booking({}, { stage: "cancelled" })} typeLabel={String} onChanged={() => {}} />);
    expect(container.querySelector(".timing-card")).toBeNull();
  });
  it("Correct time sends the new start and the reason, and shows the server's refusal", async () => {
    let refuse = true;
    const calls = serve({
      "/start-time": () =>
        refuse ? json({ code: "OUT_OF_RANGE", detail: "The start must be after the check-in and before the wrap-up." }, 400) : booking(),
    });
    const changed = vi.fn();
    shell(<TimingCard booking={booking()} typeLabel={String} onChanged={changed} />);
    await userEvent.click(await screen.findByRole("button", { name: "Correct time" }));
    const dlg = await screen.findByRole("dialog", { name: "Correct the start time" });
    expect(dlg).toHaveTextContent("Checked in 11:22 am · finished 12:05 pm");
    const save = within(dlg).getByRole("button", { name: "Save" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true); // a reason is required
    const at = within(dlg).getByLabelText("Started at") as HTMLInputElement;
    expect(at.value).toBe("2026-11-29T11:30");
    await userEvent.clear(at);
    await userEvent.type(at, "2026-11-29T11:40");
    await userEvent.type(within(dlg).getByLabelText("Reason"), "Phone was off");
    await userEvent.click(save);
    expect(await within(dlg).findByRole("alert")).toHaveTextContent("The start must be after the check-in and before the wrap-up.");
    const sent = calls.find((c) => c.url.includes("bookings/b1/start-time"))!;
    expect(JSON.parse(String(sent.init!.body))).toEqual({ began_at: "2026-11-29T11:40:00+05:30", reason: "Phone was off" });
    refuse = false;
    await userEvent.click(save);
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(screen.queryByRole("dialog", { name: "Correct the start time" })).toBeNull();
  });
});

describe("the Settings help", () => {
  it("says late is the check-in and too quick runs from Start inspection to the wrap-up", async () => {
    serve({
      "/settings/timing": () => ({ late_grace_minutes: 15, min_minutes_default: 30, min_minutes_by_type: {} }),
      "/settings/media": () => ({ photo_days: 0, video_days: 0 }),
      "/forms": () => [],
    });
    shell(<Settings />);
    expect(
      await screen.findByText(
        "A booking whose check-in is more than this after its booked time shows as “Arrived late”. Example: booked 10:00, grace 15 → a check-in after 10:15 is late.",
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        "An inspection faster than this, from Start inspection to sending the wrap-up, shows as “Too quick”. Used for any type without its own number below.",
      ),
    ).toBeTruthy();
  });
});
