import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../../ui/kit";
import { Designer } from "./PdfDesigner";

// the preview draws with pdf.js, not needed here
vi.mock("./report/usePreview", () => ({
  usePreview: () => ({ whole: null, patches: {}, drawing: null, wholePdf: null }),
}));

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown, status = 200) => new Response(JSON.stringify(x), { status, headers: { "Content-Type": "application/json" } });
const DRAFT = { id: 7, template: 1, number: 2, status: "draft", row_version: 3, definition: { schema: 2, filename: "x.pdf", pages: [] } };

function mount() {
  const calls: { url: string; method: string }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const u = String(url);
    const method = init?.method ?? (init?.body ? "POST" : "GET");
    calls.push({ url: u, method });
    if (u.includes("pdf-template-versions/7") && method === "PATCH")
      return json({ code: "INVALID", detail: "A spacer needs a height." }, 400);
    if (u.includes("pdf-template-versions/7/checks")) return json({ issues: [], unused: [] });
    if (u.includes("pdf-template-versions/7/publish")) return json({ ...DRAFT, status: "published" });
    if (u.includes("pdf-template-versions/7")) return json(DRAFT);
    if (u.includes("pdf-shared")) return json([]);
    return json({ results: [], next: null });
  });
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <ToastProvider>
          <Designer
            template={{ id: 1, form: 5, form_key: "pdi", versions: [{ id: 7, number: 2, status: "draft" }] }}
            editable
            refresh={() => {}}
            copyTargets={[]}
            onOpen={() => {}}
          />
        </ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
  return calls;
}

describe("the PDF designer", () => {
  it("publishes nothing when the latest changes could not be saved: the live layout stays", async () => {
    const calls = mount();
    await userEvent.click(await screen.findByRole("button", { name: "Publish" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    // why, in the same words, and that the live layout stayed
    expect(await screen.findByText("Not published: A spacer needs a height. The live layout is unchanged.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/publish"))).toBe(false);
    // the changes are still not saved: leaving the page asks
    const leave = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(leave);
    expect(leave.defaultPrevented).toBe(true);
  });

  it("undoes the last change: a page added (or a part, a grid, a column deleted) comes back as it was", async () => {
    mount();
    const undo = await screen.findByRole("button", { name: "Undo" });
    expect(undo).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Add page" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Blank page/ }));
    expect(await screen.findByRole("region", { name: /^Page 1:/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: /^Page 1:/ })).toBeNull());
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });
});
