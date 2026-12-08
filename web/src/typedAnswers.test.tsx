// Lists that also take a typed answer (owner, 2026-12-02): the "Allow typed answers" checkbox on a
// choice field and on a master list, the search-or-type box Ops edit with, and the small "typed"
// mark Ops and Admin see next to an answer that is not one of the options.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "./auth";
import type { FormField } from "./api/types";
import { MasterLists } from "./pages/admin/MasterLists";
import { AnswerValue } from "./ui/AnswerSheet";
import { FieldInput } from "./ui/FieldInputs";
import type { RenderProps } from "./ui/FormRenderer";
import { ToastProvider } from "./ui/kit";

afterEach(() => vi.restoreAllMocks());
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ME = { id: 1, username: "a", name: "A", role: "admin", permissions: { "master_lists.manage": "all" } };
function serve(routes: Record<string, (init?: RequestInit) => unknown>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    calls.push({ url, init });
    if (url.includes("auth/me")) return json(ME);
    const hit = Object.entries(routes).find(([p]) => url.split("?")[0]!.endsWith(p));
    return json(hit ? hit[1](init) : []);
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
const field = (type: string, config: Record<string, unknown>): FormField => ({
  id: 1,
  section: 1,
  key: "maker",
  label: "Car Company",
  helper_text: "",
  type,
  required: false,
  required_if: null,
  show_if: null,
  visible: true,
  order: 0,
  is_system: false,
  access: {},
  locked: false,
  library: null,
  config,
});
const OPTS = [
  { key: "tata", label: "Tata" },
  { key: "toyota", label: "Toyota" },
];
const p = {} as RenderProps;

describe("typed answers", () => {
  it("marks an answer that is not one of the options, and only that one", () => {
    serve({});
    shell(<AnswerValue f={field("multi_choice", { options: OPTS })} v={["tata", "Lexus"]} />);
    expect(screen.getByText("Tata")).toBeInTheDocument();
    expect(screen.getByText(/Lexus/)).toBeInTheDocument();
    expect(screen.getAllByText("typed")).toHaveLength(1);
  });

  it("a field that allows typing takes an option by its name, or the text as typed", async () => {
    serve({});
    const onChange = vi.fn();
    const f = field("single_choice", { options: OPTS, allow_typed: true });
    shell(<FieldInput f={f} value="" derived={null} required={false} readOnly={false} onChange={onChange} p={p} />);
    const box = screen.getByRole("combobox", { name: "Car Company" });
    await userEvent.type(box, "toyota");
    expect(onChange).toHaveBeenLastCalledWith("toyota");
    await userEvent.clear(box);
    await userEvent.type(box, "Lexus");
    expect(onChange).toHaveBeenLastCalledWith("Lexus");
  });

  it("never rewrites what is being typed, and keeps the field's error for screen readers", async () => {
    serve({});
    const f = field("single_choice", { options: OPTS, allow_typed: true });
    function Live() {
      const [v, setV] = useState<unknown>("");
      return <FieldInput f={f} value={v} derived={null} required error="This is needed." readOnly={false} onChange={setV} p={p} />;
    }
    shell(<Live />);
    const box = screen.getByRole("combobox", { name: "Car Company" });
    await userEvent.type(box, "tata nexon");
    expect(box).toHaveValue("tata nexon"); // "tata" picked Tata on the way, the text stayed
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(box).toHaveAttribute("aria-required", "true");
  });

  it("a field without it keeps today's buttons", () => {
    serve({});
    shell(
      <FieldInput
        f={field("single_choice", { options: OPTS })}
        value=""
        derived={null}
        required={false}
        readOnly={false}
        onChange={vi.fn()}
        p={p}
      />,
    );
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByRole("radio", { name: "Toyota" })).toBeInTheDocument();
  });

  it("multi-choice adds a typed answer once, and the name of an option ticks that option", async () => {
    serve({});
    const onChange = vi.fn();
    const f = field("multi_choice", { options: OPTS, allow_typed: true });
    shell(<FieldInput f={f} value={["tata"]} derived={null} required={false} readOnly={false} onChange={onChange} p={p} />);
    const box = screen.getByRole("combobox", { name: "Type your own answer for Car Company" });
    await userEvent.type(box, "Hinge noise{Enter}");
    expect(onChange).toHaveBeenLastCalledWith(["tata", "Hinge noise"]);
    await userEvent.type(box, "TOYOTA");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(onChange).toHaveBeenLastCalledWith(["tata", "toyota"]);
  });

  it("Admin turns typed answers on for a master list, never for City", async () => {
    const calls = serve({
      "master-lists": () => [
        { id: 1, key: "car_make_model", name: "Car make/model", allow_typed: false },
        {
          id: 2,
          key: "city",
          name: "City",
          allow_typed: false,
          system: true,
          used_for: "Decides which experts can get a booking.",
          typed_locked: "City picks the expert, so it stays a fixed list.",
        },
      ],
      "master-lists/car_make_model": () => ({ id: 1, key: "car_make_model", name: "Car make/model", allow_typed: true }),
    });
    shell(<MasterLists />);
    const box = await screen.findByRole("checkbox", { name: "Allow typed answers" });
    await userEvent.click(box);
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH" && c.url.includes("master-lists/car_make_model"))).toBe(true));
    const sent = calls.find((c) => c.init?.method === "PATCH")!;
    expect(JSON.parse(String(sent.init!.body))).toEqual({ allow_typed: true });
    // a locked list shows the tick switched off, with the server's reason beside it
    await userEvent.click(screen.getByRole("button", { name: /^City/ }));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Allow typed answers" })).toBeDisabled());
    expect(screen.getByText("City picks the expert, so it stays a fixed list.")).toBeInTheDocument();
    expect(screen.getByText(/The app itself uses this list: Decides which experts/)).toBeInTheDocument();
  });

  it("Admin makes a new list; its key follows the name", async () => {
    const calls = serve({
      "master-lists": (init) =>
        init?.method === "POST"
          ? { id: 9, key: "paint_shade", name: "Paint shade", allow_typed: false, system: false, used_for: "", typed_locked: "" }
          : [{ id: 2, key: "city", name: "City", allow_typed: false, system: true, used_for: "x", typed_locked: "y" }],
    });
    shell(<MasterLists />);
    await userEvent.click(await screen.findByRole("button", { name: "New list" }));
    await userEvent.type(screen.getByRole("textbox", { name: "List name" }), "Paint shade");
    expect(screen.getByRole("textbox", { name: "List key" })).toHaveValue("paint_shade");
    await userEvent.click(screen.getByRole("button", { name: "Create list" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "POST")).toBe(true));
    const sent = calls.find((c) => c.init?.method === "POST")!;
    expect(JSON.parse(String(sent.init!.body))).toEqual({ key: "paint_shade", name: "Paint shade" });
    await waitFor(() => expect(screen.queryByRole("form", { name: "New list" })).toBeNull());
  });

  it("Admin deletes a list of their own after a question; a System list has no Delete", async () => {
    const calls = serve({
      "master-lists": () => [
        { id: 9, key: "paint_shade", name: "Paint shade", allow_typed: false, system: false, used_for: "", typed_locked: "" },
        { id: 2, key: "city", name: "City", allow_typed: false, system: true, used_for: "x", typed_locked: "y" },
      ],
    });
    shell(<MasterLists />);
    // the side list keeps the app's own lists apart from the ones an Admin made
    const own = await screen.findByRole("group", { name: "Your lists" });
    expect(await within(own).findByRole("button", { name: "Paint shade" })).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "System lists" })).getByRole("button", { name: "City" })).toBeInTheDocument();
    await userEvent.click(within(own).getByRole("button", { name: "Paint shade" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete list" }));
    expect(calls.some((c) => c.init?.method === "DELETE")).toBe(false);
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete list" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "DELETE" && c.url.includes("master-lists/paint_shade"))).toBe(true));
    await userEvent.click(screen.getByRole("button", { name: /^City/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Delete list" })).toBeNull());
  });
});
