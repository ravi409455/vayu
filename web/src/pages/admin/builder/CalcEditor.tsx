/** A Calculation's settings in the builder: the formula (type "{" to pick a question), a short
 *  help behind the i button, a try-it with example answers, places, money and Ops overwrite.
 *  docs/plan-review-and-calculation.md; agreed prototype docs/prototypes/ops-review.html. */
import { useMemo, useState } from "react";
import { Field } from "../../../ui/kit";
import type { FieldChoice } from "../../../ui/ConditionBuilder";
import { Choice, evaluate, parse, refs, type Value } from "../../../rules/formula";
import { questions, type Question } from "../../../lib/formulaText";
import { FormulaBox } from "./FormulaBox";
import { fmtCalc } from "../../../ui/Calc";

type Props = {
  cfg: Record<string, unknown>;
  setCfg: (p: Record<string, unknown>) => void;
  choices: FieldChoice[];
  /** the form's namespace: booking, start, end, inspection or review */
  own: string;
  fieldKey: string;
};

const NUMERIC = ["number", "currency", "calc"];

export function CalcEditor({ cfg, setCfg, choices, own, fieldKey }: Props) {
  const qs = useMemo(() => questions(choices, own, fieldKey), [choices, own, fieldKey]);
  const [tries, setTries] = useState<Record<string, string>>({});
  let tree = null;
  try {
    tree = parse(String(cfg.formula ?? ""));
  } catch {
    tree = null; // the box above says what is wrong
  }

  const used = tree ? refs(tree).map((r) => qs.find((q) => q.ref === r) ?? { ref: r, name: r, form: "", type: "" }) : [];
  // a "choose one" question is tried by picking one of its answers, as Ops will
  const optionsOf = (q: Question) => choices.find((c) => c.value === q.ref)?.options;
  const sample = (q: Question): Value => {
    const picked = optionsOf(q)?.find((o) => o.key === tries[q.ref]);
    if (optionsOf(q)) return picked ? new Choice(picked.key, picked.label) : null;
    const t = tries[q.ref] ?? (q.type === "yes_no" ? "Yes" : NUMERIC.includes(q.type) ? "100" : "");
    if (t.trim() === "") return null;
    if (q.type === "yes_no") return t === "Yes";
    return NUMERIC.includes(q.type) ? Number(t) : t;
  };
  const outcome = tree ? evaluate(tree, Object.fromEntries(used.map((q) => [q.ref, sample(q)])), Number(cfg.decimals ?? 0)) : null;

  return (
    <>
      <FormulaBox
        label="Formula"
        help="Type { to pick a question."
        value={String(cfg.formula ?? "")}
        onChange={(formula) => setCfg({ formula })}
        qs={qs}
      />
      {tree && (
        <Field label="Try it with example answers">
          <table className="try-table">
            <tbody>
              {used.map((q) => (
                <tr key={q.ref}>
                  <td>{q.name}</td>
                  <td>
                    {q.type === "yes_no" ? (
                      <select
                        aria-label={`Example: ${q.name}`}
                        value={tries[q.ref] ?? "Yes"}
                        onChange={(e) => setTries({ ...tries, [q.ref]: e.target.value })}
                      >
                        <option>Yes</option>
                        <option>No</option>
                      </select>
                    ) : optionsOf(q) ? (
                      <select
                        aria-label={`Example: ${q.name}`}
                        value={tries[q.ref] ?? ""}
                        onChange={(e) => setTries({ ...tries, [q.ref]: e.target.value })}
                      >
                        <option value="">Empty</option>
                        {optionsOf(q)!.map((o) => (
                          <option key={o.key} value={o.key}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        aria-label={`Example: ${q.name}`}
                        inputMode={NUMERIC.includes(q.type) ? "decimal" : undefined}
                        placeholder="Empty"
                        value={tries[q.ref] ?? (NUMERIC.includes(q.type) ? "100" : "")}
                        onChange={(e) => setTries({ ...tries, [q.ref]: e.target.value })}
                      />
                    )}
                  </td>
                </tr>
              ))}
              <tr>
                <td>
                  <b>Result</b>
                </td>
                <td>
                  <b>
                    {outcome && "value" in outcome
                      ? fmtCalc({ config: cfg }, outcome.value)
                      : outcome && "waiting" in outcome
                        ? "— waiting for an empty answer"
                        : `Can't work it out (${outcome && "error" in outcome ? outcome.error : ""})`}
                  </b>
                </td>
              </tr>
            </tbody>
          </table>
        </Field>
      )}
      <div className="grid2">
        <Field label="Decimal places">
          <select
            aria-label="Decimal places"
            value={String(cfg.decimals ?? 0)}
            onChange={(e) => setCfg({ decimals: Number(e.target.value) })}
          >
            {[0, 1, 2, 3, 4].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </Field>
      </div>
      <div className="switch-list">
        <label className="switch-row">
          <span className="grow">Money</span>
          <input
            type="checkbox"
            role="switch"
            className="switch"
            aria-label="Money"
            checked={cfg.money === true}
            onChange={(e) => setCfg({ money: e.target.checked })}
          />
        </label>
        {own !== "booking" && (
          <label className="switch-row">
            <span className="grow">Overwrite allowed</span>
            <input
              type="checkbox"
              role="switch"
              className="switch"
              aria-label="Overwrite allowed"
              checked={cfg.overwrite === true}
              onChange={(e) => setCfg({ overwrite: e.target.checked })}
            />
          </label>
        )}
      </div>
    </>
  );
}
