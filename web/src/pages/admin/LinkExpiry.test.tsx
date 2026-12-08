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

describe("Settings → Download links", () => {
  it("saves how many days links that leave Vayu keep working", async () => {
    const sent: { url: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      if (init?.method === "PUT") sent.push({ url: u, body: JSON.parse(String(init.body)) });
      if (u.includes("auth/me"))
        return json({
          id: 1,
          username: "nitish",
          name: "Nitish",
          role: "admin",
          permissions: { "settings.view": "all", "settings.edit": "all" },
        });
      if (u.includes("settings/links")) return json({ days: 30 });
      if (u.includes("settings/media")) return json({ photo_days: 0, video_days: 0 });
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
    const box = await screen.findByLabelText("Links work for (days)");
    await userEvent.clear(box);
    await userEvent.type(box, "7");
    const card = box.closest("section")!;
    await userEvent.click(card.querySelector("button.primary")!);
    await waitFor(() => expect(sent).toContainEqual({ url: "/api/v1/settings/links", body: { days: 7 } }));
  });
});
