/** A Lookup answer (docs/plan-lookup-field.md): the picked entry, the row it was picked by, and
 *  the answers copied from it at the pick. The server works label and copied out. */
export type LookupAnswer = { id: string; label?: string; copied?: Record<string, Record<string, unknown>> };
/** One row of the list a Lookup question picks from (GET inspections/{id}/lookup/{key}). */
export type LookupOption = LookupAnswer & { at: string | null };

export function asLookup(v: unknown): LookupAnswer | null {
  return v && typeof v === "object" && typeof (v as LookupAnswer).id === "string" ? (v as LookupAnswer) : null;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A copied photo question: the picked entry's photo ids as they were at the pick (owner,
 *  2026-12-09: the ids, not new files; they follow that booking's rules). */
export function photoIds(v: unknown): string[] | null {
  return Array.isArray(v) && v.length > 0 && v.every((x) => typeof x === "string" && UUID.test(x)) ? (v as string[]) : null;
}

/** As people read the answer: the row it was picked by. */
export function lookupLabel(v: unknown): string {
  return asLookup(v)?.label ?? "";
}

/** The copied answers as [ref, value] pairs ("booking.customer_name"), in the order they were copied. */
export function copiedPairs(v: unknown): [string, unknown][] {
  return Object.entries(asLookup(v)?.copied ?? {}).flatMap(([part, answers]) =>
    Object.entries(answers ?? {}).map(([key, x]) => [`${part}.${key}`, x] as [string, unknown]),
  );
}
