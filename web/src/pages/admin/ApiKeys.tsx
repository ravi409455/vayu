import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import type { ApiKeyRow, FormSummary } from "../../api/types";
import { Confirm, Empty, Field, LoadError, Modal, PageHeader, Pill, useToast, when } from "../../ui/kit";
import { MoreMenu } from "../../ui/Menu";
import { keys } from "../../api/keys";
import { OPS, OP_LABEL, USERS, allowedOps, fitOps, fromScope, toScope, toggleOp, type Perm } from "../../lib/apiKeyPerms";

type Edit = { id?: string; name: string; perms: Perm[]; had: string[] };
const NEW_KEY: Edit = { name: "", perms: [], had: [] };

export function ApiKeys() {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const apiKeys = useList<ApiKeyRow>(keys.apiKeys(), "api-keys");
  const forms = useList<FormSummary>(keys.forms(), "forms");
  const all = forms.data ?? [];
  const name = (key: string) => (key === USERS ? "Users" : (all.find((f) => f.key === key)?.name ?? key));
  const kind = (key: string) => (key === USERS ? USERS : all.find((f) => f.key === key)?.type);
  const [edit, setEdit] = useState<Edit | null>(null);
  // every active form (the Check-in and Wrap-up ones too), a switched-off one the key already
  // has (so the row shows the truth and can be removed), and the user list
  const targets = [
    ...all
      .filter((f) => f.is_active || edit?.had.includes(f.key))
      .map((f) => ({ key: f.key, name: f.is_active ? f.name : `${f.name} (switched off)` })),
    { key: USERS, name: "Users" },
  ];
  const free = edit && forms.data ? targets.find((t) => !edit.perms.some((p) => p.target === t.key)) : undefined;
  const nextId = useRef(1000);
  const addRef = useRef<HTMLButtonElement>(null);
  const empty = edit?.perms.some((p) => p.ops.length === 0) ?? false;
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
      {apiKeys.isPending ? (
        <p className="muted">Loading…</p>
      ) : apiKeys.isError ? null : apiKeys.data.length === 0 ? (
        <Empty
          title="No API keys yet"
          action={
            <button className="primary" onClick={() => setEdit(NEW_KEY)}>
              New key
            </button>
          }
        >
          A key lets another system work with Vayu's forms: per form, Create, Read, Update or Delete.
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
            {apiKeys.data.map((k) => (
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
                    {fromScope(k.scope).length === 0 && <span className="muted">None</span>}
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
                          onClick: () =>
                            setEdit({ id: k.id, name: k.name, perms: fromScope(k.scope), had: Object.keys(k.scope.forms ?? {}) }),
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
                disabled={save.isPending || !edit.name.trim() || edit.perms.length === 0 || empty}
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
          {forms.isError && <LoadError error={forms.error} what="forms" onRetry={forms.refetch} />}
          {edit.perms.length === 0 && <p className="muted small">Add at least one permission to save.</p>}
          {empty && <p className="error">A permission with nothing ticked: tick Read at least, or remove it.</p>}
          {edit.perms.map((p, i) => {
            const taken = new Set(edit.perms.filter((x) => x.id !== p.id).map((x) => x.target));
            const set = (next: Perm) => setEdit({ ...edit, perms: edit.perms.map((x) => (x.id === p.id ? next : x)) });
            const allowed = allowedOps(kind(p.target));
            const remove = () => {
              const rest = edit.perms.filter((x) => x.id !== p.id);
              setEdit({ ...edit, perms: rest });
              // focus stays in the list: the next row's form, else "+ Add permission"
              const next = rest[i]?.id;
              setTimeout(() => (next === undefined ? addRef.current : document.getElementById(`perm-${next}`))?.focus());
            };
            return (
              <div key={p.id} className="perm-row">
                <select
                  id={`perm-${p.id}`}
                  aria-label={`Form ${i + 1}`}
                  value={p.target}
                  onChange={(e) => set({ ...p, target: e.target.value, ops: fitOps(p.ops, allowedOps(kind(e.target.value))) })}
                >
                  {targets.map((t) => (
                    <option key={t.key} value={t.key} disabled={taken.has(t.key)}>
                      {t.name}
                    </option>
                  ))}
                </select>
                <div className="chip-row" role="group" aria-label={`What the key may do with ${name(p.target)}`}>
                  {OPS.filter((o) => allowed.includes(o)).map((o) => {
                    const locked = o === "read" && p.ops.some((x) => x !== "read");
                    return (
                      <button
                        key={o}
                        type="button"
                        className="chip-toggle"
                        aria-pressed={p.ops.includes(o)}
                        aria-disabled={locked || undefined}
                        title={locked ? "Included with Create, Update and Delete" : undefined}
                        onClick={() => !locked && set({ ...p, ops: toggleOp(p.ops, o) })}
                      >
                        {OP_LABEL[o]}
                      </button>
                    );
                  })}
                </div>
                <button type="button" aria-label={`Remove ${name(p.target)}`} onClick={remove}>
                  ×
                </button>
              </div>
            );
          })}
          {free && (
            <button
              ref={addRef}
              type="button"
              className="add-row perm-add"
              onClick={() => setEdit({ ...edit, perms: [...edit.perms, { id: nextId.current++, target: free.key, ops: ["read"] }] })}
            >
              + Add permission
            </button>
          )}
          <p className="muted small">
            Create, Update and Delete include Read. Each form offers only what it has an API for (Delete: Booking and booking-free forms).
            Update on Booking also allows assign, cancel, reschedule and change type.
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
