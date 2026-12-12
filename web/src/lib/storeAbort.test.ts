import { afterEach, describe, expect, it, vi } from "vitest";
import { putJob } from "./store";

afterEach(() => vi.unstubAllGlobals());

/** An IndexedDB whose write request succeeds and whose transaction then aborts (a full disk). */
function fullDisk() {
  const db = {
    transaction: () => {
      const t: Record<string, unknown> & { onabort?: () => void } = {};
      t.objectStore = () => ({
        put: () => {
          const req: { result?: string; onsuccess?: () => void } = {};
          setTimeout(() => {
            req.result = "u1";
            req.onsuccess?.();
            t.error = new Error("QuotaExceededError");
            t.onabort?.();
          });
          return req;
        },
      });
      return t;
    },
  };
  vi.stubGlobal("indexedDB", {
    open: () => {
      const r: { result?: unknown; onsuccess?: () => void } = {};
      setTimeout(() => {
        r.result = db;
        r.onsuccess?.();
      });
      return r;
    },
  });
}

describe("files kept in the browser (web review SE-A-2)", () => {
  it("a write the browser undid (full disk) is not reported as kept", async () => {
    fullDisk();
    await expect(putJob({ clientUuid: "u1" } as never)).rejects.toThrow("QuotaExceededError");
  });
});
