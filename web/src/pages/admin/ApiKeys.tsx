import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import type { ApiKeyRow, FormSummary, KeyOp } from "../../api/types";
import { Confirm, Empty, Field, LoadError, Modal, PageHeader, Pill, useToast, when } from "../../ui/kit";
import { MoreMenu } from "../../ui/Menu";
import { keys } from "../../api/keys";

export const OPS: KeyOp[] = ["create", "read", "update", "delete"];
const OP_LABEL: Record<KeyOp, string> = { create: "Create", read: "Read", update: "Update", delete: "Delete" };
/** The user list: a permission row like a form's (only Read has an API today). */
export const USERS = "__users";

/** One permission row: a form (or the user list) and what the key may do with it. */
type Perm = { target: string; ops: KeyOp[] };
type Edit = { id?: string; name: string; perms: Perm[] };
const NEW_KEY: Edit = { name: "", perms: [] };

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

/** The rows as the API's scope; rows with nothing ticked are left out. */
export function toScope(perms: Perm[]): ApiKeyRow["scope"] {
  const forms: Record<string, KeyOp[]> = {};
  let users: KeyOp[] | undefined;
  for (const p of perms) {
    if (p.ops.length === 0 || !p.target) continue;
    if (p.target === USERS) users = p.ops;
    else forms[p.target] = p.ops;
  }
  return { forms, ...(users ? { users } : {}) };
}

function fromScope(scope: ApiKeyRow["scope"]): Perm[] {
  return [
    ...Object.entries(scope.forms ?? {}).map(([target, ops]) => ({ target, ops })),
    ...(scope.users?.length ? [{ target: USERS, ops: scope.users }] : []),
  ];
}

export function ApiKeys() {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const apiKeys = useList<ApiKeyRow>(keys.apiKeys(), "api-keys");
  const forms = useList<FormSummary>(keys.forms(), "forms");
  // every form, the Check-in and Wrap-up ones too, and the user list
  const targets = [...(forms.data ?? []).map((f) => ({ key: f.key, name: f.name })), { key: USERS, name: "Users" }];
  const name = (key: string) => targets.find((t) => t.key === key)?.name ?? key;
  const [edit, setEdit] = useState<Edit | null>(null);
  const free = edit ? targets.find((t) => !edit.perms.some((p) => p.target === t.key)) : undefined;
  const [shown, setShown] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null);
  const save = useMutation({
    mutationFn: (e: NonNullable<typeof edit>) => {
      const body = { name: e.name, scope: toScope(e.perms) };
      return e.id ? api<ApiKeyRow>(`api-keys/${e.id}`, { method: "PATCH", body }) : api<ApiKeyRow>("api-keys", { body });
    },
    onSuccess: (r) => {
      setEdit(null);
      if (r.key) setShown(r.key);
      else say("Saved.");
      void refresh(keys.apiKeys());
    },
    onError: fail,
  });
  const revoke = useMutation({
    mutationFn: (k: ApiKeyRow) => api(`api-keys/${k.id}/revoke`, { body: {} }),
    onSuccess: () => {
      say("Revoked. It stopped working immediately.");
      void refresh(keys.apiKeys());
    },
    onError: fail,
  });
  return (
    <>
      <PageHeader
        title="API keys"
        subtitle={
          <>
            Let another system work with Vayu's forms: each key gets, per form, Create, Read, Update or Delete. API docs:{" "}
            <a href="/api/v1/docs" target="_blank" rel="noreferrer">
              /api/v1/docs
            </a>
          </>
        }
      >
        <button className="primary" onClick={() => setEdit(NEW_KEY)}>
          New key
        </button>
      </PageHeader>
      {apiKeys.isError && <LoadError error={apiKeys.error} what="API keys" onRetry={apiKeys.refetch} />}
      {apiKeys.data && apiKeys.data.length === 0 ? (
        <Empty
          title="No API keys yet"
          action={
            <button className="primary" onClick={() => setEdit(NEW_KEY)}>
              New key
            </button>
          }
        >
          A key lets another system read and write bookings.
        </Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Key starts with</th>
              <th>Permissions</th>
              <th>Last used</th>
              <th>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(apiKeys.data ?? []).map((k) => (
              <tr key={k.id}>
                <td>
                  {k.name} {k.revoked_at && <Pill tone="bad">Revoked</Pill>}
                </td>
                <td className="mono">vk_{k.prefix}_…</td>
                <td>
                  <div className="chip-row">
                    {fromScope(k.scope).map((p) => (
                      <span key={p.target} className="chip">
                        <strong>{name(p.target)}</strong> · {p.ops.map((o) => OP_LABEL[o]).join(", ")}
                      </span>
                    ))}
                  </div>
                </td>
                <td>{when(k.last_used_at) || "never"}</td>
                <td style={{ textAlign: "right" }}>
                  {!k.revoked_at && (
                    <MoreMenu
                      label={`Actions for ${k.name}`}
                      items={[
                        {
                          label: "Edit",
                          onClick: () => setEdit({ id: k.id, name: k.name, perms: fromScope(k.scope) }),
                        },
                        { label: "Revoke…", danger: true, onClick: () => setRevoking(k) },
                      ]}
                    />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {revoking && (
        <Confirm
          title={`Revoke ${revoking.name}?`}
          danger
          confirmLabel="Revoke key"
          busy={revoke.isPending}
          onCancel={() => setRevoking(null)}
          onConfirm={() => revoke.mutate(revoking, { onSettled: () => setRevoking(null) })}
        >
          <p>It stops working immediately. This cannot be undone.</p>
        </Confirm>
      )}
      {edit && (
        <Modal
          title={edit.id ? "Edit API key" : "New API key"}
          onClose={() => setEdit(null)}
          actions={
            <>
              <button onClick={() => setEdit(null)}>Cancel</button>
              <button
                className="primary"
                onClick={() => save.mutate(edit)}
                disabled={save.isPending || !edit.name.trim() || edit.perms.every((p) => p.ops.length === 0)}
              >
                Save
              </button>
            </>
          }
        >
          <Field label="Name">
            <input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
          </Field>
          <h3>Permissions</h3>
          {edit.perms.length === 0 && <p className="muted small">No permissions yet: the key can do nothing.</p>}
          {edit.perms.map((p, i) => {
            const taken = new Set(edit.perms.filter((_, j) => j !== i).map((x) => x.target));
            const set = (next: Perm) => setEdit({ ...edit, perms: edit.perms.map((x, j) => (j === i ? next : x)) });
            return (
              <div key={i} className="perm-row">
                <select aria-label={`Form ${i + 1}`} value={p.target} onChange={(e) => set({ ...p, target: e.target.value })}>
                  {targets.map((t) => (
                    <option key={t.key} value={t.key} disabled={taken.has(t.key)}>
                      {t.name}
                    </option>
                  ))}
                </select>
                <div className="chip-row" role="group" aria-label={`What the key may do with ${name(p.target)}`}>
                  {OPS.map((o) => (
                    <button
                      key={o}
                      type="button"
                      className="chip-toggle"
                      aria-pressed={p.ops.includes(o)}
                      disabled={o === "read" && p.ops.some((x) => x !== "read")}
                      onClick={() => set({ ...p, ops: toggleOp(p.ops, o) })}
                    >
                      {OP_LABEL[o]}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  aria-label={`Remove ${name(p.target)}`}
                  onClick={() => setEdit({ ...edit, perms: edit.perms.filter((_, j) => j !== i) })}
                >
                  ×
                </button>
              </div>
            );
          })}
          {free && (
            <button
              type="button"
              className="add-row"
              onClick={() => setEdit({ ...edit, perms: [...edit.perms, { target: free.key, ops: ["read"] }] })}
            >
              + Add permission
            </button>
          )}
          <p className="muted small">
            Create, Update and Delete include Read. Update on Booking also allows assign, cancel, reschedule and change type. The user list
            has only a Read API for now.
          </p>
        </Modal>
      )}
      {shown && (
        <Modal title="Your new API key" onClose={() => setShown(null)}>
          <p>Copy it now. It is shown only once and cannot be recovered.</p>
          <pre className="mono card" data-testid="api-key">
            {shown}
          </pre>
        </Modal>
      )}
    </>
  );
}
