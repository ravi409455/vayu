/** A Calculation's settings in the builder: the formula (type "{" to pick a question), a short
 *  help behind the i button, a try-it with example answers, places, money and Ops overwrite.
 *  docs/plan-review-and-calculation.md; agreed prototype docs/prototypes/ops-review.html. */
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Field } from "../../../ui/kit";
import type { FieldChoice } from "../../../ui/ConditionBuilder";
import { FormulaError, evaluate, parse, refs, type Value } from "../../../rules/formula";
import { openBrace, questions, toShown, toStored, type Question } from "../../../lib/formulaText";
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

/** The ⓘ next to "Formula": what a formula can hold, each with an example. */
function FormulaHelp() {
  return (
    <div className="formula-help">
      <div>
        <code>{"{Question}"}</code> uses an answer: from this form, the booking, check-in, the inspection or wrap-up.
      </div>
      <div>
        <code>+ - * /</code> add, subtract, multiply, divide · <code>( )</code> group · <code>{"= <> < > <= >="}</code> compare
      </div>
      <div>
        <code>IF(test, then, else)</code> <span className="muted">IF({"{On time}"} = "Yes", 100, 0)</span>
      </div>
      <div>
        <code>AND(a, b, …)</code> <code>OR(a, b, …)</code> <code>NOT(a)</code>{" "}
        <span className="muted">
          IF(AND({"{T-shirt}"}, {"{On time}"}), 150, 0)
        </span>
      </div>
      <div>
        <code>ROUND(n, places)</code> <code>MIN(a, …)</code> <code>MAX(a, …)</code> <code>ABS(n)</code>{" "}
        <span className="muted">MIN({"{Km}"} * 4.5, 300)</span>
      </div>
      <div>
        Words go in quotes: <code>"Yes"</code>, <code>"PPI"</code>. A choice matches its name or its key. Until every question it uses is
        answered, it shows “Waiting for …”.
      </div>
    </div>
  );
}

export function CalcEditor({ cfg, setCfg, choices, own, fieldKey }: Props) {
  const qs = useMemo(() => questions(choices, own, fieldKey), [choices, own, fieldKey]);
  const [typed, setTyped] = useState<string | null>(null); // null: nothing typed yet
  // until Admin types, the names follow the question list, which fills in as other forms load
  const shown = typed ?? toShown(String(cfg.formula ?? ""), qs);
  const [sug, setSug] = useState<{ start: number; items: Question[]; pick: number } | null>(null);
  const [tries, setTries] = useState<Record<string, string>>({});
  const box = useRef<HTMLTextAreaElement>(null);
  const caret = useRef<number | null>(null); // where the caret goes once a picked name is drawn
  useLayoutEffect(() => {
    if (caret.current === null || !box.current) return;
    box.current.focus();
    box.current.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  });

  const stored = toStored(shown, qs);
  let problem = "error" in stored ? stored.error : null;
  let tree = null;
  if (!problem && "text" in stored) {
    try {
      tree = parse(stored.text);
    } catch (e) {
      problem = e instanceof FormulaError ? e.message : String(e);
    }
  }

  function change(text: string, caret: number) {
    setTyped(text);
    const s = toStored(text, qs);
    // a name no question has is kept as typed: the server refuses it on Save, so nothing older
    // is saved quietly in its place
    setCfg({ formula: "text" in s ? s.text : text });
    const open = openBrace(text, caret);
    if (!open) return setSug(null);
    const items = qs.filter((q) => q.name.toLowerCase().includes(open.typed.trim().toLowerCase())).slice(0, 6);
    setSug({ start: open.start, items, pick: 0 });
  }
  function put(q: Question) {
    const end = box.current!.selectionStart; // what was typed after "{" is replaced
    const text = `${shown.slice(0, sug!.start)}{${q.name}}${shown.slice(end)}`;
    const at = sug!.start + q.name.length + 2;
    change(text, at);
    setSug(null);
    caret.current = at;
  }
  function key(e: React.KeyboardEvent) {
    if (!sug || sug.items.length === 0) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const n = sug.items.length;
      setSug({ ...sug, pick: (sug.pick + (e.key === "ArrowDown" ? 1 : n - 1)) % n });
    } else if (e.key === "Enter" || e.key === "Tab") {
      e.preventDefault();
      put(sug.items[sug.pick]!);
    } else if (e.key === "Escape") {
      e.stopPropagation(); // closes the list, not the page around it
      setSug(null);
    }
  }

  const used = tree ? refs(tree).map((r) => qs.find((q) => q.ref === r) ?? { ref: r, name: r, form: "", type: "" }) : [];
  const sample = (q: Question): Value => {
    const t = tries[q.ref] ?? (q.type === "yes_no" ? "Yes" : NUMERIC.includes(q.type) ? "100" : "");
    if (t.trim() === "") return null;
    if (q.type === "yes_no") return t === "Yes";
    return NUMERIC.includes(q.type) ? Number(t) : t;
  };
  const outcome = tree ? evaluate(tree, Object.fromEntries(used.map((q) => [q.ref, sample(q)])), Number(cfg.decimals ?? 0)) : null;

  return (
    <>
      <Field label="Formula" tip={<FormulaHelp />} error={problem ?? undefined} help="Type { to pick a question.">
        <div className="formula-wrap">
          <textarea
            ref={box}
            className="formula"
            aria-label="Formula"
            aria-autocomplete="list"
            aria-activedescendant={sug && sug.items.length ? `formula-q-${sug.pick}` : undefined}
            spellCheck={false}
            value={shown}
            onChange={(e) => change(e.target.value, e.target.selectionStart)}
            onKeyDown={key}
            onBlur={() => setTimeout(() => setSug(null), 120)}
          />
          {sug && (
            <div className="formula-suggest" role="listbox" aria-label="Questions">
              {sug.items.length === 0 ? (
                <div className="muted small">No question matches.</div>
              ) : (
                sug.items.map((q, i) => (
                  <div
                    key={q.ref}
                    role="option"
                    id={`formula-q-${i}`}
                    tabIndex={-1}
                    aria-selected={i === sug.pick}
                    className={i === sug.pick ? "on" : ""}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      put(q);
                    }}
                  >
                    <span>{q.name}</span>
                    <small className="muted">{q.form}</small>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      </Field>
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
          <span className="grow">Money (shown with ₹)</span>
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
            <span className="grow">
              Ops can overwrite the result
              <span className="help" style={{ display: "block" }}>
                Off: always the formula's answer. On: Ops can type over it; “Back to calculated” undoes it.
              </span>
            </span>
            <input
              type="checkbox"
              role="switch"
              className="switch"
              aria-label="Ops can overwrite the result"
              checked={cfg.overwrite === true}
              onChange={(e) => setCfg({ overwrite: e.target.checked })}
            />
          </label>
        )}
      </div>
    </>
  );
}
