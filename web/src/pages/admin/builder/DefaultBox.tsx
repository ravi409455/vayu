/** A question's default, in the form editor: either a set answer, typed with the question's own
 *  input (Yes/No buttons, a ₹ box, a date picker, its list…), or worked out from other answers by
 *  a formula. Both are stored as a formula ("TRUE", "200", "\"petrol\"", "NOT({timing.late})"). */
import { useState } from "react";
import type { FormField } from "../../../api/types";
import { INPUTS } from "../../../ui/FieldInputs";
import { FormulaError, parse, type Tree } from "../../../rules/formula";
import type { Question } from "../../../lib/formulaText";
import { FormulaBox } from "./FormulaBox";

type Literal = boolean | number | string;

/** The answer a formula that is only one value holds; undefined for anything worked out. */
export function literalOf(stored: string): Literal | undefined {
  if (!stored.trim()) return undefined;
  let t: Tree;
  try {
    t = parse(stored);
  } catch (e) {
    if (e instanceof FormulaError) return undefined;
    throw e;
  }
  if ("bool" in t) return t.bool;
  if ("num" in t) return t.num;
  if ("text" in t) return t.text;
  if ("op" in t && t.op === "neg" && "num" in t.args[0]!) return -t.args[0].num;
  return undefined;
}

/** A set answer as the formula stored; "" for no default. */
export function formulaOf(v: unknown): string {
  if (typeof v === "boolean") return v ? "TRUE" : "FALSE";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "";
  if (Array.isArray(v)) return formulaOf(v[0]); // ponytail: one option as a multi-choice default; a list when asked
  if (typeof v === "string" && v !== "") return `"${v.replaceAll('"', '""')}"`;
  return "";
}

export function DefaultBox({
  field,
  value,
  onChange,
  qs,
}: {
  /** the question as being edited (its type and settings: options, list, role…) */
  field: FormField;
  value: string;
  onChange: (stored: string) => void;
  qs: Question[];
}) {
  const set = literalOf(value);
  // follows what is stored (it can arrive a render after the question changes) until Admin picks
  const [picked, setPicked] = useState<"set" | "formula" | null>(null);
  const mode = picked ?? (value.trim() && set === undefined ? "formula" : "set");
  // the question's own input, without its label, rules or required mark
  const f: FormField = {
    ...field,
    type: field.type === "multi_choice" ? "single_choice" : field.type,
    label: "Default answer",
    helper_text: "",
    config: { ...field.config, auto: false, allow_typed: false },
  };
  return (
    <div className="field default-box">
      <span className="label-row">Default answer (optional)</span>
      <div className="seg" role="radiogroup" aria-label="How the default is given">
        {(
          [
            ["set", "Set answer"],
            ["formula", "Worked out"],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            role="radio"
            aria-checked={mode === k}
            onClick={() => {
              if (mode === k) return;
              setPicked(k);
              onChange(""); // a set answer and a formula don't carry over into each other
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {mode === "set" ? (
        <>
          {(INPUTS[f.type] ?? INPUTS.short_text!)({
            f,
            value: set ?? null,
            str: typeof set === "boolean" || set === undefined ? "" : set,
            derived: undefined,
            readOnly: false,
            onChange: (v) => onChange(formulaOf(v)),
            p: { kind: "booking", tree: { pages: [], checks: [] }, values: {}, onChange: () => {}, preview: true },
            common: { disabled: false, "aria-label": "Default answer" },
          })}
          <span className="help">
            A new form opens with this answer already filled in. People can change it before they save.
            {value && (
              <>
                {" "}
                <button type="button" className="link" onClick={() => onChange("")}>
                  Clear
                </button>
              </>
            )}
          </span>
        </>
      ) : (
        <FormulaBox
          label="Formula"
          help="Worked out from other answers when the form opens. Type { to pick a question; the ⓘ shows what a formula can do. People can change the answer before they save."
          value={value}
          onChange={(text) => {
            setPicked("formula"); // a formula typed as one value ("5") stays a formula while typed
            onChange(text);
          }}
          qs={qs}
        />
      )}
    </div>
  );
}
