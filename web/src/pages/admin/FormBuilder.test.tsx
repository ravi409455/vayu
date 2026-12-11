import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../auth";
import { FormBuilder, PublishDialog } from "./FormBuilder";

afterEach(() => vi.restoreAllMocks());

const noop = () => {};

describe("publish dialog", () => {
  it("lists blocking problems and hides the publish button", () => {
    render(
      <PublishDialog
        state={{ issues: [{ path: "fields.door", code: "X", message: "needs options" }], warnings: [], done: false }}
        type="custom"
        onClose={noop}
        onPublish={noop}
      />,
    );
    expect(screen.getByText("Fix these first")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("needs options");
    expect(screen.queryByRole("button", { name: "Publish now" })).toBeNull();
  });
  it("asks for a last confirmation when clean, and shows PDF warnings afterwards", async () => {
    const onPublish = vi.fn();
    const u = userEvent.setup();
    const { rerender } = render(
      <PublishDialog state={{ issues: [], warnings: [], done: false }} type="custom" onClose={noop} onPublish={onPublish} />,
    );
    expect(screen.getByText(/Experts use it for every new inspection/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Publish now" }));
    expect(onPublish).toHaveBeenCalled();
    rerender(
      <PublishDialog
        state={{
          issues: [],
          warnings: [{ path: "", code: "FIELD_NOT_IN_PDF", message: "Field 'odometer' is not shown in the PDF template." }],
          done: true,
        }}
        type="custom"
        onClose={noop}
        onPublish={noop}
      />,
    );
    expect(screen.getByText("Published")).toBeInTheDocument();
    expect(screen.getByText(/odometer/)).toBeInTheDocument();
  });
  it("says who uses the new version: Ops for the Review and the booking form", () => {
    const { rerender } = render(
      <PublishDialog state={{ issues: [], warnings: [], done: false }} type="review" onClose={noop} onPublish={noop} />,
    );
    expect(screen.getByText(/Ops use it for every Review not yet approved/)).toBeInTheDocument();
    expect(screen.queryByText(/Experts/)).toBeNull();
    rerender(<PublishDialog state={{ issues: [], warnings: [], done: false }} type="booking" onClose={noop} onPublish={noop} />);
    expect(screen.getByText(/Ops use it for every new booking/)).toBeInTheDocument();
    rerender(<PublishDialog state={{ issues: [], warnings: [], done: false }} type="start" onClose={noop} onPublish={noop} />);
    expect(screen.getByText(/Experts use it for every new check-in/)).toBeInTheDocument();
  });
});

describe("the form builder's publish button", () => {
  it("is not clickable until the draft's version has loaded (a click before that did nothing)", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => {
      release = r;
    });
    const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("auth/me"))
        return ok({
          id: 1,
          username: "a",
          name: "A",
          role: "admin",
          permissions: { "forms.edit": "all", "forms.publish": "all", "forms.view": "all" },
        });
      if (url.includes("form-versions/7")) {
        await gate;
        return ok({ id: 7, form: 1, number: 2, status: "draft", published_at: null, row_version: 0, pages: [], checks: [] });
      }
      if (url.endsWith("forms/1"))
        return ok({
          id: 1,
          key: "pdi",
          type: "custom",
          name: "PDI",
          is_active: true,
          inspection_type: "pdi",
          draft_version: { id: 7, number: 2 },
          published_version: { id: 6, number: 1 },
        });
      return ok([]);
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/forms/1"]}>
          <AuthProvider>
            <Routes>
              <Route path="/forms/:id" element={<FormBuilder />} />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const publish = await screen.findByRole("button", { name: /Check & publish/ });
    expect(publish).toBeDisabled();
    release();
    await waitFor(() => expect(publish).toBeEnabled());
  });
});

describe("unsaved Ratings / Key Checks edits (web review SE-C-2)", () => {
  it("a tab switch asks first instead of dropping them", async () => {
    const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const permissions = { "forms.edit": "all", "forms.publish": "all", "forms.view": "all" };
      if (url.includes("auth/me")) return ok({ id: 1, username: "a", name: "A", role: "admin", permissions });
      if (url.includes("validate")) return ok({ issues: [] });
      if (url.includes("form-versions/7"))
        return ok({
          id: 7,
          form: 1,
          number: 2,
          status: "draft",
          published_at: null,
          row_version: 0,
          pages: [],
          checks: [],
          key_checks: [],
        });
      if (url.endsWith("forms/1"))
        return ok({ id: 1, key: "pdi", type: "custom", name: "PDI", is_active: true, draft_version: { id: 7, number: 2 } });
      return ok([]);
    });
    const u = userEvent.setup();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/forms/1"]}>
          <AuthProvider>
            <Routes>
              <Route path="/forms/:id" element={<FormBuilder />} />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await u.click(await screen.findByRole("tab", { name: "Ratings" }));
    const minor = await screen.findByLabelText("Minor");
    await u.clear(minor);
    await u.type(minor, "0.5");
    await u.click(screen.getByRole("tab", { name: "Questions" }));
    expect(screen.getByText("Leave without saving?")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(screen.getByLabelText("Minor")).toHaveValue(0.5);
    await u.click(screen.getByRole("tab", { name: "Questions" }));
    await u.click(screen.getByRole("button", { name: "Discard changes" }));
    await u.click(screen.getByRole("tab", { name: "Ratings" }));
    expect(await screen.findByLabelText("Minor")).toHaveValue(0.25); // what is saved
  });
});

describe("unsaved changes in the form builder", () => {
  it("are kept until the person chooses, whichever way they leave the question", async () => {
    const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    const field = (id: number, label: string) => ({
      id,
      key: `f${id}`,
      label,
      type: "short_text",
      helper_text: "",
      required: false,
      required_if: null,
      show_if: null,
      visible: true,
      access: {},
      config: {},
      order: id,
    });
    const page = {
      id: 1,
      title: "Page",
      order: 0,
      visible: true,
      gate: false,
      show_if: null,
      access: {},
      sections: [
        {
          id: 2,
          page: 1,
          title: "Sec",
          order: 0,
          visible: true,
          show_if: null,
          access: {},
          fields: [field(11, "First question"), field(12, "Second question")],
        },
      ],
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const permissions = { "forms.edit": "all", "forms.publish": "all", "forms.view": "all" };
      if (url.includes("auth/me")) return ok({ id: 1, username: "a", name: "A", role: "admin", permissions });
      if (url.includes("validate")) return ok({ issues: [] });
      if (url.includes("form-versions/7"))
        return ok({ id: 7, form: 1, number: 2, status: "draft", published_at: null, row_version: 0, pages: [page], checks: [] });
      if (url.endsWith("forms/1"))
        return ok({ id: 1, key: "review", type: "review", name: "Review", is_active: true, draft_version: { id: 7, number: 2 } });
      return ok([]);
    });
    const u = userEvent.setup();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/forms/1"]}>
          <AuthProvider>
            <a href="/elsewhere">Elsewhere</a>
            <Routes>
              <Route path="/forms/:id" element={<FormBuilder />} />
              <Route path="/elsewhere" element={<p>Another page</p>} />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const ask = () => screen.queryByText("Leave without saving?");
    await u.click(await screen.findByText("First question"));
    await u.click(await screen.findByText("Second question")); // nothing changed: no question asked
    expect(ask()).toBeNull();
    const label = () => screen.getByDisplayValue(/Second question/);
    await u.type(label(), " new");
    await u.click(screen.getByText("First question"));
    expect(ask()).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(label()).toHaveValue("Second question new");
    await u.click(screen.getByRole("button", { name: /Check & publish/ }));
    expect(ask()).toBeInTheDocument();
    expect(screen.queryByText("Ready to publish")).toBeNull();
    await u.click(screen.getByRole("button", { name: "Keep editing" }));
    const closing = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(closing);
    expect(closing.defaultPrevented).toBe(true);
    // discarded to publish: the editor shows what is saved, and nothing is left to ask about
    await u.click(screen.getByRole("button", { name: /Check & publish/ }));
    await u.click(screen.getByRole("button", { name: "Discard changes" }));
    await screen.findByText("Ready to publish");
    await u.click(screen.getByRole("button", { name: "Close" }));
    expect(label()).toHaveValue("Second question");
    // saved, the reload still on its way: no question
    await u.type(label(), " saved");
    await u.click(screen.getByRole("button", { name: "Save field" }));
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("fields/12"))).toBe(true));
    await u.click(screen.getByText("First question"));
    expect(ask()).toBeNull();
    await u.click(screen.getByText("Second question"));
    await u.type(label(), " again");
    await u.click(screen.getByText("Elsewhere"));
    await u.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByText("Another page")).toBeInTheDocument();
  });
});
