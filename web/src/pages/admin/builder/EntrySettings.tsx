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

/** The Settings tab of a form filled on its own: entry IDs, On/Off, Clone, and what Ops may do (each
 *  person picks their own list columns on the entries page). The booking form's has only Clone. */
export function EntrySettings({ form, edit, onSaved }: { form: FormSummary; edit: boolean; onSaved: () => void }) {
  const { say, fail } = useToast();
  const [prefix, setPrefix] = useState(form.entry_prefix ?? "");
  const [busy, setBusy] = useState(false);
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
  const clone = (
    <Field
      label="Allow Clone"
      help={
        form.type === "booking"
          ? "People who can make new bookings see Clone on a booking: a new booking with the same answers, saved only when they create it."
          : "People who can fill this form see Clone on a submitted entry: a new entry with the same answers (no photos or files), saved only when they submit."
      }
    >
      <div className="seg" role="group" aria-label="Allow Clone">
        {(
          [
            [true, "On"],
            [false, "Off"],
          ] as const
        ).map(([on, l]) => (
          <button
            key={l}
            type="button"
            disabled={!edit || busy}
            aria-pressed={form.allow_clone === on}
            onClick={() => void send(`forms/${form.id}`, { allow_clone: on }, on ? "Clone on." : "Clone off.")}
          >
            {l}
          </button>
        ))}
      </div>
    </Field>
  );
  if (form.type === "booking")
    return (
      <section className="card" aria-label="Booking settings" style={{ maxWidth: 640 }}>
        {clone}
      </section>
    );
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
        {clone}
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
