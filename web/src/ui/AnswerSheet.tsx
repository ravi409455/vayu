import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { fetchAll } from "../api/hooks";
import { useListItems, useTypeLabels } from "../api/labels";
import type { FormField, FormPage, FormSection, FormVersion, Option, User } from "../api/types";
import { evaluateTree, type Answers, type Ctx, type Kind } from "../lib/formSpec";
import { fmtDay, fmtPhone, fmtStamp, fmtTime, mapsUrl } from "../lib/format";
import { OpenThumbs } from "./PreviewMedia";
import { NOT_ASKED_TYPES, optionTone, WORKED_OUT_TYPES } from "../lib/fieldTypes";
import { fmtCalc } from "./Calc";
import { isEmpty } from "../rules/rules";
import { keys } from "../api/keys";

export type SheetFilter = "all" | "defects" | "edited" | "empty";
const SKIP = NOT_ASKED_TYPES; // shown on the Ratings tab, or nothing to read

/** Is this answer a defect, and how bad? (choices marked as a defect by the Admin) */
export function defectOf(f: FormField, v: unknown): string | null {
  const opts = (f.config.options as Option[] | undefined) ?? [];
  const picked = f.type === "single_choice" ? [v] : f.type === "multi_choice" && Array.isArray(v) ? v : [];
  const bad = opts.filter((o) => o.is_defect && picked.includes(o.key));
  if (bad.length === 0) return null;
  return bad.some((o) => o.severity === "major") ? "Major" : bad[0]!.severity === "minor" ? "Minor" : "Defect";
}

/** The fields of a tree a reader sees (visible by the rules, not automatic, not a picture). */
export function readableFields(kind: Kind, tree: Pick<FormVersion, "pages" | "checks">, values: Answers, ctx?: Ctx) {
  const visible = evaluateTree(kind, tree, values, ctx).visible;
  return tree.pages.flatMap((p) =>
    p.sections.flatMap((s) => s.fields.filter((f) => visible[f.key] && !SKIP.includes(f.type)).map((f) => ({ page: p, section: s, f }))),
  );
}

function ListLabel({ list, value }: { list: string; value: unknown }) {
  const q = useListItems(list);
  const items = q.data ?? [];
  return (
    <>
      {joined(
        (Array.isArray(value) ? value : [value]).map((k) => items.find((i) => i.key === k)?.label ?? (q.data ? typed(k) : String(k))),
      )}
    </>
  );
}

/** An answer the expert typed (not one of the options): marked for Ops and Admin (owner, 2026-12-02). */
const typed = (v: unknown) => (
  <>
    {String(v)} <span className="muted small">typed</span>
  </>
);
const joined = (parts: ReactNode[]) =>
  parts.map((p, i) => (
    <span key={i}>
      {i ? ", " : ""}
      {p}
    </span>
  ));

function UserName({ role, id }: { role: string; id: unknown }) {
  const q = useQuery({
    queryKey: keys.users({ role }),
    retry: false,
    staleTime: 300_000,
    queryFn: ({ signal }) => fetchAll<User>("users", { role }, signal),
  });
  const u = q.data?.find((x) => x.id === id);
  return <>{u ? u.name || u.username : `#${String(id)}`}</>;
}

/** One answer, as a person reads it. */
function TypeName({ v }: { v: unknown }) {
  return <>{useTypeLabels()(v)}</>;
}

/** Names the Admin never changed ("Page 1", "Section 1") say nothing to a reader. */
export const generic = (title: string) => /^(page|section)\s*\d+$/i.test(title.trim());

type ReadArgs = { f: FormField; v: unknown; opt: (k: unknown) => ReactNode; tag: (k: unknown, i: number) => ReactNode };
const text = ({ v }: ReadArgs) => <>{String(v)}</>;
const files = ({ f, v }: ReadArgs) => {
  const ids = Array.isArray(v) ? (v as string[]) : [String(v)];
  return (
    <span className="sheet-thumbs">
      <OpenThumbs ids={ids.slice(0, 4)} video={f.type === "video"} label={f.label || f.key} size={48} />
      {ids.length > 4 && <span className="muted small">+{ids.length - 4}</span>}
      {f.type !== "photo" && f.type !== "video" && (
        <span className="muted small">
          {ids.length} {f.type === "signature" ? "signature" : "file"}
          {ids.length > 1 ? "s" : ""}
        </span>
      )}
    </span>
  );
};

/** How an answer of each field type reads (keyed like lib/fieldTypes TYPES; the types skipped on
 *  the sheet, derived / image, read as text if they ever show). */
export const READERS: Record<string, (a: ReadArgs) => ReactNode> = {
  short_text: text,
  long_text: text,
  derived: text,
  image: text,
  single_choice: ({ v, tag }) => <>{tag(v, 0)}</>,
  form_choice: text,
  multi_choice: ({ v, tag }) => <>{(v as unknown[]).map(tag)}</>,
  yes_no: ({ v }) => <>{v ? "Yes" : "No"}</>,
  number: ({ f, v }) => (
    <>
      {String(v)}
      {f.config.unit ? ` ${String(f.config.unit)}` : ""}
    </>
  ),
  currency: ({ v }) => <>₹{Number(v).toLocaleString("en-IN")}</>,
  calc: ({ f, v }) => <>{fmtCalc(f, v)}</>,
  show_answer: text, // never on a sheet (not asked); here so every type has a reader
  date: ({ v }) => <>{fmtDay(v)}</>,
  time: ({ v }) => <>{fmtTime(v)}</>,
  datetime: ({ v }) => <>{fmtStamp(v)}</>,
  phone: ({ v }) => <>{fmtPhone(v)}</>,
  master_list: ({ f, v }) => <ListLabel list={String(f.config.list ?? "")} value={v} />,
  user_picker: ({ f, v }) => <UserName role={String(f.config.role ?? "expert")} id={v} />,
  gps: ({ v }) => {
    const g = v as { lat: number; lng: number };
    return (
      <a href={mapsUrl(`${g.lat},${g.lng}`)} target="_blank" rel="noreferrer">
        Open in Maps
      </a>
    );
  },
  photo: files,
  video: files,
  file: files,
  signature: files,
};

export function AnswerValue({ f, v }: { f: FormField; v: unknown }) {
  if (isEmpty(v)) return <span className="muted">Not answered</span>;
  if (f.key === "inspection_type") return <TypeName v={v} />;
  const opts = (f.config.options as Option[] | undefined) ?? [];
  const opt = (k: unknown): ReactNode => opts.find((o) => o.key === k)?.label ?? typed(k);
  // a chosen answer in the colour it has on the phone and in the form (owner, 2026-12-09)
  const tag = (k: unknown, i: number): ReactNode => {
    const o = opts.find((x) => x.key === k);
    const tone = o ? optionTone(o) : null;
    return tone ? (
      <span key={i} className={`ans-tag ${tone}`}>
        {o!.label}
      </span>
    ) : (
      <span key={i}>
        {i ? ", " : ""}
        {opt(k)}
      </span>
    );
  };
  return <>{(READERS[f.type] ?? text)({ f, v, opt, tag })}</>;
}

export type SheetPart = { kind: Kind; tree: Pick<FormVersion, "pages" | "checks">; values: Answers; ctx?: Ctx };

/** A form's answers to read, not to fill in: per section, two columns of label and answer, defects
 *  marked, filters, and an Edit button that swaps one section for its inputs. */
export function AnswerSheet({
  part,
  filter = "all",
  edited,
  onEdit,
  editing,
  anchor,
  action,
}: {
  part: SheetPart;
  filter?: SheetFilter;
  edited?: Set<string>;
  /** edit a section; [focus]: the answer clicked, to open it at that question */
  onEdit?: (page: FormPage, section: FormSection, focus?: string) => void;
  editing?: { sectionId: number; node: ReactNode } | null;
  anchor?: (page: FormPage) => string;
  /** something to do with one answer (Ops typing over a Calculation), shown after it */
  action?: (f: FormField) => ReactNode;
}) {
  const rows = readableFields(part.kind, part.tree, part.values, part.ctx);
  const keep = (f: FormField) => {
    const v = part.values[f.key];
    if (filter === "defects") return !!defectOf(f, v);
    if (filter === "edited") return !!edited?.has(f.key);
    if (filter === "empty") return isEmpty(v) && !WORKED_OUT_TYPES.includes(f.type);
    return true;
  };
  const pages = part.tree.pages
    .map((p) => ({
      page: p,
      sections: p.sections
        .map((s) => ({ s, fields: rows.filter((r) => r.section.id === s.id && keep(r.f)).map((r) => r.f) }))
        .filter((x) => x.fields.length > 0 || editing?.sectionId === x.s.id),
    }))
    .filter((x) => x.sections.length > 0);
  if (pages.length === 0) return null;
  return (
    <>
      {pages.map(({ page, sections }) => (
        <div key={page.id} id={anchor?.(page)} className="sheet-page">
          {sections.map(({ s, fields }) => {
            const all = rows.filter((r) => r.section.id === s.id).map((r) => r.f);
            const asked = all.filter((f) => !WORKED_OUT_TYPES.includes(f.type));
            const answered = asked.filter((f) => !isEmpty(part.values[f.key])).length;
            const defects = all.filter((f) => defectOf(f, part.values[f.key])).length;
            const isEditing = editing?.sectionId === s.id;
            return (
              <section className="card sheet" key={s.id} aria-label={s.title}>
                <div className="sheet-head">
                  <h3>
                    {generic(s.title) ? (generic(page.title) ? "Details" : page.title) : s.title}
                    {!generic(page.title) && !generic(s.title) && s.title !== page.title && <span className="muted"> · {page.title}</span>}
                  </h3>
                  <span className="muted small">
                    {answered} of {asked.length} answered{defects ? ` · ${defects} defect${defects > 1 ? "s" : ""}` : ""}
                  </span>
                  {onEdit && !isEditing && (
                    <button className="sm" onClick={() => onEdit(page, s)}>
                      Edit
                    </button>
                  )}
                </div>
                {isEditing ? (
                  <div className="sheet-edit">{editing!.node}</div>
                ) : (
                  <div className="sheet-grid">
                    {fields.map((f) => {
                      const v = part.values[f.key];
                      const sev = defectOf(f, v);
                      const changed = edited?.has(f.key);
                      return (
                        // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- the label button is the keyboard path
                        <div
                          key={f.key}
                          data-row={`${part.kind}.${f.key}`}
                          className={`sheet-row${sev ? " defect" : ""}${changed ? " edited" : ""}${onEdit ? " can-edit" : ""}`}
                          // a click on the answer opens its section at it (a mouse shortcut: the label is the
                          // button keyboards and screen readers use); links, photos and buttons keep their own click
                          onClick={(e) => {
                            if (onEdit && !(e.target as Element).closest("a, button, img, video, input")) onEdit(page, s, f.key);
                          }}
                        >
                          {onEdit ? (
                            <button
                              type="button"
                              className="sheet-label"
                              aria-label={`Edit ${f.label || f.key}`}
                              onClick={() => onEdit(page, s, f.key)}
                            >
                              {f.label || f.key}
                            </button>
                          ) : (
                            <div className="sheet-label">{f.label || f.key}</div>
                          )}
                          <div className="sheet-value">
                            <AnswerValue f={f} v={v} />
                            {sev && <span className="pill bad">{sev}</span>}
                            {changed && <span className="pill">Edited by Ops</span>}
                            {action?.(f)}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      ))}
    </>
  );
}
