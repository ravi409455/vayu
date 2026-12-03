// Turns a form tree from the API into what the shared rule engine needs, and answers the
// questions screens ask: what is visible, what is still missing, which page holds it.
import type { FormField, FormPage, FormVersion } from "../api/types";
import { evaluateForm, isEmpty, type FieldSpec, type FormSpec, type Result } from "../rules/rules";
import { evaluateAny, refs, type Tree, type Value } from "../rules/formula";
import { today } from "./format";
import { DEFAULT_TYPES, NOT_ASKED_TYPES, WORKED_OUT_TYPES } from "./fieldTypes";

/** The name a form's answers go by in rules: the custom form is "inspection". */
export type Kind = "booking" | "start" | "end" | "inspection" | "review";
export type Answers = Record<string, unknown>;
export type Ctx = {
  booking?: Answers;
  start?: Answers;
  end?: Answers;
  inspection?: Answers;
  review?: Answers;
  /** the booking's timing facts (the server's TIMING_FACTS), for people who may see timing */
  timing?: Answers;
  /** Calculations Ops typed over: key -> their number */
  overrides?: Answers;
  /** ref -> {stored value -> what a formula may call it}: a user question by the person's username */
  labels?: Record<string, Record<string, string>>;
};

// `_today` is India's today (format.ts), as on the server; not UTC, which is yesterday before 05:30 IST

export function specFromTree(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">): FormSpec {
  const containers: FormSpec["containers"] = [];
  const fields: FieldSpec[] = [];
  for (const p of tree.pages) {
    containers.push({ id: `p${p.id}`, kind: "page", parent: null, visible: p.visible, show_if: p.show_if });
    for (const s of p.sections) {
      containers.push({ id: `s${s.id}`, kind: "section", parent: `p${p.id}`, visible: s.visible, show_if: s.show_if });
      for (const f of s.fields) {
        fields.push({
          key: f.key,
          type: f.type,
          section: `s${s.id}`,
          visible: f.visible,
          show_if: f.show_if,
          required: f.required,
          required_if: f.required_if,
          options: (f.config.options as FieldSpec["options"]) ?? undefined,
          rule: f.type === "derived" ? f.config.rule : undefined,
          photo_of: f.type === "photo" ? (f.config.photo_of as string | undefined) : undefined,
          tree: f.type === "calc" ? (f.config.ast as Tree | undefined) : undefined,
          decimals: f.type === "calc" ? Number(f.config.decimals ?? 0) : undefined,
        });
      }
    }
  }
  return {
    form: kind,
    containers,
    fields,
    checks: (tree.checks ?? []).map((c) => ({ rule: c.rule, message: c.message, fields: c.fields })),
  };
}

/** Evaluate one form given its own answers and the other forms' answers. */
export function evaluateTree(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">, values: Answers, ctx: Ctx = {}): Result {
  return evaluateForm(
    specFromTree(kind, tree),
    {
      booking: ctx.booking,
      start: ctx.start,
      end: ctx.end,
      inspection: ctx.inspection,
      review: ctx.review,
      timing: ctx.timing,
      [kind]: values,
    },
    today(),
    ctx.overrides ?? {},
    ctx.labels,
  );
}

export type Gap = { key: string; label: string; page: number; pageTitle: string };

/** Every visible required field that is still empty (system-computed types never count). */
export function missingFields(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">, values: Answers, ctx: Ctx = {}): Gap[] {
  const r = evaluateTree(kind, tree, values, ctx);
  const out: Gap[] = [];
  tree.pages.forEach((p, i) =>
    p.sections.forEach((s) =>
      s.fields.forEach((f) => {
        if (NOT_ASKED_TYPES.includes(f.type) || WORKED_OUT_TYPES.includes(f.type)) return;
        if (r.visible[f.key] && r.required[f.key] && isEmpty(values[f.key]))
          out.push({ key: f.key, label: f.label || f.key, page: i, pageTitle: p.title });
      }),
    ),
  );
  return out;
}

/** Pages that actually have something to show (not hidden by a rule and not empty of fields). */
export function visiblePages(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">, values: Answers, ctx: Ctx = {}): FormPage[] {
  const r = evaluateTree(kind, tree, values, ctx);
  return tree.pages.filter((p) => p.sections.some((s) => s.fields.some((f) => r.visible[f.key])));
}

/** Only the answers of fields that exist, are visible, and are not system-computed. */
export function submittable(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">, values: Answers, ctx: Ctx = {}): Answers {
  const r = evaluateTree(kind, tree, values, ctx);
  const out: Answers = {};
  for (const p of tree.pages)
    for (const s of p.sections)
      for (const f of s.fields) {
        if (NOT_ASKED_TYPES.includes(f.type) || WORKED_OUT_TYPES.includes(f.type)) continue;
        const v = values[f.key];
        if (r.visible[f.key] && !isEmpty(v)) out[f.key] = v;
      }
  return out;
}

/** What is still missing on ONE page (the page gate: "finish this before you move on"). */
export function pageGaps(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">, page: FormPage, values: Answers, ctx: Ctx = {}): Gap[] {
  const index = tree.pages.findIndex((p) => p.id === page.id);
  return missingFields(kind, tree, values, ctx).filter((g) => g.page === index);
}

/** "form.key" -> question, for the forms a Show answer question may read (their trees by form). */
export function sourcesOf(trees: Record<string, Pick<FormVersion, "pages"> | null | undefined>): Record<string, FormField> {
  const out: Record<string, FormField> = {};
  for (const [ns, t] of Object.entries(trees))
    t?.pages.forEach((p) => p.sections.forEach((s) => s.fields.forEach((f) => (out[`${ns}.${f.key}`] = f))));
  return out;
}

const TEXT = new Set(["short_text", "long_text", "phone"]);
const KEYED = new Set(["single_choice", "master_list", "form_choice", "date", "time", "datetime"]);

/** A default's value as an answer of [f]'s type; undefined when it can't be one (the server
 *  checks the rest when the form is sent). */
function asAnswer(f: FormField, v: number | string | boolean): unknown {
  if (f.type === "yes_no") return typeof v === "boolean" ? v : undefined;
  if (f.type === "number" || f.type === "currency") return typeof v === "number" ? v : undefined;
  if (TEXT.has(f.type)) return typeof v === "boolean" ? undefined : String(v);
  if (f.type === "multi_choice") return typeof v === "string" ? [v] : undefined;
  if (f.type === "user_picker") return Number.isInteger(v) ? v : undefined; // the user's id
  return KEYED.has(f.type) && typeof v === "string" ? v : undefined;
}

/**
 * The defaults for this form's visible questions never answered yet (their key is not in
 * [values]): key -> value. A question someone cleared keeps its key, so it is not filled again.
 */
export function defaultsFor(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">, values: Answers, ctx: Ctx = {}): Answers {
  const r = evaluateTree(kind, tree, values, ctx);
  const parts: Record<string, Answers | undefined> = { ...ctx, [kind]: values };
  const out: Answers = {};
  for (const p of tree.pages)
    for (const s of p.sections)
      for (const f of s.fields) {
        const ast = f.config?.default_ast as Tree | undefined;
        if (!ast || !DEFAULT_TYPES.includes(f.type) || f.key in values || !r.visible[f.key] || f.level === "view") continue;
        const named: Record<string, Value> = {};
        for (const ref of refs(ast)) {
          const [form, key] = ref.split(".") as [string, string];
          const v = parts[form]?.[key];
          named[ref] = v === undefined || (typeof v === "object" && v !== null) ? null : (v as Value);
        }
        const v = evaluateAny(ast, named);
        const answer = v === null ? undefined : asAnswer(f, v);
        if (answer !== undefined) out[f.key] = answer;
      }
  return out;
}
