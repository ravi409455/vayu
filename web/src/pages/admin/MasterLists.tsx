import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { fetchAll, useList, useRefresh } from "../../api/hooks";
import type { MasterList, MasterListItem } from "../../api/types";
import { useAuth } from "../../auth";
import { Check, Confirm, Empty, LoadError, PageHeader, Pill, useToast } from "../../ui/kit";
import { slugKey } from "../../lib/fieldTypes";
import { keys } from "../../api/keys";

export function MasterLists() {
  const { can } = useAuth();
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const lists = useList<MasterList>(keys.masterLists(), "master-lists");
  const [open, setOpen] = useState<MasterList | null>(null);
  const [item, setItem] = useState({ key: "", label: "", keyTouched: false });
  const manage = can("master_lists.manage");
  const [fresh, setFresh] = useState<{ name: string; key: string; keyTouched: boolean } | null>(null);
  const create = useMutation({
    mutationFn: () => api<MasterList>("master-lists", { body: { key: fresh!.key, name: fresh!.name } }),
    onSuccess: (made) => {
      setFresh(null);
      setOpen(made);
      say("List made.");
      void refresh(keys.masterLists());
    },
    onError: fail,
  });
  const items = useQuery({
    queryKey: keys.listItems((open ?? lists.data?.[0])?.key, true),
    enabled: !!(open ?? lists.data?.[0]),
    queryFn: ({ signal }) =>
      fetchAll<MasterListItem>(`master-lists/${(open ?? lists.data![0])!.key}/items`, { include_archived: 1 }, signal),
  });
  const add = useMutation({
    mutationFn: () => api(`master-lists/${(open ?? lists.data![0])!.key}/items`, { body: { key: item.key, label: item.label } }),
    onSuccess: () => {
      setItem({ key: "", label: "", keyTouched: false });
      say("Added.");
      void refresh(keys.listItems());
    },
    onError: fail,
  });
  const patch = useMutation({
    mutationFn: (v: { id: number; body: Record<string, unknown> }) => api(`master-list-items/${v.id}`, { method: "PATCH", body: v.body }),
    onSuccess: () => {
      say("Saved.");
      void refresh(keys.listItems());
    },
    onError: fail,
  });
  const typed = useMutation({
    mutationFn: (v: { key: string; allow_typed: boolean }) =>
      api(`master-lists/${v.key}`, { method: "PATCH", body: { allow_typed: v.allow_typed } }),
    onSuccess: () => {
      say("Saved.");
      void refresh(keys.masterLists());
    },
    onError: fail,
  });
  const [doomed, setDoomed] = useState<MasterList | null>(null);
  const remove = useMutation({
    mutationFn: () => api(`master-lists/${doomed!.key}`, { method: "DELETE" }),
    onSuccess: () => {
      setDoomed(null);
      setOpen(null);
      say("List deleted.");
      void refresh(keys.masterLists());
    },
    // the server says which fields still use it
    onError: (e) => {
      setDoomed(null);
      fail(e);
    },
  });
  // the fresh row (allow_typed changes), not the one remembered when it was opened
  const current = (lists.data ?? []).find((l) => l.key === open?.key) ?? (lists.data ?? [])[0] ?? null;
  return (
    <>
      <PageHeader title="Master lists" subtitle="The choices dropdowns offer: cities, car models, reasons…">
        {manage && (
          <button className="primary" onClick={() => setFresh({ name: "", key: "", keyTouched: false })}>
            New list
          </button>
        )}
      </PageHeader>
      {fresh && (
        <form
          className="card add-item new-list"
          aria-label="New list"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <input
            aria-label="List name"
            placeholder="List name, e.g. Paint shade"
            autoFocus
            value={fresh.name}
            onChange={(e) => setFresh({ ...fresh, name: e.target.value, key: fresh.keyTouched ? fresh.key : slugKey(e.target.value) })}
          />
          <input
            aria-label="List key"
            placeholder="key"
            className="mono"
            value={fresh.key}
            onChange={(e) => setFresh({ ...fresh, key: e.target.value, keyTouched: true })}
          />
          <button className="primary sm" type="submit" disabled={!fresh.name.trim() || !fresh.key || create.isPending}>
            Create list
          </button>
          <button className="sm" type="button" onClick={() => setFresh(null)}>
            Cancel
          </button>
        </form>
      )}
      {lists.isError && <LoadError error={lists.error} what="master lists" onRetry={lists.refetch} />}
      <div className="split-view">
        <nav className="card list-nav" aria-label="Lists">
          {(
            [
              ["System lists", (lists.data ?? []).filter((l) => l.system)],
              ["Your lists", (lists.data ?? []).filter((l) => !l.system)],
            ] as const
          ).map(([title, group]) => (
            <div key={title} role="group" aria-label={title}>
              <h2 className="list-group">{title}</h2>
              {group.map((l) => (
                <button
                  key={l.id}
                  className={`tree-item${current?.id === l.id ? " on" : ""}`}
                  aria-current={current?.id === l.id}
                  onClick={() => setOpen(l)}
                >
                  <span className="grow">{l.name}</span>
                </button>
              ))}
              {lists.data && group.length === 0 && <p className="muted small list-none">None yet.</p>}
            </div>
          ))}
        </nav>
        {current && (
          <section className="table-card" aria-label={current.name}>
            <h2 className="table-title">
              {current.name} <span className="muted small mono">{current.key}</span> {current.system && <Pill>System</Pill>}
            </h2>
            {current.system && (
              <p className="muted small list-note">
                The app itself uses this list: {current.used_for} You can change its items, not remove the list.
              </p>
            )}
            <table className="rows">
              <thead>
                <tr>
                  <th>Label</th>
                  <th>Key</th>
                  <th>Status</th>
                  <th>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {(items.data ?? []).map((i) => (
                  <tr key={i.id} className={i.archived ? "muted" : ""}>
                    <td>
                      {manage ? (
                        <input
                          aria-label={`Label of ${i.key}`}
                          defaultValue={i.label}
                          onBlur={(e) => e.target.value !== i.label && patch.mutate({ id: i.id, body: { label: e.target.value } })}
                        />
                      ) : (
                        i.label
                      )}
                    </td>
                    <td className="mono small">{i.key}</td>
                    <td>{i.archived ? <Pill tone="warn">Archived</Pill> : <Pill tone="ok">In use</Pill>}</td>
                    <td style={{ textAlign: "right" }}>
                      {manage && (
                        <button className="sm" onClick={() => patch.mutate({ id: i.id, body: { archived: !i.archived } })}>
                          {i.archived ? "Restore" : "Archive"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.data && items.data.length === 0 && <Empty>This list is empty.</Empty>}
            {manage && (
              <div className="table-foot add-item">
                <input
                  aria-label="Label"
                  placeholder="New item label"
                  value={item.label}
                  onChange={(e) => setItem({ ...item, label: e.target.value, key: item.keyTouched ? item.key : slugKey(e.target.value) })}
                />
                <input
                  aria-label="New key"
                  placeholder="key"
                  className="mono"
                  value={item.key}
                  onChange={(e) => setItem({ ...item, key: e.target.value, keyTouched: true })}
                />
                <button className="primary sm" disabled={!item.key || !item.label} onClick={() => add.mutate()}>
                  Add item
                </button>
              </div>
            )}
            {manage && (
              <div className="table-foot">
                <Check
                  label="Allow typed answers"
                  checked={current.allow_typed === true}
                  disabled={typed.isPending || !!current.typed_locked}
                  onChange={(e) => typed.mutate({ key: current.key, allow_typed: e.target.checked })}
                  tip="Experts can type an answer that is not in this list. Every field that uses this list follows it."
                />
                {current.typed_locked && <span className="muted small">{current.typed_locked}</span>}
                {!current.system && (
                  <button className="sm danger" style={{ marginLeft: "auto" }} onClick={() => setDoomed(current)}>
                    Delete list
                  </button>
                )}
              </div>
            )}
          </section>
        )}
      </div>
      {doomed && (
        <Confirm
          title={`Delete the list "${doomed.name}"?`}
          confirmLabel="Delete list"
          danger
          busy={remove.isPending}
          onCancel={() => setDoomed(null)}
          onConfirm={() => remove.mutate()}
        >
          The list and its items are removed for good. It is refused while any form field or library item still uses the list.
        </Confirm>
      )}
    </>
  );
}
