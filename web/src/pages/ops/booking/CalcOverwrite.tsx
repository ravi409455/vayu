/** Ops type over a Calculation whose question allows it, and go back to the worked-out value.
 *  [send] keeps the typed value (null: back to calculated) where its form keeps overwrites: the
 *  inspection's overrides, or the Review's; the server then stores it as the answer. */
import { useState } from "react";
import type { FormField } from "../../../api/types";
import { useToast } from "../../../ui/kit";

export function CalcOverwrite({
  f,
  overwritten,
  send: keep,
  onSaved,
}: {
  f: FormField;
  overwritten: boolean;
  send: (value: number | null) => Promise<unknown>;
  onSaved: () => void;
}) {
  const { say, fail } = useToast();
  const [typing, setTyping] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send(value: number | null) {
    setBusy(true);
    try {
      await keep(value);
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
