import { describe, expect, it } from "vitest";
import { USERS, toScope, toggleOp } from "./ApiKeys";

describe("API key permissions", () => {
  it("any write brings Read with it, in a fixed order", () => {
    expect(toggleOp([], "delete")).toEqual(["read", "delete"]);
    expect(toggleOp(["read", "delete"], "create")).toEqual(["create", "read", "delete"]);
  });
  it("Read stays while a write is ticked; it goes once the writes are off", () => {
    expect(toggleOp(["read", "update"], "read")).toEqual(["read", "update"]);
    expect(toggleOp(["read", "update"], "update")).toEqual(["read"]);
    expect(toggleOp(["read"], "read")).toEqual([]);
  });
  it("rows become the API's scope; empty rows are left out", () => {
    expect(
      toScope([
        { target: "booking", ops: ["read", "update"] },
        { target: "pdi", ops: [] },
        { target: USERS, ops: ["read"] },
      ]),
    ).toEqual({ forms: { booking: ["read", "update"] }, users: ["read"] });
  });
});
