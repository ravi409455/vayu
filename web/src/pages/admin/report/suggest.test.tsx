import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { previewWords } from "../PdfDesigner";
import { ENTRY_SYS, RichText, SysValues, suggestions } from "./RichText";

// jsdom has no layout: where the cursor is (real browsers measure it)
Range.prototype.getBoundingClientRect = () => new DOMRect();

const CHOICES = [
  { value: "entry.customer_name", label: "Customer name" },
  { value: "entry.amount", label: "Amount" },
];

describe("values after {{ (owner, 2026-12-08)", () => {
  it("narrows by name or label, the report's own first", () => {
    expect(suggestions(ENTRY_SYS, CHOICES, "cust").map((c) => c.value)).toEqual(["entry.customer_name"]);
    expect(suggestions(ENTRY_SYS, CHOICES, "")[0]!.value).toBe("sys.entry_id");
    expect(suggestions(ENTRY_SYS, CHOICES, "").length).toBeLessThanOrEqual(8);
  });

  it("typing {{ opens the list at the cursor and Enter puts the value in", async () => {
    const onChange = vi.fn();
    render(
      <SysValues.Provider value={ENTRY_SYS}>
        <RichText value="" onChange={onChange} choices={CHOICES} label="Text" />
      </SysValues.Provider>,
    );
    const box = screen.getByRole("textbox", { name: "Text" });
    await userEvent.click(box);
    await userEvent.keyboard("Paid {{{{amo"); // {{ is how userEvent types one {
    const list = within(screen.getByRole("listbox", { name: "Values" }));
    expect(list.getAllByRole("option")).toHaveLength(1);
    expect(list.getByRole("option", { name: /Amount/ })).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Enter}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(box.textContent).toBe("Paid {{ entry.amount }}");
    expect(onChange).toHaveBeenLastCalledWith(expect.stringContaining("{{ entry.amount }}"));
  });
});

describe("a template mistake in the preview", () => {
  it("is said in plain words, with where it is", () => {
    expect(previewWords("pages[0].parts[0].html: unexpected '<' (line 1).")).toBe(
      "The preview waits for a value to be finished (page 1, part 1): close it with }} or pick one from the list that opens after {{.",
    );
    expect(previewWords("pages[1].parts[2].html: unknown filter 'x'")).toBe(
      "The preview can't be drawn (page 2, part 3): unknown filter 'x'",
    );
  });
});
