// Experts Accept or Deny their leads (docs/plan-booking-acknowledgement.md): what Ops see.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Booking, LastDeny, User } from "./api/types";
import { Actions } from "./pages/ops/booking/Actions";
import { AnswerPill, DenyNote } from "./pages/ops/booking/DenyNote";
import { ToastProvider } from "./ui/kit";

afterEach(() => vi.restoreAllMocks());
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
function serve(routes: Record<string, unknown>) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input).split("?")[0]!;
    const hit = Object.entries(routes).find(([p]) => url.endsWith(p));
    return hit ? (hit[1] instanceof Response ? hit[1] : json(hit[1])) : json([]);
  });
}
const shell = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <ToastProvider>{ui}</ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );

// 05:12Z = 10:42 am in India
const TEXT: LastDeny = { by: { id: 7, name: "Vikrant Singh" }, at: "2026-12-11T05:12:00Z", reason: "Too far for 11 am.", voice: null };
const VOICE: LastDeny = { ...TEXT, reason: "", voice: { id: "v1", seconds: 14 } };
const booking = (b: Partial<Booking> = {}) =>
  ({
    id: "b1",
    booking_id: "AA30017",
    stage: "draft",
    inspection_type: "pdi",
    assigned_expert: null,
    answers: { booking_id: "AA30017", inspection_date: "2026-12-11", inspection_time: "11:00" },
    ...b,
  }) as Booking;
const EXPERTS = [
  { id: 7, name: "Vikrant Singh", username: "vikrant141", is_active: true, phone: "+919876500000" },
  { id: 8, name: "Nitish Kumar", username: "nitish", is_active: true },
] as User[];

describe("a deny Ops read", () => {
  it("names who and when, the reason, and calls him", () => {
    shell(<DenyNote deny={TEXT} phone="+919876500000" />);
    expect(screen.getByText(/^Denied by Vikrant Singh · .*10:42 am$/)).toBeInTheDocument(); // with the day
    expect(screen.getByText("Too far for 11 am.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Call Vikrant" })).toHaveAttribute("href", "tel:+919876500000");
  });

  it("plays a voice note only when asked, and says when it is gone", async () => {
    serve({ "media/v1/url": { url: "https://r2/v1.m4a", preview_url: null } });
    shell(<DenyNote deny={VOICE} />);
    await userEvent.click(screen.getByRole("button", { name: "Voice note 0:14" }));
    await waitFor(() => expect(document.querySelector("audio")).toHaveAttribute("src", "https://r2/v1.m4a"));
    vi.restoreAllMocks();
    serve({ "media/v1/url": json({ code: "VOICE_REMOVED", detail: "This voice note was deleted after 90 days." }, 410) });
    shell(<DenyNote deny={VOICE} />);
    await userEvent.click(screen.getAllByRole("button", { name: "Voice note 0:14" })[0]!);
    expect(await screen.findByText("This voice note was deleted after 90 days.")).toBeInTheDocument();
  });

  it("says when a voice note is not there yet, and can be tried again", async () => {
    serve({ "media/v1/url": json({ code: "VOICE_NOT_READY", detail: "The voice note is still arriving. Try again in a minute." }, 409) });
    shell(<DenyNote deny={VOICE} />);
    await userEvent.click(screen.getByRole("button", { name: "Voice note 0:14" }));
    expect(await screen.findByText("The voice note is still arriving. Try again in a minute.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Voice note 0:14" })).toBeEnabled();
  });

  it("never opens the booking when Ops use the player in a row", async () => {
    serve({ "media/v1/url": { url: "https://r2/v1.m4a", preview_url: null } });
    const open = vi.fn();
    shell(
      // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
      <div onClick={open}>
        <DenyNote deny={VOICE} />
      </div>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Voice note 0:14" }));
    await waitFor(() => expect(document.querySelector("audio")).not.toBeNull());
    await userEvent.click(document.querySelector("audio")!);
    expect(open).not.toHaveBeenCalled();
  });
});

describe("the answer chip", () => {
  it("shows only on an assigned booking", () => {
    const answer = { state: "accepted" as const, at: "2026-12-11T04:35:00Z" };
    shell(
      <>
        <AnswerPill booking={booking({ stage: "assigned", answer })} />
        <AnswerPill booking={booking({ stage: "in_progress", answer })} />
      </>,
    );
    expect(screen.getAllByText("Accepted 10:05 am")).toHaveLength(1);
  });

  it("adds when Ops moved the time", () => {
    const answer = { state: "needed" as const, since: "2026-12-11T03:45:00Z", why: "time_changed" as const };
    shell(<AnswerPill booking={booking({ stage: "assigned", answer })} />);
    expect(screen.getByText(/^Waiting for answer · /)).toBeInTheDocument();
    expect(screen.getByText("Time changed 9:15 am")).toBeInTheDocument();
  });
});

describe("assigning a denied booking", () => {
  it("marks each expert who denied it, and says he must accept", async () => {
    serve({ "bookings/b1": booking({ denials: [{ expert: 7, at: "2026-12-11T05:12:00Z" }] }) });
    shell(<Actions kind="assign" booking={booking()} experts={EXPERTS} onClose={() => {}} onDone={() => {}} fail={() => {}} />);
    expect(await screen.findByText(/^Denied this (at|on) .*10:42 am$/)).toBeInTheDocument();
    expect(screen.getAllByText(/^Denied this/)).toHaveLength(1); // Nitish never denied it
    expect(screen.getByText("They get a push and must accept before they can check in.")).toBeInTheDocument();
  });
});
