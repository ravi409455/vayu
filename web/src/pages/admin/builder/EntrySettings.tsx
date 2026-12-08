import { useState } from "react";
import { api } from "../../../api/client";
import type { EntryAction, FormSummary } from "../../../api/types";
import { Field, useToast } from "../../../ui/kit";

const ACTIONS: [EntryAction, string][] = [
  ["fill", "Fill"],
  ["see", "See entries"],
  ["edit", "Edit"],
  ["archive", "Archive"],
  ["delete", "Delete"],
];

/** The Settings tab of a form filled on its own: entry IDs, list columns, On/Off, and what Ops may do. */
export function EntrySettings({
  form,
  questions,
  edit,
  onSaved,
}: {
  form: FormSummary;
  questions: { key: string; label: string }[];
  edit: boolean;
  onSaved: () => void;
}) {
  const { say, fail } = useToast();
  const [prefix, setPrefix] = useState(form.entry_prefix ?? "");
  const [busy, setBusy] = useState(false);
  const cols = form.entry_columns ?? [];
  const ops = form.entry_access?.ops ?? [];
  const send = async (path: string, body: Record<string, unknown>, done: string) => {
    setBusy(true);
    try {
      await api(path, { method: "PATCH", body });
      say(done);
      onSaved();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const settings = (body: Record<string, unknown>) => send(`forms/${form.id}/entry-settings`, body, "Saved.");
  const flip = <T,>(list: T[], x: T) => (list.includes(x) ? list.filter((y) => y !== x) : [...list, x]);
  return (
    <div className="grid2" aria-label="Entry settings">
      <section className="card">
        <h2>Entries</h2>
        <Field label="Entry ID prefix" help="Entries are numbered like SH0001 when submitted. It can't change once there are entries.">
          <div className="bar" style={{ margin: 0 }}>
            <input
              aria-label="Entry ID prefix"
              className="mono"
              style={{ width: 100 }}
              maxLength={4}
              disabled={!edit}
              value={prefix}
              onChange={(e) => setPrefix(e.target.value.toUpperCase().replace(/[^A-Z]/g, ""))}
            />
            {prefix !== (form.entry_prefix ?? "") && (
              <button disabled={busy || prefix.length < 2} onClick={() => void settings({ entry_prefix: prefix })}>
                Save
              </button>
            )}
          </div>
        </Field>
        <Field label="Columns in the entries list" help="Entry ID, Filled by and Submitted always show.">
          <div className="chip-row" role="group" aria-label="Columns">
            {questions.map((q) => (
              <label key={q.key} className="check">
                <input
                  type="checkbox"
                  disabled={!edit || busy}
                  checked={cols.includes(q.key)}
                  onChange={() => void settings({ entry_columns: flip(cols, q.key) })}
                />{" "}
                {q.label}
              </label>
            ))}
          </div>
        </Field>
        <Field label="Form is">
          <div className="seg" role="group" aria-label="Form is">
            {(
              [
                [true, "On"],
                [false, "Off (read-only)"],
              ] as const
            ).map(([on, l]) => (
              <button
                key={l}
                type="button"
                disabled={!edit || busy}
                aria-pressed={form.is_active === on}
                onClick={() => void send(`forms/${form.id}`, { is_active: on }, on ? "Switched on." : "Switched off.")}
              >
                {l}
              </button>
            ))}
          </div>
        </Field>
      </section>
      <section className="card">
        <h2>Who can do what</h2>
        <table className="rows" aria-label="Who can do what">
          <thead>
            <tr>
              <th />
              {ACTIONS.map(([, l]) => (
                <th key={l}>{l}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Admin</td>
              {ACTIONS.map(([a]) => (
                <td key={a}>
                  <input type="checkbox" checked disabled aria-label={`Admin: ${a}`} />
                </td>
              ))}
            </tr>
            <tr>
              <td>Ops</td>
              {ACTIONS.map(([a]) => (
                <td key={a}>
                  <input
                    type="checkbox"
                    aria-label={`Ops: ${a}`}
                    disabled={!edit || busy}
                    checked={ops.includes(a)}
                    onChange={() => void settings({ entry_access: { ops: flip(ops, a) } })}
                  />
                </td>
              ))}
            </tr>
            <tr>
              <td className="muted">Experts</td>
              <td className="muted" colSpan={ACTIONS.length}>
                Never
              </td>
            </tr>
          </tbody>
        </table>
        <Field label="Ops see" help="Filling always lets Ops see their own entries. With “Only their own”, they change only those too.">
          <div className="seg" role="group" aria-label="Ops see">
            {(
              [
                ["all", "Everyone's entries"],
                ["own", "Only their own"],
              ] as const
            ).map(([k, l]) => (
              <button
                key={k}
                type="button"
                disabled={!edit || busy}
                aria-pressed={(form.ops_see ?? "all") === k}
                onClick={() => void settings({ ops_see: k })}
              >
                {l}
              </button>
            ))}
          </div>
        </Field>
      </section>
    </div>
  );
}
