import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { lastMonth, Payouts, rupees } from "./Payouts";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
const DATA = {
  date_from: "2026-12-01",
  date_to: "2026-12-02",
  pay: "total_fee",
  when: "approved",
  options: { pay: [{ key: "total_fee", label: "Total inspection fee" }], when: [{ key: "approved", label: "Approved?" }] },
  rows: [
    { id: "b1", booking_id: "AA30001", date: "2026-12-01", expert: 7, reviewed: true, counts: true, pay: 580 },
    { id: "b2", booking_id: "AA30002", date: "2026-12-02", expert: 7, reviewed: false, counts: false, pay: 0 },
  ],
  experts: [{ expert: 7, name: "Priyanshu", approved: 1, waiting: 1, pay: 580 }],
};

describe("Payouts", () => {
  it("names last month's first and last day", () => {
    expect(lastMonth(new Date("2026-03-15T06:00:00Z"))).toEqual(["2026-02-01", "2026-02-28"]);
    expect(rupees(24360)).toBe("₹24,360");
  });

  it("totals per expert and lists their bookings, asking with the chosen questions", async () => {
    const asked: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      asked.push(String(url));
      return json(DATA);
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <Payouts />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("button", { name: "Priyanshu" })).toBeInTheDocument();
    expect(screen.getAllByText("₹580")).toHaveLength(2); // the total and the expert's row
    await userEvent.click(screen.getByRole("button", { name: "Priyanshu" }));
    expect(screen.getByRole("link", { name: "AA30001" })).toHaveAttribute("href", "/booking/b1?tab=review");
    expect(screen.getByText("Not reviewed")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Count only when"), "all");
    expect(asked.at(-1)).toContain("when=all");
    expect(screen.getByRole("link", { name: /Download CSV/ }).getAttribute("href")).toContain("export=csv");
  });
});
