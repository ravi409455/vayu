import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, explain, staleInfo } from "./client";
import { fetchAll } from "./hooks";

afterEach(() => vi.restoreAllMocks());

describe("requests can be cancelled (F-167)", () => {
  it("api() and fetchAll() hand the query's signal to fetch", async () => {
    const f = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async () => new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } }));
    const c = new AbortController();
    await api("bookings", { signal: c.signal });
    await fetchAll("users", undefined, c.signal);
    expect(f.mock.calls.map(([, init]) => init?.signal)).toEqual([c.signal, c.signal]);
  });
});

describe("error handling", () => {
  it("explains each kind of failure in plain words", () => {
    expect(explain(new ApiError(403, {}))).toMatch(/not allowed/);
    expect(explain(new ApiError(426, {}))).toMatch(/out of date/);
    expect(explain(new ApiError(429, {}))).toMatch(/Too many/);
    expect(explain(new ApiError(500, {}))).toMatch(/server had a problem/);
    expect(explain(new ApiError(400, { code: "X", detail: "Booking ID 'A' is already used." }))).toBe("Booking ID 'A' is already used.");
    expect(explain(new ApiError(400, { city: ["Not a valid choice."] }))).toBe("city: Not a valid choice.");
    // the server's shape (one_shape): detail is the first field's message, fields name it
    const field = { inspection_date: ["Enter a valid date."] };
    expect(explain(new ApiError(400, { ...field, code: "INVALID", detail: "Enter a valid date.", fields: field }))).toBe(
      "inspection date: Enter a valid date.",
    );
    const general = { non_field_errors: ["Pick one."] };
    expect(explain(new ApiError(400, { code: "INVALID", detail: "Pick one.", fields: general }))).toBe("Pick one.");
    expect(explain(new TypeError("network"))).toMatch(/connection/);
  });
  it("reads who changed a booking from a 409", () => {
    const e = new ApiError(409, {
      code: "STALE_BOOKING",
      detail: "x",
      changed_by: "priya",
      changed_at: "2026-11-23T10:00:00Z",
      changed_keys: ["city"],
      row_version: 4,
    });
    expect(staleInfo(e)).toEqual({ by: "priya", at: "2026-11-23T10:00:00Z", keys: ["city"], rowVersion: 4 });
    expect(staleInfo(new ApiError(409, { code: "DRAFT_EXISTS" }))).toBeNull();
    expect(staleInfo(new Error("x"))).toBeNull();
  });
  it("a 401 signs the person out and a 426 asks for a reload", async () => {
    const { setApiHandlers } = await import("./client");
    const onUnauthorized = vi.fn();
    const onUpgrade = vi.fn();
    setApiHandlers({ onUnauthorized, onUpgrade });
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 401, headers: { "Content-Type": "application/json" } }));
    await expect(api("x")).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).toHaveBeenCalledOnce();
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 426, headers: { "Content-Type": "application/json" } }));
    await expect(api("x")).rejects.toMatchObject({ status: 426 });
    expect(onUpgrade).toHaveBeenCalledOnce();
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 401, headers: { "Content-Type": "application/json" } }));
    onUnauthorized.mockClear();
    await expect(api("auth/login", { body: {} })).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).toHaveBeenCalledOnce(); // sign-in failures are 401 too: wrong password shows its own message
  });
  it("sends the CSRF token on writes only", async () => {
    document.cookie = "csrftoken=abc123";
    const spy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } }));
    await api("x");
    await api("x", { body: { a: 1 } });
    const [get, post] = spy.mock.calls.map((c) => (c[1]?.headers ?? {}) as Record<string, string>);
    expect(get?.["X-CSRFToken"]).toBeUndefined();
    expect(post?.["X-CSRFToken"]).toBe("abc123");
  });
});

describe("a button that saves shows busy until done (no double clicks)", () => {
  it("marks the clicked button busy through the save and its reload, and swallows clicks meanwhile", async () => {
    let answer!: (r: Response) => void;
    vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise<Response>((r) => (answer = r)));
    const ok = () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    const btn = document.createElement("button");
    document.body.append(btn);
    const handler = vi.fn(async () => {
      await api("forms/1/drafts", { body: {} });
      await api("forms/1"); // the reload joins the busy click
    });
    btn.addEventListener("click", handler);

    btn.click();
    expect(btn.getAttribute("aria-busy")).toBe("true");
    btn.click(); // a second click while saving is ignored
    expect(handler).toHaveBeenCalledTimes(1);

    answer(ok());
    await vi.waitFor(() => expect(globalThis.fetch).toHaveBeenCalledTimes(2));
    expect(btn.getAttribute("aria-busy")).toBe("true"); // still reloading
    answer(ok());
    await vi.waitFor(() => expect(btn.hasAttribute("aria-busy")).toBe(false));
    btn.remove();
  });

  it("an autosave after typing is not the click's: the button stays clickable (the wizard's Next)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    const btn = document.createElement("button");
    const box = document.createElement("input");
    document.body.append(btn, box);
    btn.click(); // Next: no change of its own
    box.dispatchEvent(new Event("input", { bubbles: true })); // the expert types an answer
    await api("inspections/1/draft", { method: "PATCH", body: {} }); // ...and it autosaves
    expect(btn.hasAttribute("aria-busy")).toBe(false);
    btn.remove();
    box.remove();
  });

  it("a background poll during a save does not keep the button busy", async () => {
    let answer!: (r: Response) => void;
    const ok = () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    vi.spyOn(globalThis, "fetch").mockImplementation((url) =>
      String(url).includes("poll") ? new Promise<Response>(() => {}) : new Promise<Response>((r) => (answer = r)),
    );
    const btn = document.createElement("button");
    document.body.append(btn);
    btn.addEventListener("click", () => void api("forms/1/drafts", { body: {} }));
    btn.click();
    void api("uploads/poll"); // starts while the save is out and never answers
    expect(btn.getAttribute("aria-busy")).toBe("true");
    answer(ok());
    await vi.waitFor(() => expect(btn.hasAttribute("aria-busy")).toBe(false));
    btn.remove();
  });

  it("a background change (an upload, the start after a check-in) never takes the clicked button", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise<Response>(() => {}));
    const btn = document.createElement("button");
    const next = vi.fn();
    document.body.append(btn);
    btn.addEventListener("click", next);
    btn.click(); // Next, as the check-in photo is still on its way
    void api("media/initiate", { body: {}, background: true });
    expect(btn.hasAttribute("aria-busy")).toBe(false);
    btn.click(); // the next page's Next is not swallowed
    expect(next).toHaveBeenCalledTimes(2);
    btn.remove();
  });

  it("leaves a button alone when its click only reads", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("[]", { status: 200 }));
    const btn = document.createElement("button");
    document.body.append(btn);
    btn.addEventListener("click", () => void api("bookings"));
    btn.click();
    expect(btn.hasAttribute("aria-busy")).toBe(false);
    btn.remove();
  });
});
