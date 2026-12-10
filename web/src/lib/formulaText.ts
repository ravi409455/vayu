// A Calculation's formula as Admin sees it, "{Conveyance} + {Booking · City}", and as it is
// stored, "{review.conveyance} + {booking.city}" (docs/plan-review-and-calculation.md). Stored
// references survive a question being renamed; names are only for people.
import { REF_RE } from "../rules/formula";

/** What a formula may use (the server's FORMULA_TYPES). */
export const FORMULA_TYPES = [
  "number",
  "currency",
  "calc",
  "yes_no",
  "single_choice",
  "short_text",
  "long_text",
  "phone",
  "date",
  "time",
  "datetime",
  "master_list",
  "form_choice",
  "user_picker",
];
export const FORM_WORDS: Record<string, string> = {
  booking: "Booking",
  start: "Check-in",
  inspection: "Inspection",
  end: "Wrap-up",
  review: "Review",
  timing: "Timing",
  expert: "Assigned expert",
};
/** Facts a formula reads that are not questions, by what a person should do about a missing one. */
export const FACT_NAMES: Record<string, string> = {
  "expert.travel_rate": "the expert's ₹ per km (set it in Admin › Users)",
};

/** A question a formula can name. [name] is what goes between the braces; [form] its form's word. */
export type Question = { ref: string; name: string; form: string; type: string };

/**
 * The questions a formula in form [own] may use, from the builder's field list ("ns.key" values,
 * "ns: Label" labels). This form's own are named by their label alone, the others' as
 * "Form · Label". A name two questions share gets the key added, so every name is one question.
 */
export function questions(choices: { value: string; label: string; type?: string }[], own: string, self?: string): Question[] {
  const qs = choices
    .filter((c) => REF_RE.test(c.value) && FORMULA_TYPES.includes(c.type ?? "") && c.value !== `${own}.${self}`)
    .map((c) => {
      const [ns, key] = c.value.split(".") as [string, string];
      const label = c.label.includes(": ") ? c.label.slice(c.label.indexOf(": ") + 2) : c.label;
      const form = FORM_WORDS[ns] ?? ns;
      return { ref: c.value, name: ns === own ? label || key : `${form} · ${label || key}`, form, type: c.type ?? "", key };
    });
  const count = new Map<string, number>();
  qs.forEach((q) => count.set(q.name.toLowerCase(), (count.get(q.name.toLowerCase()) ?? 0) + 1));
  return qs.map(({ key, ...q }) => (count.get(q.name.toLowerCase())! > 1 ? { ...q, name: `${q.name} (${key})` } : q));
}

// a quoted text (left alone) or a {reference}
const PIECE = /("(?:[^"]|"")*")|\{([^{}]*)\}/g;

/** Stored text -> what Admin reads. An unknown reference stays as it is. */
export function toShown(stored: string, qs: Question[]): string {
  const byRef = new Map(qs.map((q) => [q.ref, q.name]));
  return stored.replace(PIECE, (all, text: string | undefined, ref: string | undefined) =>
    text !== undefined ? all : byRef.has(ref!.trim()) ? `{${byRef.get(ref!.trim())}}` : all,
  );
}

/** What Admin typed -> stored text, or what is wrong: a name no question has. */
export function toStored(shown: string, qs: Question[]): { text: string } | { error: string } {
  const byName = new Map(qs.map((q) => [q.name.toLowerCase(), q.ref]));
  let error: string | null = null;
  const text = shown.replace(PIECE, (all, quoted: string | undefined, name: string | undefined) => {
    if (quoted !== undefined) return all;
    const n = name!.trim();
    if (REF_RE.test(n)) return all;
    const ref = byName.get(n.toLowerCase());
    if (!ref) error ??= `No question is called “${n}”. Type { to pick one.`;
    return ref ? `{${ref}}` : all;
  });
  return error ? { error } : { text };
}

/** The open "{" the caret is in, if any: where it starts and what is typed after it. */
export function openBrace(text: string, caret: number): { start: number; typed: string } | null {
  const before = text.slice(0, caret);
  const start = before.lastIndexOf("{");
  if (start < 0 || before.slice(start).includes("}")) return null;
  const quotes = (before.slice(0, start).match(/"/g) ?? []).length;
  if (quotes % 2 === 1) return null; // inside a quoted text
  return { start, typed: before.slice(start + 1) };
}
