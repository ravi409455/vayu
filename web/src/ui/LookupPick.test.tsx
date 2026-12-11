import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FormField } from "../api/types";
import type { RenderProps } from "./FormRenderer";
import { LookupPick } from "./LookupPick";

afterEach(() => vi.restoreAllMocks());
const f = { key: "previous_booking", label: "Previous booking", type: "lookup", config: {} } as unknown as FormField;
const SELFIE = "0b6f2c1e-9a52-4a51-8d8e-2f7a1c3d4e5f";
const PICKED = {
  id: "i1",
  label: "AA30041 · Rohit Sharma",
  copied: { booking: { customer_name: "Rohit Sharma" }, start: { selfie: [SELFIE] } },
};
const LIST = [
  { ...PICKED, at: null },
  { id: "i2", label: "AA30044 · Priya Mehta", copied: { booking: { customer_name: "Priya Mehta" } }, at: null },
];

function mount(p: Partial<RenderProps>, readOnly = false) {
  const onChange = vi.fn();
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async () => new Response(JSON.stringify(LIST), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <LookupPick f={f} value={PICKED} readOnly={readOnly} onChange={onChange} p={p as RenderProps} />
    </QueryClientProvider>,
  );
  return onChange;
}

describe("a Lookup question", () => {
  it("lets Ops pick again from the expert's list, with what it copies", async () => {
    const onChange = mount({ lookupFor: "insp1", bookingId: "b1", kind: "start" });
    const box = await screen.findByRole("combobox", { name: "Previous booking" });
    await waitFor(() => expect(box).toBeEnabled());
    expect(globalThis.fetch).toHaveBeenCalledWith(
      expect.stringContaining("inspections/insp1/lookup/start/previous_booking"),
      expect.anything(),
    );
    await userEvent.selectOptions(box, "i2");
    expect(onChange).toHaveBeenCalledWith({
      id: "i2",
      label: "AA30044 · Priya Mehta",
      copied: { booking: { customer_name: "Priya Mehta" } },
    });
    expect(screen.getByText("Customer name")).toBeInTheDocument();
  });

  it("lists for the expert filling in on the web, by booking, with the answers the list depends on", async () => {
    const values = { checkin_time: "2026-12-11T10:00:00+05:30", note: "only typed, never sent" };
    mount({ lookupByBooking: true, bookingId: "b1", kind: "start", values });
    const box = await screen.findByRole("combobox", { name: "Previous booking" });
    await waitFor(() => expect(box).toBeEnabled());
    const [url, init] = vi.mocked(globalThis.fetch).mock.calls.find(([u]) => String(u).includes("/lookup"))!;
    expect(String(url)).toContain("bookings/b1/lookup");
    expect(init?.method).toBe("POST"); // the answers never go in a URL
    expect(JSON.parse(String(init?.body))).toEqual({
      part: "start",
      key: "previous_booking",
      answers: { checkin_time: values.checkin_time },
    });
    expect(screen.getByRole("option", { name: "AA30044 · Priya Mehta" })).toBeInTheDocument();
  });

  it("asks again only when the check-in time changes, and keeps the last list (locked) if that fails", async () => {
    let calls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      if (!String(url).includes("/lookup")) return new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } });
      calls += 1;
      return calls === 1
        ? new Response(JSON.stringify(LIST), { status: 200, headers: { "Content-Type": "application/json" } })
        : new Response(JSON.stringify({ code: "X", detail: "down" }), { status: 500, headers: { "Content-Type": "application/json" } });
    });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const at = (checkin_time: string, note: string) => (
      <QueryClientProvider client={qc}>
        <LookupPick
          f={f}
          value={PICKED}
          readOnly={false}
          onChange={() => {}}
          p={{ lookupByBooking: true, bookingId: "b1", kind: "start", values: { checkin_time, note } } as unknown as RenderProps}
        />
      </QueryClientProvider>
    );
    const { rerender } = render(at("10:00", "a"));
    const box = await screen.findByRole("combobox", { name: "Previous booking" });
    await waitFor(() => expect(box).toBeEnabled());
    vi.useFakeTimers({ shouldAdvanceTime: true });
    rerender(at("10:00", "ab")); // typing in another answer
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(calls).toBe(1);
    rerender(at("11:00", "ab")); // a new check-in time: asked again, and that fails
    await waitFor(() => expect(calls).toBe(2));
    expect(await screen.findByRole("option", { name: "AA30044 · Priya Mehta" })).toBeInTheDocument(); // the last list stays
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Previous booking" })).toBeDisabled());
    vi.useRealTimers();
  });

  it("only shows the answer where the list is the phone's", () => {
    mount({}, true);
    expect(screen.getByText("AA30041 · Rohit Sharma")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Selfie 1 of 1" })).toBeInTheDocument(); // a copied photo
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(globalThis.fetch).not.toHaveBeenCalledWith(expect.stringContaining("/lookup/"), expect.anything()); // no list here
  });
});
