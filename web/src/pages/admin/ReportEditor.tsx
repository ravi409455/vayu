/** A report template: its name, the bookings-list filters it keeps, its columns (own header,
 *  type, order by drag) and its sort. Columns come from the server: only what this person may
 *  see (report-templates/columns). */
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { closestCenter, DndContext, KeyboardSensor, PointerSensor, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, X } from "lucide-react";
import { api } from "../../api/client";
import { useRefresh } from "../../api/hooks";
import { keys } from "../../api/keys";
import { useAuth } from "../../auth";
import { Confirm, LoadError, PageHeader, useToast } from "../../ui/kit";
import { AddAnswer, AnswerRow, EMPTY, FilterPicks, many, type AnswerField, type AnswerPair, type Filters } from "../../ui/BookingFilters";
import type { Column, ReportTemplate } from "./Reports";

type Choice = { ref: string; label: string; form: string; page: string; section: string; files: boolean };
/** Where a question sits in its form, as the picker shows it: "Check-in › Selfie". */
const place = (c: Choice) => [c.page, c.section].filter(Boolean).join(" › ");

/** The bookings-list filters a template keeps, as the server reads them. */
export function toServer(f: Filters): Record<string, string> {
  const out: Record<string, string> = {};
  for (const k of ["city", "type", "expert", "stage"] as const) if (f[k]) out[k] = f[k];
  if (f.answers.length) out.answers = JSON.stringify(f.answers);
  if (f.answers.length > 1) out.match = f.match;
  return out;
}

export function fromServer(s: Record<string, string>): Filters {
  let answers: AnswerPair[] = [];
  try {
    answers = s.answers ? (JSON.parse(s.answers) as AnswerPair[]) : [];
  } catch {
    answers = []; // a filter saved by hand that isn't valid JSON: start without it
  }
  return { ...EMPTY, when: "any", ...s, answers, match: s.match === "any" ? "any" : "all" };
}

function Row({ c, choice, onChange, onRemove }: { c: Column; choice?: Choice; onChange: (c: Column) => void; onRemove: () => void }) {
  const s = useSortable({ id: c.ref });
  return (
    <div
      ref={s.setNodeRef}
      className="report-col"
      style={{ transform: CSS.Transform.toString(s.transform), transition: s.transition, opacity: s.isDragging ? 0.5 : 1 }}
    >
      <span className="rd-grip" {...s.attributes} {...s.listeners} aria-label={`Drag ${c.header} to move`}>
        <GripVertical size={14} aria-hidden />
      </span>
      <span className="report-col-name" title={choice ? [choice.form, place(choice), choice.label].filter(Boolean).join(" › ") : c.ref}>
        {choice ? `${choice.form} · ${choice.label}` : c.ref}
      </span>
      <input
        aria-label={`Header for ${choice?.label ?? c.ref}`}
        value={c.header}
        onChange={(e) => onChange({ ...c, header: e.target.value })}
      />
      {choice?.files && <span className="muted small">Links</span>}
      <button className="icon-only" aria-label={`Remove ${c.header}`} onClick={onRemove}>
        <X size={14} aria-hidden />
      </button>
    </div>
  );
}

export function ReportEditor() {
  const { id } = useParams();
  const isNew = id === "new";
  const nav = useNavigate();
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const { can } = useAuth();
  const saved = useQuery({
    queryKey: keys.reportTemplates(Number(id)),
    enabled: !isNew,
    queryFn: ({ signal }) => api<ReportTemplate>(`report-templates/${id}`, { signal }),
  });
  const choices = useQuery({
    queryKey: keys.reportTemplates("columns"),
    queryFn: ({ signal }) => api<Choice[]>("report-templates/columns", { signal }),
  });
  const [name, setName] = useState("");
  const [f, setF] = useState<Filters>({ ...EMPTY, when: "any" });
  const [cols, setCols] = useState<Column[]>([]);
  const [sort, setSort] = useState<string[]>([]);
  const [find, setFind] = useState("");
  const [deleting, setDeleting] = useState(false);
  useEffect(() => {
    if (!saved.data) return;
    setName(saved.data.name);
    setF(fromServer(saved.data.filters));
    setCols(saved.data.columns);
    setSort(saved.data.sort);
  }, [saved.data]);
  const set = (p: Partial<Filters>) => setF((x) => ({ ...x, ...p }));
  const fields = useQuery({
    queryKey: keys.answerFields(f.type),
    enabled: can("submissions.view") && many(f.type).length === 1,
    queryFn: ({ signal }) => api<AnswerField[]>("bookings/answer-fields", { query: { type: f.type }, signal }),
  });
  const byRef = useMemo(() => Object.fromEntries((choices.data ?? []).map((c) => [c.ref, c])), [choices.data]);
  // the picker reads like the forms: each form, then its pages and sections, in form order
  const groups = useMemo(() => {
    const words = find.toLowerCase();
    const out: { form: string; places: { place: string; list: Choice[] }[] }[] = [];
    for (const c of choices.data ?? []) {
      if (cols.some((x) => x.ref === c.ref) || !`${c.label} ${place(c)}`.toLowerCase().includes(words)) continue;
      let form = out.at(-1);
      if (form?.form !== c.form) out.push((form = { form: c.form, places: [] }));
      let at = form.places.at(-1);
      if (at?.place !== place(c)) form.places.push((at = { place: place(c), list: [] }));
      at.list.push(c);
    }
    return out;
  }, [choices.data, cols, find]);
  const sensors = useSensors(useSensor(PointerSensor), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const from = cols.findIndex((c) => c.ref === e.active.id);
    const to = cols.findIndex((c) => c.ref === e.over!.id);
    setCols(arrayMove(cols, from, to));
  };
  const save = useMutation({
    mutationFn: () => {
      const body = { name, columns: cols, filters: toServer(f), sort: sort.filter(Boolean) };
      return isNew
        ? api<ReportTemplate>("report-templates", { body })
        : api<ReportTemplate>(`report-templates/${id}`, { method: "PATCH", body: { ...body, row_version: saved.data?.row_version } });
    },
    onSuccess: (t) => {
      say("Report saved.");
      void refresh(keys.reportTemplates());
      if (isNew) nav(`/reports/${t.id}`, { replace: true });
    },
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: () => api(`report-templates/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      say("Report deleted.");
      void refresh(keys.reportTemplates());
      nav("/reports");
    },
    onError: fail,
  });
  if (saved.isError) return <LoadError error={saved.error} what="the report" onRetry={saved.refetch} />;
  if (choices.isError) return <LoadError error={choices.error} what="the columns" onRetry={choices.refetch} />;
  return (
    <>
      <PageHeader title={isNew ? "New report" : name || "Report"}>
        {!isNew && (
          <button className="danger" onClick={() => setDeleting(true)}>
            Delete
          </button>
        )}
        <button className="primary" disabled={save.isPending} onClick={() => save.mutate()}>
          Save
        </button>
      </PageHeader>
      <div className="card report-editor">
        <label className="field">
          <span>Name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Monthly expert pay" />
        </label>
        <p className="muted small">Bookings in the report (the dates are picked when you download)</p>
        <div className="filters">
          <FilterPicks f={f} set={set} stage={f.stage} setStage={(stage) => set({ stage })} />
          {can("submissions.view") && <AddAnswer f={f} fields={fields.data} onChange={(answers) => set({ answers })} />}
        </div>
        <AnswerRow f={f} rules={f.answers} fields={fields.data} set={set} />
        <div className="report-cols">
          <div className="report-pick">
            <input aria-label="Search questions" placeholder="Search questions" value={find} onChange={(e) => setFind(e.target.value)} />
            {/* a form or a page and section can come round again further down the list: keyed by place in it */}
            {groups.map((g, gi) => (
              <div key={gi} className="report-group">
                <p className="report-form">{g.form}</p>
                {g.places.map((pl, pi) => (
                  <div key={pi}>
                    {pl.place && <p className="muted small report-place">{pl.place}</p>}
                    {pl.list.map((c) => (
                      <button key={c.ref} className="link report-add" onClick={() => setCols([...cols, { ref: c.ref, header: c.label }])}>
                        + {c.label}
                        {c.files && <span className="muted"> (links)</span>}
                      </button>
                    ))}
                  </div>
                ))}
              </div>
            ))}
          </div>
          <div className="report-chosen" aria-label="Columns in the report">
            {cols.length === 0 && <p className="muted small">Add columns from the list.</p>}
            <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
              <SortableContext items={cols.map((c) => c.ref)} strategy={verticalListSortingStrategy}>
                {cols.map((c, i) => (
                  <Row
                    key={c.ref}
                    c={c}
                    choice={byRef[c.ref]}
                    onChange={(n) => setCols(cols.map((x, j) => (j === i ? n : x)))}
                    onRemove={() => {
                      setCols(cols.filter((x) => x.ref !== c.ref));
                      setSort(sort.filter((s) => s !== c.ref));
                    }}
                  />
                ))}
              </SortableContext>
            </DndContext>
          </div>
        </div>
        <div className="report-sort">
          <span className="muted">Sort by</span>
          {[0, 1].map((n) => (
            <select
              key={n}
              aria-label={n === 0 ? "Sort by" : "Then by"}
              value={sort[n] ?? ""}
              onChange={(e) => {
                const next = [...sort];
                next[n] = e.target.value;
                setSort(next.filter((x, j) => x || j < n).slice(0, 2));
              }}
            >
              <option value="">{n === 0 ? "Inspection date" : "Nothing"}</option>
              {cols.map((c) => (
                <option key={c.ref} value={c.ref}>
                  {c.header}
                </option>
              ))}
            </select>
          ))}
          <span className="muted small">Every cell is downloaded as text; photos and files as links.</span>
        </div>
      </div>
      {deleting && (
        <Confirm
          title={`Delete “${name}”?`}
          confirmLabel="Delete"
          danger
          onConfirm={() => remove.mutate()}
          onCancel={() => setDeleting(false)}
        >
          The report template goes; files already downloaded stay where they are.
        </Confirm>
      )}
    </>
  );
}
