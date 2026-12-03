/** A formula box: Admin reads question names ("{Conveyance}"), the form stores references
 *  ("{review.conveyance}"). Typing "{" lists questions to pick; the i explains formulas; a name
 *  no question has, or a formula that can't be read, is said under it. Used for a Calculation's
 *  formula and for any question's default. docs/plan-review-and-calculation.md */
import { useLayoutEffect, useRef, useState } from "react";
import { Field } from "../../../ui/kit";
import { FormulaError, parse } from "../../../rules/formula";
import { openBrace, toShown, toStored, type Question } from "../../../lib/formulaText";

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

export function FormulaBox({
  label,
  help,
  value,
  onChange,
  qs,
}: {
  label: string;
  help: string;
  /** the stored formula */
  value: string;
  /** the formula to store; a name no question has stays as typed, so the server refuses it */
  onChange: (stored: string) => void;
  qs: Question[];
}) {
  const [typed, setTyped] = useState<string | null>(null); // null: nothing typed yet
  // until Admin types, the names follow the question list, which fills in as other forms load
  const shown = typed ?? toShown(value, qs);
  const [sug, setSug] = useState<{ start: number; items: Question[]; pick: number } | null>(null);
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
  if (!problem && "text" in stored && stored.text.trim() !== "") {
    try {
      parse(stored.text);
    } catch (e) {
      problem = e instanceof FormulaError ? e.message : String(e);
    }
  }

  function change(text: string, at: number) {
    setTyped(text);
    const s = toStored(text, qs);
    onChange("text" in s ? s.text : text);
    const open = openBrace(text, at);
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
  const optionId = (i: number) => `${label.replace(/\W+/g, "-")}-q-${i}`;

  return (
    <Field label={label} tip={<FormulaHelp />} error={problem ?? undefined} help={help}>
      <div className="formula-wrap">
        <textarea
          ref={box}
          className="formula"
          aria-label={label}
          aria-autocomplete="list"
          aria-activedescendant={sug && sug.items.length ? optionId(sug.pick) : undefined}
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
                  id={optionId(i)}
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
  );
}
