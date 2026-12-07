import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { OpenThumbs, PreviewMedia } from "./PreviewMedia";

vi.mock("./MediaThumb", () => ({
  Thumb: ({ id }: { id: string }) => <img alt={`thumb ${id}`} />,
  useMediaUrl: (id: string) => ({ url: `/full/${id}.jpg`, preview_url: `/small/${id}.jpg` }),
  isPdf: () => false,
  REMOVED_NOTE: "Deleted",
}));

describe("photos open in place (beta #10)", () => {
  it("a thumbnail opens the pop-up viewer with the full-size photo, never a new tab", async () => {
    render(<OpenThumbs ids={["a", "b"]} video={false} label="Door" />);
    await userEvent.click(screen.getByRole("button", { name: "Open Door 2 of 2" }));
    const dialog = await screen.findByRole("dialog", { name: "Door" });
    expect(dialog.querySelector("img.preview-media")?.getAttribute("src")).toBe("/full/b.jpg");
    expect(document.querySelector("a[target=_blank]")).toBeNull();
  });

  it("the side-panel preview asks to open larger instead of linking out", async () => {
    const open = vi.fn();
    render(<PreviewMedia id="a" video={false} onOpen={open} />);
    await userEvent.click(screen.getByRole("button", { name: "Open larger" }));
    expect(open).toHaveBeenCalled();
    expect(document.querySelector("a")).toBeNull();
  });
});
