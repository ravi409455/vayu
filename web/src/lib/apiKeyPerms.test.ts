import { describe, expect, it } from "vitest";
import { USERS, allowedOps, fitOps, fromScope, toScope, toggleOp } from "./apiKeyPerms";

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
  it("rows become the API's scope and back", () => {
    const scope = { forms: { booking: ["read", "update"] as const }, users: ["read"] as const };
    const rows = [
      { id: 1, target: "booking", ops: ["read", "update"] as ("read" | "update")[] },
      { id: 2, target: USERS, ops: ["read"] as "read"[] },
    ];
    expect(toScope(rows)).toEqual(scope);
    expect(fromScope({ forms: { booking: ["read", "update"] }, users: ["read"] }).map((p) => p.target)).toEqual(["booking", USERS]);
  });
  it("each form offers only what it has an API for; a moved row keeps what fits", () => {
    expect(allowedOps("custom")).toEqual(["read", "update"]);
    expect(allowedOps(USERS)).toEqual(["read"]);
    expect(fitOps(["create", "read", "delete"], allowedOps("custom"))).toEqual(["read"]);
    expect(fitOps(["read", "update"], allowedOps("entry"))).toEqual(["read", "update"]);
    expect(allowedOps("entry")).toEqual(["create", "read", "update", "delete"]);
  });
});
