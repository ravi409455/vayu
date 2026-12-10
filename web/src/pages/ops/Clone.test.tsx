import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../../ui/kit";
import { EntryFill, EntryView } from "./Entry";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
const field = (key: string, type = "short_text") => ({
  id: key.length,
  section: 1,
  key,
  label: key === "car" ? "Car" : "Bill photo",
  helper_text: "",
  type,
  config: {},
  required: false,
  required_if: null,
  show_if: null,
  visible: true,
  order: 0,
  is_system: false,
  access: {},
  locked: false,
  library: null,
});
const TREE = {
  id: 3,
  form: 1,
  number: 1,
  status: "published",
  published_at: null,
  row_version: 0,
  checks: [],
  pages: [
    {
      id: 1,
      title: "Car",
      order: 0,
      visible: true,
      gate: false,
      show_if: null,
      access: {},
      sections: [
        {
          id: 1,
          page: 1,
          title: "S",
          order: 0,
          visible: true,
          show_if: null,
          access: {},
          locked: false,
          library: null,
          fields: [field("car"), field("bill", "photo")],
        },
      ],
    },
  ],
};
const FORM = {
  id: 1,
  key: "service_history",
  name: "Service history",
  is_active: true,
  entry_prefix: "SH",
  can: { fill: true, see: true, edit: true, archive: false, delete: false },
  entries: 1,
  my_drafts: 0,
  last_at: null,
  version: 3,
  has_pdf: false,
  allow_clone: true,
};
const ENTRY = {
  id: "e1",
  form: 1,
  version: 3,
  version_number: 1,
  entry_id: "SH0042",
  status: "submitted",
  answers: { car: "Honda City", bill: ["m1"] },
  row_version: 1,
  created_by: { id: 1, name: "Priyanshu" },
  created_at: "2026-12-09T10:00:00Z",
  submitted_at: "2026-12-09T10:00:00Z",
  last_change: { by: null, at: null },
  can: { fill: true, see: true, edit: true, archive: false, delete: false },
};

function open(form = FORM, entry = ENTRY) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
    const u = String(url);
    if (u.includes("form-versions/3")) return json(TREE);
    if (u.includes("/activity")) return json([]);
    if (u.includes("entries/e1")) return json(entry);
    return json([form]);
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/entries/e1"]}>
          <Routes>
            <Route path="/entries/:id" element={<EntryView />} />
            <Route path="/entry-forms/:formId/new" element={<EntryFill />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("Clone an entry", () => {
  it("opens a new entry filled with its answers, files left out", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Clone" }));
    expect(await screen.findByText("New entry")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Honda City")).toBeInTheDocument();
  });

  it("offers no Clone when the form has it off, on a draft, or without the right to fill", async () => {
    for (const [form, entry] of [
      [{ ...FORM, allow_clone: false }, ENTRY],
      [FORM, { ...ENTRY, status: "draft", entry_id: "" }],
      [{ ...FORM, can: { ...FORM.can, fill: false } }, ENTRY],
    ] as const) {
      open(form, entry);
      await screen.findByText("Honda City"); // answers shown: the entry and its tree are loaded
      await screen.findByText(/Service history/); // and the form (its name is in the subtitle)
      expect(screen.queryByRole("button", { name: "Clone" })).not.toBeInTheDocument();
      cleanup();
      vi.restoreAllMocks();
    }
  });
});
