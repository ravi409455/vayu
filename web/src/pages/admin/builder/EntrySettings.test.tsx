import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FormSummary } from "../../../api/types";
import { ToastProvider } from "../../../ui/kit";
import { EntrySettings } from "./EntrySettings";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
const FORM: FormSummary = {
  id: 7,
  key: "service_history",
  type: "entry",
  name: "Service history",
  is_active: true,
  inspection_type: "",
  draft_version: null,
  published_version: { id: 3, number: 1 },
  entry_prefix: "SH",
  entry_access: { ops: ["fill", "see"] },
  ops_see: "all",
};

function setup(edit = true) {
  const sent: { url: string; method: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    sent.push({ url: String(url), method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : null });
    return json(FORM);
  });
  const onSaved = vi.fn();
  render(
    <ToastProvider>
      <EntrySettings form={FORM} edit={edit} onSaved={onSaved} />
    </ToastProvider>,
  );
  return { sent, onSaved };
}

describe("EntrySettings", () => {
  it("gives Ops one more action and saves the whole list", async () => {
    const { sent, onSaved } = setup();
    await userEvent.click(screen.getByLabelText("Ops: edit"));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(sent[0]).toMatchObject({
      url: "/api/v1/forms/7/entry-settings",
      method: "PATCH",
      body: { entry_access: { ops: ["fill", "see", "edit"] } },
    });
  });

  it("switches Ops to their own entries", async () => {
    const { sent } = setup();
    await userEvent.click(screen.getByRole("button", { name: "Only their own" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]!.body).toEqual({ ops_see: "own" });
  });

  it("is read-only without the right to edit forms", () => {
    setup(false);
    expect(screen.getByLabelText("Ops: fill")).toBeDisabled();
    expect(screen.getByLabelText("Admin: delete")).toBeChecked();
  });

  it("turns Clone on", async () => {
    const { sent } = setup();
    await userEvent.click(within(screen.getByRole("group", { name: "Allow Clone" })).getByRole("button", { name: "On" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ url: "/api/v1/forms/7", method: "PATCH", body: { allow_clone: true } });
  });
});
