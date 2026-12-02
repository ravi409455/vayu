/** Ops type over a Calculation whose question allows it, and go back to the worked-out value.
 *  The typed value is kept in the inspection's overrides (submissions.set_overrides); the server
 *  then stores it as the answer. */
import { useState } from "react";
import { api } from "../../../api/client";
import type { FormField, Inspection } from "../../../api/types";
import { useToast } from "../../../ui/kit";

export function CalcOverwrite({ f, part, insp, onSaved }: { f: FormField; part: string; insp: Inspection; onSaved: () => void }) {
  const { say, fail } = useToast();
  const [typing, setTyping] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const calc = (insp.overrides?.calc ?? {}) as Record<string, Record<string, number>>;
  const overwritten = calc[part]?.[f.key] !== undefined;

  async function send(value: number | null) {
    setBusy(true);
    try {
      await api(`inspections/${insp.id}/overrides`, {
        method: "PATCH",
        body: { calc: { [part]: { [f.key]: value } }, row_version: insp.row_version },
      });
      setTyping(null);
      say(value === null ? "Back to the calculated value." : "Saved.");
      onSaved();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  if (typing !== null)
    return (
      <span className="calc-overwrite">
        <input
          aria-label={`New value for ${f.label || f.key}`}
          inputMode="decimal"
          value={typing}
          placeholder={f.config.money ? "₹" : "Number"}
          onChange={(e) => setTyping(e.target.value)}
        />
        <button
          className="sm primary"
          disabled={busy || typing.trim() === "" || isNaN(Number(typing))}
          onClick={() => void send(Number(typing))}
        >
          Save
        </button>
        <button className="sm" disabled={busy} onClick={() => setTyping(null)}>
          Cancel
        </button>
      </span>
    );
  return (
    <span className="calc-overwrite">
      {overwritten && <span className="pill">Typed over by Ops</span>}
      <button className="link small" onClick={() => setTyping("")}>
        Type over
      </button>
      {overwritten && (
        <button className="link small" disabled={busy} onClick={() => void send(null)}>
          Back to calculated
        </button>
      )}
    </span>
  );
}
