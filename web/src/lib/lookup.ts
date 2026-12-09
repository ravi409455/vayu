/** A Lookup answer (docs/plan-lookup-field.md): the picked entry, the row it was picked by, and
 *  the answers copied from it at the pick. The server works label and copied out. */
export type LookupAnswer = { id: string; label?: string; copied?: Record<string, unknown> };
/** One row of the list a Lookup question picks from (GET inspections/{id}/lookup/{key}). */
export type LookupOption = LookupAnswer & { at: string | null };

export function asLookup(v: unknown): LookupAnswer | null {
  return v && typeof v === "object" && typeof (v as LookupAnswer).id === "string" ? (v as LookupAnswer) : null;
}

/** As people read the answer: the row it was picked by. */
export function lookupLabel(v: unknown): string {
  return asLookup(v)?.label ?? "";
}
