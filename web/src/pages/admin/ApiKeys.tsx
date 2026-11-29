import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import type { ApiKeyRow, FormSummary, KeyAction } from "../../api/types";
import { Confirm, Empty, Field, LoadError, Modal, PageHeader, Pill, useToast, when } from "../../ui/kit";
import { MoreMenu } from "../../ui/Menu";
import { keys } from "../../api/keys";

/** "a, b" -> ["a", "b"]; "*" -> ["*"] (every field, only when typed on purpose);
 *  empty means no access at all (fail closed). */
export function parseFields(s: string): string[] {
  const t = s.trim();
  if (t === "*") return ["*"];
  return t
    .split(",")
    .map((x) => x.trim())
    .filter((x) => x && x !== "*");
}

export const KEY_ACTIONS: { key: KeyAction; label: string }[] = [
  { key: "assign", label: "Assign and reassign experts" },
  { key: "cancel", label: "Cancel bookings" },
  { key: "reschedule", label: "Reschedule bookings" },
  { key: "change_type", label: "Change the inspection type" },
];
type Edit = {
  id?: string;
  name: string;
  allow_delete: boolean;
  allowed_actions: KeyAction[];
  scope: Record<string, string>;
  users: boolean;
};
const NEW_KEY: Edit = { name: "", allow_delete: false, allowed_actions: [], scope: {}, users: false };

export function ApiKeys() {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const apiKeys = useList<ApiKeyRow>(keys.apiKeys(), "api-keys");
  const forms = useList<FormSummary>(keys.forms(), "forms");
  const eligible = forms.data ?? []; // every form, the Check-in and Wrap-up ones too
  const [edit, setEdit] = useState<Edit | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null);
  const save = useMutation({
    mutationFn: (e: NonNullable<typeof edit>) => {
      const forms: Record<string, string[]> = {};
      for (const [k, v] of Object.entries(e.scope)) {
        const fields = parseFields(v);
        if (fields.length > 0) forms[k] = fields; // no fields listed = the form is left out
      }
      const body = {
        name: e.name,
        allow_delete: e.allow_delete,
        allowed_actions: e.allowed_actions,
        scope: { forms, ...(e.users ? { users: true } : {}) },
      };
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
            Let another system read and write bookings. API docs:{" "}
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
              <th>Can access</th>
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
                  {k.name} {k.revoked_at && <Pill tone="bad">Revoked</Pill>} {k.allow_delete && <Pill tone="warn">Can delete</Pill>}{" "}
                  {(k.allowed_actions ?? []).map((a) => (
                    <Pill key={a}>{KEY_ACTIONS.find((x) => x.key === a)?.label ?? a}</Pill>
                  ))}
                </td>
                <td className="mono">vk_{k.prefix}_…</td>
                <td className="small">
                  {[
                    ...Object.entries(k.scope.forms).map(([f, v]) => `${f}: ${v.join(", ")}`),
                    ...(k.scope.users ? ["user list"] : []),
                  ].join(" · ")}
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
                            setEdit({
                              id: k.id,
                              name: k.name,
                              allow_delete: k.allow_delete,
                              allowed_actions: k.allowed_actions ?? [],
                              scope: Object.fromEntries(Object.entries(k.scope.forms).map(([f, v]) => [f, v.join(", ")])),
                              users: k.scope.users === true,
                            }),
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
                disabled={
                  save.isPending || !edit.name || (!edit.users && Object.values(edit.scope).every((v) => parseFields(v).length === 0))
                }
              >
                Save
              </button>
            </>
          }
        >
          <Field label="Name">
            <input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
          </Field>
          <h3>Forms and fields</h3>
          <p className="muted small">
            Type <code>*</code> for every field, or field keys separated by commas. Leave empty for no access.
          </p>
          {eligible.map((f) => (
            <Field key={f.id} label={`${f.name} (${f.key})`}>
              <input
                aria-label={`Fields of ${f.key}`}
                placeholder="no access (type * for every field)"
                value={edit.scope[f.key] ?? ""}
                onChange={(e) => setEdit({ ...edit, scope: { ...edit.scope, [f.key]: e.target.value } })}
              />
            </Field>
          ))}
          <label className="check">
            <input type="checkbox" checked={edit.users} onChange={(e) => setEdit({ ...edit, users: e.target.checked })} /> Can read the user
            list (names, roles, phones, and experts' home and travel rate)
          </label>
          <label className="check">
            <input type="checkbox" checked={edit.allow_delete} onChange={(e) => setEdit({ ...edit, allow_delete: e.target.checked })} />{" "}
            Allow deleting bookings (audited)
          </label>
          <h3>Booking actions</h3>
          <p className="muted small">Off unless turned on here. Give each key only what its system needs.</p>
          {KEY_ACTIONS.map((a) => (
            <label key={a.key} className="check">
              <input
                type="checkbox"
                checked={edit.allowed_actions.includes(a.key)}
                onChange={(e) =>
                  setEdit({
                    ...edit,
                    allowed_actions: e.target.checked ? [...edit.allowed_actions, a.key] : edit.allowed_actions.filter((x) => x !== a.key),
                  })
                }
              />{" "}
              {a.label}
            </label>
          ))}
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
