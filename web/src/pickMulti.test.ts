import { describe, expect, it } from "vitest";
import { pickMulti } from "./ui/FieldInputs";

// "Clears the other answers" (owner 2026-12-08): Battery's "OK" can't sit with "Damaged"
const opts = [
  { key: "ok", label: "OK", alone: true as const },
  { key: "damaged", label: "Damaged" },
  { key: "leak", label: "Leaking" },
];

describe("pickMulti", () => {
  it("OK clears the rest, and another answer clears OK", () => {
    expect(pickMulti(opts, ["damaged", "leak"], ["damaged", "leak", "ok"])).toEqual(["ok"]);
    expect(pickMulti(opts, ["ok"], ["ok", "damaged"])).toEqual(["damaged"]);
    expect(pickMulti(opts, ["damaged"], ["damaged", "leak"])).toEqual(["damaged", "leak"]);
    expect(pickMulti(opts, ["ok"], [])).toEqual([]);
    expect(pickMulti(opts, ["ok"], ["ok", "Corroded"])).toEqual(["Corroded"]); // typed
  });

  it("several answers can each be 'Only this': each stands alone", () => {
    const two = [...opts, { key: "na", label: "Not Applicable", alone: true as const }];
    expect(pickMulti(two, ["ok"], ["ok", "na"])).toEqual(["na"]);
    expect(pickMulti(two, ["na"], ["na", "ok"])).toEqual(["ok"]);
  });
});
