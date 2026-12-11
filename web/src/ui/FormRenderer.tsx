import { useEffect } from "react";
import { defaultsFor, evaluateTree, type Answers, type Ctx, type Kind } from "../lib/formSpec";
import type { FormField, FormPage, FormVersion } from "../api/types";
import { FieldInput } from "./FieldInputs";

export { INPUTS, nowAs } from "./FieldInputs";

export type RenderProps = {
  kind: Kind;
  tree: Pick<FormVersion, "pages" | "checks">;
  values: Answers;
  ctx?: Ctx;
  onChange: (key: string, value: unknown) => void;
  errors?: Record<string, string>;
  readOnly?: boolean;
  readOnlyKeys?: string[]; // fields changed only through their own action (expert, type)
  role?: string;
  bookingId?: string; // needed for photo / video / file fields
  /** the inspection being changed: its Lookup questions list from it (Ops editing) */
  lookupFor?: string;
  /** the person filling in this booking's forms (the expert on the web, before the inspection
   *  exists): a Lookup asks the server by booking, from their own entries */
  lookupByBooking?: boolean;
  preview?: boolean; // the builder's preview: nothing is uploaded or located
  pages?: FormPage[]; // render only these pages (the wizard shows one at a time)
  mediaUrl?: (id: string) => Promise<{ url: string; preview_url: string | null; removed?: boolean } | null>;
  onMediaRemove?: (field: FormField, id: string) => void;
  mediaEditor?: (field: FormField, ids: string[]) => React.ReactNode; // Ops: their own Replace / Add
  /** a line under an answer, e.g. who set it and when (the Review) */
  notes?: Record<string, string>;
  /** "form.key" -> that question, for Show answer questions (the other forms' trees) */
  sources?: Record<string, FormField>;
  /** something to do with one answer, shown after it (Ops typing over a Calculation) */
  action?: (field: FormField) => React.ReactNode;
  /** "form.key" of Show answer questions this person may change here (the Review, beta round 2) */
  editableSources?: string[];
  /** a change to such an answer: it is saved to the original question */
  onSourceChange?: (ref: string, value: unknown) => void;
  /** such an answer's photos / files, with Add (the Review gives Ops' own file editor) */
  sourceMedia?: (source: FormField, ref: string) => React.ReactNode;
  /** why a change to such an answer waits (its form needs more first), by "form.key" */
  sourceErrors?: Record<string, string>;
  /** give up a waiting change: the saved answer shows again */
  onSourceUndo?: (ref: string) => void;
  /** a new fill (a new booking, the expert's form): questions never answered get their default */
  onDefaults?: (values: Answers) => void;
};

/** Draws a form tree: only what is visible, with the right input for each type, and the
 *  access level the server assigned (view = read-only). Ratings and Key Checks never show to experts. */
export function FormRenderer(p: RenderProps) {
  const result = evaluateTree(p.kind, p.tree, p.values, p.ctx);
  const { onDefaults, kind, tree, values, ctx } = p;
  useEffect(() => {
    if (!onDefaults) return;
    const found = defaultsFor(kind, tree, values, ctx);
    if (Object.keys(found).length > 0) onDefaults(found);
  }, [onDefaults, kind, tree, values, ctx]);
  const pages = p.pages ?? p.tree.pages;
  // one page / one section: their names ("Page 1", "Section 1") say nothing, so they are not shown
  const onePage = p.tree.pages.length === 1,
    oneSection = onePage && p.tree.pages[0]!.sections.length === 1;
  return (
    <div>
      {pages.map((page) => (
        <div key={page.id}>
          {p.pages === undefined && !onePage && <h2>{page.title}</h2>}
          {page.sections.map((s) => {
            const fields = s.fields.filter(
              (f) =>
                result.visible[f.key] &&
                // the expert is chosen with the Assign action, never asked on the booking form
                !(p.kind === "booking" && f.key === "assigned_expert") &&
                !(p.role === "expert" && f.type === "derived"),
            );
            if (fields.length === 0) return null;
            return (
              <section className="card" key={s.id} aria-label={s.title}>
                {!oneSection && <h3 style={{ marginTop: 0 }}>{s.title}</h3>}
                {fields.map((f) => (
                  <FieldInput
                    key={f.id}
                    f={f}
                    value={p.values[f.key]}
                    derived={f.type === "calc" ? result.calc[f.key] : result.derived[f.key]}
                    required={!!result.required[f.key]}
                    error={p.errors?.[f.key]}
                    readOnly={p.readOnly || p.readOnlyKeys?.includes(f.key) || f.level === "view" || f.type === "derived"}
                    onChange={(v) => p.onChange(f.key, v)}
                    p={p}
                  />
                ))}
              </section>
            );
          })}
        </div>
      ))}
    </div>
  );
}
