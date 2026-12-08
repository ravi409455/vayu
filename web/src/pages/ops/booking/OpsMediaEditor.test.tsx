import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../../auth";
import { ToastProvider } from "../../../ui/kit";
import { OpsMediaEditor, type StagedFile } from "./OpsMediaEditor";

vi.mock("../../../lib/uploadManager", async (orig) => ({
  ...(await orig<typeof import("../../../lib/uploadManager")>()),
  addFile: vi.fn(async () => "new-1"),
  uploaded: vi.fn(async () => undefined),
  discardFile: vi.fn(async () => undefined),
}));

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
const f = {
  key: "shock",
  label: "Shocker Photo",
  type: "photo",
  part: "inspection" as const,
  section: "S",
  max: 2,
  opsOk: true,
  accept: "image/*",
};

function mount(ids: string[], staged: StagedFile[] = [], max = 2) {
  const fetched = vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async (url) =>
      String(url).includes("auth/me")
        ? json({ id: 1, username: "o", role: "ops", permissions: { "media.manage": "all", "submissions.edit": "all" } })
        : json({}),
    );
  const onStage = vi.fn();
  const onUndo = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AuthProvider>
          <ToastProvider>
            <OpsMediaEditor
              booking={{ id: "b1", stage: "submitted" } as never}
              f={{ ...f, max }}
              ids={ids}
              staged={staged}
              onStage={onStage}
              onUndo={onUndo}
            />
          </ToastProvider>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetched, onStage, onUndo };
}

describe("Photos in the section editor (owner-approved)", () => {
  it("a replaced photo is only staged: uploaded, not put in until Save", async () => {
    globalThis.URL.createObjectURL = vi.fn(() => "blob:x");
    const { fetched, onStage } = mount(["a1"]);
    const replace = await screen.findByLabelText("Replace Shocker Photo");
    await userEvent.upload(replace as HTMLInputElement, new File(["x"], "p.jpg", { type: "image/jpeg" }));
    await vi.waitFor(() =>
      expect(onStage).toHaveBeenCalledWith(expect.objectContaining({ id: "new-1", replaces: "a1", fieldKey: "shock" })),
    );
    expect(fetched.mock.calls.some(([u]) => String(u).includes("/attach"))).toBe(false);
  });

  it("shows a staged photo as Not saved with Undo, and no Add tile once full", async () => {
    const { onUndo } = mount(["a1"], [{ part: "inspection", fieldKey: "shock", id: "n1", preview: "blob:y" }]);
    expect(await screen.findByText("Not saved")).toBeInTheDocument();
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
    expect(screen.queryByLabelText("Add to Shocker Photo")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Undo/ }));
    expect(onUndo).toHaveBeenCalledWith("n1");
  });

  it("offers Add while the field has room", async () => {
    mount(["a1"]);
    expect(await screen.findByLabelText("Add to Shocker Photo")).toBeInTheDocument();
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
  });
});
