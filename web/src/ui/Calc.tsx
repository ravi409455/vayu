/** How a Calculation reads: its number (with ₹ for money), "Waiting for …" while an answer it uses
 *  is empty, or why it can't be worked out. Ops never see the formula (agreed 2026-12-02). */
import type { FormField } from "../api/types";
import type { Outcome } from "../rules/formula";
import { FACT_NAMES, FORM_WORDS } from "../lib/formulaText";

/** 670 -> "₹670" for money, "2.5" otherwise. */
export function fmtCalc(f: Pick<FormField, "config">, v: unknown): string {
  const n = Number(v);
  return f.config.money
    ? `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 4 })}`
    : n.toLocaleString("en-IN", { maximumFractionDigits: 4 });
}

const WHY: Record<string, string> = {
  DIVIDE_BY_ZERO: "it would divide by zero",
  NOT_A_NUMBER: "an answer it adds up isn't a number",
  NOT_YES_NO: "a condition in it isn't a yes or no",
  CANT_COMPARE: "it compares answers of different kinds",
  NOT_A_NUMBER_RESULT: "its result isn't a number",
  BAD_ROUND_PLACES: "a ROUND in it asks for odd places",
  TOO_BIG: "the number is too big",
  CYCLE: "it uses itself",
};

/** [names]: ref -> question label, for the questions of this form. */
export function CalcOutcome({ f, outcome, names }: { f: FormField; outcome: Outcome | null | undefined; names: Record<string, string> }) {
  if (!outcome) return <p className="muted">Not worked out yet.</p>;
  if ("value" in outcome)
    return (
      <p className="calc-value" aria-label={f.label || f.key}>
        {fmtCalc(f, outcome.value)}
      </p>
    );
  if ("waiting" in outcome) {
    const missing = outcome.waiting.map(
      (r) => names[r] ?? FACT_NAMES[r] ?? `${FORM_WORDS[r.split(".")[0]!] ?? "another form"}: ${r.split(".")[1]}`,
    );
    return (
      <p className="calc-wait">
        <span className="calc-dash" aria-hidden>
          {f.config.money ? "₹ —" : "—"}
        </span>{" "}
        <span className="pill warn">Waiting for {missing.join(", ")}</span>
      </p>
    );
  }
  return <p className="muted">Can't work this out: {WHY[outcome.error] ?? outcome.error}.</p>;
}
