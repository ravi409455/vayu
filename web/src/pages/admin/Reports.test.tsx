import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../auth";
import { ToastProvider } from "../../ui/kit";
import { fromServer, ReportEditor, toServer } from "./ReportEditor";
import { Reports, spanDates } from "./Reports";
import { EMPTY } from "../../ui/BookingFilters";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown, status = 200) => new Response(JSON.stringify(x), { status, headers: { "Content-Type": "application/json" } });
const T = {
  id: 4,
  name: "Expert payout",
  columns: [
    { ref: "booking.assigned_expert", header: "Engineer" },
    { ref: "review.total_fee", header: "Total Inspection Fee" },
  ],
  filters: { stage: "completed" },
  sort: ["booking.assigned_expert"],
  created_by: "Nitish",
  created_at: "2026-12-01T10:00:00Z",
  last_download_at: null,
  last_download_by: null,
  row_version: 2,
};
const ALL = { "exports.manage": "all", "exports.download": "all", "bookings.view": "all" };

function serve(perms: Record<string, string> = ALL) {
  const sent: { url: string; method: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const u = String(url);
    const method = init?.method ?? "GET";
    if (method !== "GET") sent.push({ url: u, method, body: init?.body ? JSON.parse(String(init.body)) : null });
    if (u.includes("auth/me")) return json({ id: 1, username: "nitish", name: "Nitish", role: "admin", permissions: perms });
    if (u.includes("count=1")) return json({ bookings: 19 });
    if (u.includes("inspection-types")) return json([{ key: "pdi", label: "PDI", available: true }]);
    if (u.includes("report-templates/columns"))
      return json([
        { ref: "booking.assigned_expert", label: "Assigned expert", form: "Booking", page: "Booking", section: "Expert", files: false },
        { ref: "booking.city", label: "City", form: "Booking", page: "Booking", section: "Place", files: false },
        { ref: "review.total_fee", label: "Total inspection fee", form: "Review", page: "Review", section: "Expert pay", files: false },
        { ref: "start.selfie", label: "Your selfie", form: "Check-in", page: "Check-in", section: "Arrival", files: true },
        // one page and section coming round again further down (the inspection forms put together)
        { ref: "inspection.insurance", label: "Vehicle Insurance", form: "Inspection", page: "Docs", section: "Docs", files: false },
        { ref: "inspection.fuel_type", label: "Fuel Type", form: "Inspection", page: "Car", section: "Engine", files: false },
        { ref: "inspection.bi_fuel", label: "Bi-Fuel Certificate", form: "Inspection", page: "Docs", section: "Docs", files: false },
      ]);
    if (u.includes("report-templates/4") && method === "PATCH") return json({ ...T, row_version: 3 });
    if (u.includes("report-templates/4")) return json(T);
    if (u.includes("report-templates/9")) return json({ ...T, id: 9 }); // the report just made
    if (u.endsWith("report-templates") && method === "POST") return json({ ...T, id: 9 }, 201);
    if (u.includes("report-templates")) return json([T]);
    return json({ results: [], next: null });
  });
  return sent;
}

function at(path: string, perms?: Record<string, string>) {
  const sent = serve(perms);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AuthProvider>
        <ToastProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/reports" element={<Reports />} />
              <Route path="/reports/:id" element={<ReportEditor />} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return sent;
}

describe("report dates", () => {
  it("knows weeks run Monday to Sunday and months end where they end", () => {
    const wed = new Date("2026-12-02T06:00:00Z"); // a Wednesday in India
    expect(spanDates("today", wed)).toEqual(["2026-12-02", "2026-12-02"]);
    expect(spanDates("7", wed)).toEqual(["2026-11-26", "2026-12-02"]);
    expect(spanDates("week", wed)).toEqual(["2026-11-30", "2026-12-02"]);
    expect(spanDates("last_week", wed)).toEqual(["2026-11-23", "2026-11-29"]);
    expect(spanDates("month", wed)).toEqual(["2026-12-01", "2026-12-02"]);
    expect(spanDates("last_month", wed)).toEqual(["2026-11-01", "2026-11-30"]);
  });

  it("keeps the bookings filters as the server reads them, and back", () => {
    const f = { ...EMPTY, stage: "completed", city: "delhi,noida", answers: [["review.approved", "true"]] as [string, string][] };
    const s = toServer(f);
    expect(s).toEqual({ stage: "completed", city: "delhi,noida", answers: '[["review.approved","true"]]' });
    expect(fromServer(s).answers).toEqual([["review.approved", "true"]]);
    expect(fromServer({ answers: "{bad" }).answers).toEqual([]);
    expect(toServer({ ...f, answers: [...f.answers, ["end.mode", "cash"]], match: "any" }).match).toBe("any");
  });
});

describe("the Reports page", () => {
  it("lists reports with who made them and downloads one for the chosen dates", async () => {
    at("/reports");
    expect(await screen.findByRole("link", { name: "Expert payout" })).toBeInTheDocument();
    expect(screen.getByText("Nitish")).toBeInTheDocument();
    expect(screen.getByText("Never")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Download/ }));
    expect(await screen.findByText("19 bookings")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Custom" }));
    const from = screen.getByLabelText("From");
    await userEvent.clear(from);
    await userEvent.type(from, "2026-11-01");
    const link = screen.getByRole("link", { name: /Download Excel/ });
    expect(link.getAttribute("href")).toContain("/api/v1/report-templates/4/download?date_from=2026-11-01");
  });

  it("will not download when the dates are the wrong way round", async () => {
    at("/reports");
    await userEvent.click(await screen.findByRole("button", { name: /Download/ }));
    const to = screen.getByLabelText("To");
    await userEvent.clear(to);
    await userEvent.type(to, "2000-01-01");
    expect(screen.getByText("The end date must be on or after the start.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Download Excel/ })).toBeDisabled();
  });

  it("only offers building to people who may", async () => {
    at("/reports", { "exports.download": "all", "bookings.view": "all" });
    expect(await screen.findByText("Expert payout")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Expert payout" })).toBeNull();
    expect(screen.queryByRole("button", { name: /New report/ })).toBeNull();
  });
});

describe("the report editor", () => {
  it("lists questions by form, page and section; adds and renames columns; saves with the row version", async () => {
    const sent = at("/reports/4");
    expect(await screen.findByLabelText("Header for Assigned expert")).toHaveValue("Engineer");
    expect(await screen.findByText("Booking › Place")).toBeInTheDocument(); // page › section
    expect(screen.queryByLabelText("Filter bookings")).toBeNull(); // no search box on a report
    await userEvent.click(await screen.findByRole("button", { name: "+ City" }));
    expect(screen.queryByRole("button", { name: "+ City" })).toBeNull(); // in the report now
    await userEvent.clear(screen.getByLabelText("Header for City"));
    await userEvent.type(screen.getByLabelText("Header for City"), "Where");
    await userEvent.selectOptions(screen.getByLabelText("Then by"), "booking.city");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]!.method).toBe("PATCH");
    expect(sent[0]!.body).toEqual({
      name: "Expert payout",
      columns: [T.columns[0], T.columns[1], { ref: "booking.city", header: "Where" }],
      filters: { stage: "completed" },
      sort: ["booking.assigned_expert", "booking.city"],
      row_version: 2,
    });
  });

  it("finds a question by name and keeps files as links", async () => {
    const sent = at("/reports/new");
    await userEvent.type(await screen.findByLabelText("Search questions"), "selfie");
    expect(screen.queryByRole("button", { name: "+ City" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /\+ Your selfie/ }));
    expect(screen.getByText("Links")).toBeInTheDocument();
    await userEvent.type(screen.getByPlaceholderText("e.g. Monthly expert pay"), "Selfies");
    await userEvent.click(screen.getByRole("button", { name: "Remove Your selfie" }));
    expect(screen.getByText("Add columns from the list.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /\+ Your selfie/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      method: "POST",
      body: { name: "Selfies", columns: [{ ref: "start.selfie", header: "Your selfie" }], sort: [] },
    });
  });

  it("search shows only what matches, also where a page and section come round again", async () => {
    at("/reports/new");
    expect(await screen.findByRole("button", { name: "+ Vehicle Insurance" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Search questions"), "fuel type");
    expect(screen.getByRole("button", { name: "+ Fuel Type" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Vehicle Insurance" })).toBeNull();
    expect(screen.queryByRole("button", { name: "+ Bi-Fuel Certificate" })).toBeNull();
  });

  it("deletes after asking", async () => {
    const sent = at("/reports/4");
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await userEvent.click(within_dialog());
    await waitFor(() => expect(sent.map((s) => s.method)).toEqual(["DELETE"]));
  });
});

function within_dialog() {
  const buttons = screen.getAllByRole("button", { name: "Delete" });
  return buttons[buttons.length - 1]!;
}
