/** A question's default, in the form editor: an answer typed with the question's own input (Yes/No
 *  buttons, a ₹ or number box, a date picker, its options or list, a person). A new form opens
 *  with it filled in; people keep it or change it (owner, 2026-12-03). */
import type { FormField } from "../../../api/types";
import { INPUTS } from "../../../ui/FieldInputs";

/** The input's value as the default stored; undefined for none. A date-time is India time. */
export function asDefault(type: string, v: unknown): unknown {
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) return undefined;
  if (type === "datetime" && typeof v === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(v)) return `${v}:00+05:30`;
  return v;
}

export function DefaultBox({ field, value, onChange }: { field: FormField; value: unknown; onChange: (v: unknown) => void }) {
  // the question's own input, without its label, rules or required mark; a set time, not "Now"
  const f: FormField = { ...field, label: "Default answer", helper_text: "", config: { ...field.config, auto: false } };
  const str = typeof value === "string" || typeof value === "number" ? value : "";
  return (
    <div className="field default-box">
      <span className="label-row">Default answer (optional)</span>
      {(INPUTS[f.type] ?? INPUTS.short_text!)({
        f,
        value: value ?? null,
        str,
        derived: undefined,
        readOnly: false,
        onChange: (v) => onChange(asDefault(f.type, v)),
        p: { kind: "booking", tree: { pages: [], checks: [] }, values: {}, onChange: () => {}, preview: true },
        common: { disabled: false, "aria-label": "Default answer" },
      })}
      <span className="help">
        A new form opens with this answer already filled in. People can keep it or change it.
        {value !== undefined && (
          <>
            {" "}
            <button type="button" className="link" onClick={() => onChange(undefined)}>
              Clear
            </button>
          </>
        )}
      </span>
    </div>
  );
}
