import type { ApiKeyRow, FormType, KeyOp } from "../api/types";

export const OPS: KeyOp[] = ["create", "read", "update", "delete"];
export const OP_LABEL: Record<KeyOp, string> = { create: "Create", read: "Read", update: "Update", delete: "Delete" };
/** The user list: a permission row like a form's. */
export const USERS = "__users";
/** What each kind of form has an API for (as the server's ext_views.ALLOWED): any other
 *  permission would grant nothing, so it is not offered. */
const ALLOWED: Record<FormType | typeof USERS, KeyOp[]> = {
  booking: OPS,
  entry: ["create", "read", "update"],
  custom: ["read", "update"],
  review: ["read", "update"],
  start: ["read"],
  end: ["read"],
  [USERS]: ["read"],
};
export function allowedOps(kind: FormType | typeof USERS | undefined): KeyOp[] {
  return kind ? ALLOWED[kind] : ["read"];
}

/** One permission row: a form (or the user list) and what the key may do with it; id keeps
 *  each row's place (and focus) when another is removed. */
export type Perm = { id: number; target: string; ops: KeyOp[] };

/** Ticking an operation: any write brings Read with it; Read cannot be taken away while a write
 *  is ticked. The order is always Create, Read, Update, Delete. */
export function toggleOp(ops: KeyOp[], op: KeyOp): KeyOp[] {
  const has = new Set(ops);
  if (has.has(op)) {
    if (op === "read" && ops.some((o) => o !== "read")) return ops;
    has.delete(op);
  } else {
    has.add(op);
    if (op !== "read") has.add("read");
  }
  return OPS.filter((o) => has.has(o));
}

/** A row moved to another form keeps only what that form has (Read at least). */
export function fitOps(ops: KeyOp[], allowed: KeyOp[]): KeyOp[] {
  const kept = new Set(ops.filter((o) => allowed.includes(o)));
  kept.add("read");
  return OPS.filter((o) => kept.has(o));
}

/** The rows as the API's scope (Save is blocked while a row has nothing ticked). */
export function toScope(perms: Perm[]): ApiKeyRow["scope"] {
  const forms: Record<string, KeyOp[]> = {};
  let users: KeyOp[] | undefined;
  for (const p of perms) {
    if (p.target === USERS) users = p.ops;
    else forms[p.target] = p.ops;
  }
  return { forms, ...(users ? { users } : {}) };
}

export function fromScope(scope: ApiKeyRow["scope"]): Perm[] {
  return [
    ...Object.entries(scope.forms ?? {}).map(([target, ops]) => ({ target, ops })),
    ...(scope.users?.length ? [{ target: USERS, ops: scope.users }] : []),
  ].map((p, i) => ({ ...p, id: i }));
}
