import { render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Preview } from "./Preview";

// pdf.js as a stand-in: each opened PDF says when it is closed
const pdf = vi.hoisted(() => ({ opened: 0, closed: 0 }));
vi.mock("pdfjs-dist", () => ({
  GlobalWorkerOptions: {},
  getDocument: () => {
    pdf.opened += 1;
    return {
      promise: Promise.resolve({
        getPage: async () => ({
          getViewport: () => ({ width: 100, height: 140 }),
          render: () => ({ promise: Promise.resolve(), cancel: () => {} }),
        }),
        destroy: async () => {
          pdf.closed += 1;
        },
      }),
    };
  },
}));
vi.mock("pdfjs-dist/build/pdf.worker.min.mjs?url", () => ({ default: "worker.js" }));

beforeEach(() => {
  pdf.opened = pdf.closed = 0;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({} as never);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const PAGES = [{ width: 100, height: 140, parts: [] }];

describe("the report preview", () => {
  it("closes each PDF it opened once drawn, so redraws do not pile up in memory", async () => {
    const props = { pages: PAGES, selected: null, names: {}, onSelect: () => {} };
    const { rerender } = render(<Preview pdf={btoa("first")} {...props} />);
    await waitFor(() => expect(pdf.opened).toBe(1));
    await waitFor(() => expect(pdf.closed).toBe(1));
    rerender(<Preview pdf={btoa("second")} {...props} />);
    await waitFor(() => expect(pdf.opened).toBe(2));
    await waitFor(() => expect(pdf.closed).toBe(2));
  });
});
