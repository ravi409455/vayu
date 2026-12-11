import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../auth";
import { ToastProvider } from "../../ui/kit";
import { Settings } from "./Settings";

afterEach(() => vi.restoreAllMocks());
const json = (x: unknown) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });

function show(saved: { photo_days: number; video_days: number }) {
  const sent: unknown[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const u = String(url);
    if (init?.method === "PUT" && u.includes("settings/media")) sent.push(JSON.parse(String(init.body)));
    if (u.includes("auth/me"))
      return json({
        id: 1,
        username: "nitish",
        name: "Nitish",
        role: "admin",
        permissions: { "settings.view": "all", "settings.edit": "all" },
      });
    if (u.includes("settings/links")) return json({ days: 30 });
    if (u.includes("settings/media")) return json(saved);
    if (u.includes("settings/timing")) return json({ late_grace_minutes: 15, min_minutes_default: 30, min_minutes_by_type: {} });
    return json([]);
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter>
            <Settings />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return sent;
}

const storage = () => screen.getByRole("region", { name: "Photo and video storage" });
const saveIn = (el: HTMLElement) => Array.from(el.querySelectorAll("button")).find((b) => b.textContent === "Save")!;

describe("Settings → Photo and video storage (web review SE-C-9)", () => {
  it("asks before a shorter limit deletes originals for good; Cancel saves nothing", async () => {
    const sent = show({ photo_days: 365, video_days: 365 });
    const box = await screen.findByLabelText("Keep photos for (days)");
    await userEvent.clear(box);
    await userEvent.type(box, "90");
    await userEvent.click(saveIn(storage()));
    expect(await screen.findByText("Delete older photos and videos for good?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(sent).toEqual([]);
    await userEvent.click(saveIn(storage()));
    await userEvent.click(await screen.findByRole("button", { name: "Save and delete" }));
    await waitFor(() => expect(sent).toEqual([{ photo_days: 90, video_days: 365 }]));
  });

  it("saves a longer limit without asking (nothing is deleted)", async () => {
    const sent = show({ photo_days: 90, video_days: 90 });
    const box = await screen.findByLabelText("Keep videos for (days)");
    await userEvent.clear(box);
    await userEvent.type(box, "365");
    await userEvent.click(saveIn(storage()));
    await waitFor(() => expect(sent).toEqual([{ photo_days: 90, video_days: 365 }]));
    expect(screen.queryByText("Delete older photos and videos for good?")).toBeNull();
  });
});
