import { Filter, LayoutGrid, List, Plus, X } from "lucide-react";
import { Fragment, useEffect, useState, type ReactNode } from "react";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, type Page } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import { shownStage, STAGE_LABEL, STAGE_TONE, useInspectionTypes, useLabels, useListItems, useTypeLabels } from "../../api/labels";
import type { Booking, User } from "../../api/types";
import { useAuth } from "../../auth";
import { allowedActions } from "../../lib/actions";
import { DATES, dateRange, useCount, viewQuery, type View, type When } from "../../lib/bookingViews";
import { useDebounced } from "../../lib/useDebounced";
import { fmtDay, fmtSlot } from "../../lib/format";
import { loadJSON, saveJSON } from "../../lib/store";
import { fmtMinutes } from "../../lib/timing";
import { ExpertCell } from "../../ui/ExpertCell";
import { Confirm, Empty, LoadError, PageHeader, Pill, useToast } from "../../ui/kit";
import { MoreMenu } from "../../ui/Menu";
import { MultiPick, usePopover } from "../../ui/MultiPick";
import { Actions } from "./booking/Actions";
import { keys } from "../../api/keys";

/** Admin may delete any booking; Ops only one that is still an untouched draft. */
export function canDelete(role: string, stage: string): boolean {
  return role === "admin" || stage === "draft";
}

export type Filters = {
  search: string;
  city: string;
  expert: string;
  type: string;
  stage: string;
  when: When;
  date_from: string; // a custom range's ends
  date_to: string;
  answers: AnswerPair[]; // [question, "answer,answer"]: each matches any of its answers
  match: "all" | "any"; // the questions: every one must match, or just one
};
export type AnswerPair = [string, string];
export const EMPTY: Filters = {
  search: "",
  city: "",
  expert: "",
  type: "",
  stage: "",
  when: "today",
  date_from: "",
  date_to: "",
  answers: [],
  match: "all",
};
/** A field Bookings can be filtered by (server: bookings/answer-fields). */
export type AnswerField = { field: string; label: string; type: string; form: string; options: { value: string; label: string }[] };
export const NOT_FILLED = "__none__";

// Tabs are status filters only; the Date filter is separate and applies to every tab and count.
const VIEWS: { id: View; label: string; counted?: boolean; perm?: string }[] = [
  { id: "all", label: "All", counted: true },
  { id: "unassigned", label: STAGE_LABEL.draft!, counted: true },
  { id: "checked_in", label: STAGE_LABEL.checked_in!, counted: true },
  { id: "in_progress", label: STAGE_LABEL.in_progress!, counted: true },
  { id: "uploading", label: STAGE_LABEL.submitted!, counted: true },
  { id: "upcoming", label: "Upcoming", counted: true },
  { id: "completed", label: STAGE_LABEL.completed!, counted: true },
  { id: "late", label: "Arrived late", counted: true, perm: "bookings.review_timing" },
  { id: "quick", label: "Too quick", counted: true, perm: "bookings.review_timing" },
];
/** The red pills a row gets for a late arrival or a too-quick job ("Late 40 min", "Too quick 25 min"). */
export function timingPills(b: Booking): string[] {
  const t = b.timing;
  return t
    ? [...(t.late ? [`Late ${fmtMinutes(t.late_minutes)}`] : []), ...(t.quick ? [`Too quick ${fmtMinutes(t.duration_minutes)}`] : [])]
    : [];
}
const BOARD: string[] = ["draft", "assigned", "checked_in", "in_progress", "submitted", "completed", "cancelled"];

function ViewTab({ v, on, onPick, own }: { v: (typeof VIEWS)[number]; on: boolean; onPick: () => void; own: Record<string, string> }) {
  const n = useCount({ ...own, ...viewQuery(v.id) }); // the person's filters apply to the numbers too
  return (
    <button role="tab" aria-selected={on} className={on ? "on" : ""} onClick={onPick}>
      {v.label}
      {v.counted && n !== undefined && (
        <span className={`count-pill${(v.id === "unassigned" || v.id === "late" || v.id === "quick") && n > 0 ? " warn" : ""}`}>{n}</span>
      )}
    </button>
  );
}

/** Pick one question and the answers to match (any of them). Questions already used elsewhere are
 *  left out. It needs exactly one Type: each type has its own questions. */
function AnswerEditor({
  types,
  fields,
  used,
  pair,
  onChange,
  fixed,
}: {
  types: string[];
  fields: AnswerField[] | undefined;
  used: string[];
  pair: AnswerPair;
  onChange: (pair: AnswerPair) => void;
  fixed?: boolean; // a chip's question stays; only its answers change
}) {
  const [find, setFind] = useState("");
  if (types.length !== 1)
    return (
      <p className="muted small">
        {types.length ? "Pick just one Type: each type has its own questions." : "Pick a Type first: each type has its own questions."}
      </p>
    );
  if (fields?.length === 0) return <p className="muted small">This type has no questions to filter by.</p>;
  const [field, value] = pair;
  const q = fields?.find((a) => a.field === field);
  const values = many(value);
  const flip = (v: string) => onChange([field, (values.includes(v) ? values.filter((x) => x !== v) : [...values, v]).join(",")]);
  return (
    <>
      {fixed ? (
        <strong className="small">{q?.label ?? field}</strong>
      ) : (
        <select aria-label="Question" value={field} onChange={(e) => onChange([e.target.value, ""])}>
          <option value="">Pick a question</option>
          {(fields ?? [])
            .filter((a) => a.field === field || !used.includes(a.field))
            .map((a) => (
              <option key={a.field} value={a.field}>
                {a.label}
              </option>
            ))}
        </select>
      )}
      {q && q.options.length > 8 && (
        <input aria-label="Find an answer" placeholder="Find…" value={find} onChange={(e) => setFind(e.target.value)} />
      )}
      {q && (
        <div className="pick-list" role="group" aria-label="Answers to match">
          {[...q.options, { value: NOT_FILLED, label: "Not filled" }]
            .filter((o) => !find || values.includes(o.value) || o.label.toLowerCase().includes(find.toLowerCase()))
            .map((o) => (
              <label key={o.value}>
                <input type="checkbox" checked={values.includes(o.value)} onChange={() => flip(o.value)} />
                {o.label}
              </label>
            ))}
        </div>
      )}
    </>
  );
}

/** One answer filter as a chip: "Tyres is Critical or Major". Click to change it, × to remove it. */
function AnswerChip({ label, editor, onRemove }: { label: string; editor: ReactNode; onRemove: () => void }) {
  const [open, setOpen, box] = usePopover();
  return (
    <span className="answer-pick" ref={box}>
      <span className="filter-chip">
        <button className="link" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
          {label}
        </button>
        <button className="icon-only" aria-label={`Remove ${label}`} onClick={onRemove}>
          <X size={13} aria-hidden />
        </button>
      </span>
      {open && (
        <div className="filter-pop pick-pop" role="dialog" aria-label={`Change ${label}`}>
          {editor}
        </div>
      )}
    </span>
  );
}

/** "+ Answer": a new answer filter. It joins the list once one answer is ticked (and leaves it
 *  again if every tick is taken off before the pop-over closes). */
export function AddAnswer({
  f,
  fields,
  onChange,
}: {
  f: Filters;
  fields: AnswerField[] | undefined;
  onChange: (answers: AnswerPair[]) => void;
}) {
  const [open, setOpen, box] = usePopover();
  const [draft, setDraft] = useState<AnswerPair>(["", ""]);
  const [at, setAt] = useState<number | null>(null); // where the draft sits in the list, once in
  useEffect(() => {
    if (!open) {
      setDraft(["", ""]);
      setAt(null);
    }
  }, [open]);
  const change = (pair: AnswerPair) => {
    setDraft(pair);
    const list = [...f.answers];
    if (at === null && pair[1]) {
      setAt(list.length);
      onChange([...list, pair]);
    } else if (at !== null && pair[1]) {
      list[at] = pair;
      onChange(list);
    } else if (at !== null) {
      list.splice(at, 1);
      setAt(null);
      onChange(list);
    }
  };
  return (
    <span className="answer-pick" ref={box}>
      <button className="filter-add" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Plus size={13} aria-hidden /> Answer
      </button>
      {open && (
        <div className="filter-pop" role="dialog" aria-label="Filter by an answer">
          <AnswerEditor
            types={many(f.type)}
            fields={fields}
            used={f.answers.filter((_, i) => i !== at).map(([q]) => q)}
            pair={draft}
            onChange={change}
          />
        </div>
      )}
    </span>
  );
}

/** The City, Type, Expert and Stage pickers of the bookings list (also a Reports template's filters). */
export function FilterPicks({
  f,
  set,
  stage,
  setStage,
}: {
  f: Filters;
  set: (p: Partial<Filters>) => void;
  stage: string;
  setStage: (stage: string) => void;
}) {
  const experts = useList<User>(keys.users(), "users", { role: "expert" });
  const cities = useListItems("city");
  const types = useInspectionTypes();
  return (
    <>
      <MultiPick
        label="City"
        all="All cities"
        options={(cities.data ?? []).map((c) => ({ value: c.key, label: c.label }))}
        value={many(f.city)}
        onChange={(v) => set({ city: v.join(",") })}
      />
      <MultiPick
        label="Type"
        all="All types"
        options={types.map((c) => ({ value: c.key, label: c.label }))}
        value={many(f.type)}
        onChange={(v) => set({ type: v.join(","), answers: [] })}
      />
      <MultiPick
        label="Expert"
        all="All experts"
        options={(experts.data ?? []).map((u) => ({ value: String(u.id), label: u.name || u.username }))}
        value={many(f.expert)}
        onChange={(v) => set({ expert: v.join(",") })}
      />
      <MultiPick
        label="Stage"
        all="All stages"
        options={Object.entries(STAGE_LABEL).map(([k, l]) => ({ value: k, label: l }))}
        value={many(stage)}
        onChange={(v) => setStage(v.join(","))}
      />
    </>
  );
}

/** The answer filters as chips, with Match all / any once there are two. */
export function AnswerRow({
  f,
  rules,
  fields,
  set,
}: {
  f: Filters;
  rules: AnswerPair[];
  fields: AnswerField[] | undefined;
  set: (p: Partial<Filters>) => void;
}) {
  const { answers, match } = f;
  if (rules.length === 0) return null;
  return (
    <div className="answer-row" aria-label="Answer filters">
      {rules.length > 1 && (
        <span className="seg sm" role="group" aria-label="Match">
          <button aria-pressed={match === "all"} onClick={() => set({ match: "all" })}>
            Match all
          </button>
          <button aria-pressed={match === "any"} onClick={() => set({ match: "any" })}>
            Match any
          </button>
        </span>
      )}
      {rules.map((pair, i) => (
        <Fragment key={pair[0]}>
          {i > 0 && <span className="muted small">{match === "all" ? "and" : "or"}</span>}
          <AnswerChip
            label={answerWords(fields, pair)}
            onRemove={() => set({ answers: answers.filter((x) => x[0] !== pair[0]) })}
            editor={
              <AnswerEditor
                types={many(f.type)}
                fields={fields}
                used={rules.filter((x) => x[0] !== pair[0]).map(([q]) => q)}
                pair={pair}
                fixed
                onChange={(p) =>
                  set({ answers: p[1] ? answers.map((x) => (x[0] === pair[0] ? p : x)) : answers.filter((x) => x[0] !== pair[0]) })
                }
              />
            }
          />
        </Fragment>
      ))}
    </div>
  );
}

/** A filter that may hold several values keeps them comma-joined ("delhi,noida"), as the server reads them. */
export const many = (s: string) => (s ? s.split(",") : []);
/** "Tyres is Critical or Major", "Payment verified? is Not filled": one answer filter in words. */
function answerWords(fields: AnswerField[] | undefined, [field, value]: AnswerPair): string {
  const q = fields?.find((a) => a.field === field);
  const said = many(value)
    .map((v) => (v === NOT_FILLED ? "Not filled" : (q?.options.find((o) => o.value === v)?.label ?? v)))
    .join(" or ");
  return `${q?.label ?? field} is ${said}`;
}

/** Filters saved before several answers were allowed held one answer and value. */
function saved(f: Filters & { answer?: string; value?: string }): Filters {
  const { answer, value, ...rest } = f;
  return { ...rest, answers: rest.answers ?? (answer && value ? [[answer, value]] : []), match: rest.match ?? "all" };
}

/** Every booking: saved views as tabs, one row of filters (remembered per person), a list or a board. */
export function Bookings() {
  const { me, can } = useAuth();
  const nav = useNavigate();
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const [sp, setSp] = useSearchParams();
  const asked = sp.get("view") as View | null;
  const view: View = !asked || asked === "today" ? "all" : asked; // ?view=today: an old link, now All + Date Today
  const key = `vayu:bookings:${me?.id}`;
  // Arriving from a number on Today (?all=1) shows exactly what that number counted: saved filters are set aside.
  // The Date starts at Today on every visit (a search looks at any time); it is not remembered.
  const [f, setF] = useState<Filters>(() => ({
    ...EMPTY,
    ...(sp.get("all") ? EMPTY : saved(loadJSON<Filters & { answer?: string; value?: string }>(key, EMPTY))),
    search: sp.get("search") ?? "",
    when: DATES.some(([k]) => k === sp.get("when"))
      ? (sp.get("when") as When)
      : sp.get("date_from") || sp.get("date_to")
        ? "custom"
        : sp.get("search")
          ? "any"
          : "today",
    date_from: sp.get("date_from") ?? "",
    date_to: sp.get("date_to") ?? "",
    ...(sp.get("stage") ? { stage: sp.get("stage")! } : {}),
  }));
  const [layout, setLayout] = useState<"list" | "board">(() => loadJSON(`${key}:layout`, "list"));
  const [page, setPage] = useState(1);
  const [acting, setActing] = useState<{ kind: "assign" | "reschedule" | "cancel"; b: Booking } | null>(null);
  const [deleting, setDeleting] = useState<Booking | null>(null);
  useEffect(() => saveJSON(key, { ...f, search: "", when: "today", date_from: "", date_to: "" }), [key, f]);
  useEffect(() => saveJSON(`${key}:layout`, layout), [key, layout]);
  const urlSearch = sp.get("search");
  useEffect(() => {
    if (urlSearch !== null) {
      setF((x) => ({ ...x, search: urlSearch, when: "any" }));
      setPage(1);
    }
  }, [urlSearch]);
  const set = (p: Partial<Filters>) => {
    setF({ ...f, ...p });
    setPage(1);
  };
  // the Stage filter shows the tab's own stage; changing it moves to All with that stage
  const fixedStage = viewQuery(view).stage;
  const stageShown = fixedStage ?? f.stage;
  const setStage = (stage: string) => {
    set({ stage });
    if (fixedStage !== undefined) setSp({ view: "all" });
  };
  const pick = (v: View) => {
    setSp(v === "all" ? {} : { view: v });
    setPage(1);
  };
  // typing in the filter asks the server once it pauses, not on every key (F-085)
  const search = useDebounced(f.search, 250);
  const { when, date_from, date_to, answers, match, ...rest } = f;
  // answer filters count only with exactly one type (each type has its own questions), for someone
  // who may see answers, and only questions and answers that still exist: a saved filter whose
  // form changed since is dropped quietly instead of making the server refuse the whole list
  const answerFields = useQuery({
    queryKey: keys.answerFields(f.type),
    enabled: can("submissions.view") && many(f.type).length === 1,
    queryFn: ({ signal }) => api<AnswerField[]>("bookings/answer-fields", { query: { type: f.type }, signal }),
  });
  const rules: AnswerPair[] = (answerFields.data ?? []).length
    ? answers.flatMap(([q, v]): AnswerPair[] => {
        const known = answerFields.data!.find((a) => a.field === q);
        const kept = many(v).filter((x) => x === NOT_FILLED || known?.options.some((o) => o.value === x));
        return known && kept.length ? [[q, kept.join(",")]] : [];
      })
    : [];
  const own = Object.fromEntries(
    Object.entries({
      ...rest,
      search,
      ...dateRange(when, { from: date_from, to: date_to }),
      ...(rules.length ? { answers: JSON.stringify(rules), ...(rules.length > 1 ? { match } : {}) } : {}),
    }).filter(([, v]) => v !== ""),
  );
  // soonest first when looking ahead; the server's own order otherwise
  const ahead = view === "all" && ["today", "tomorrow", "next7"].includes(when) ? { order: "schedule" } : {};
  const query = { ...own, ...ahead, ...viewQuery(view), page };
  // a new filter keeps the rows on screen until its answer arrives (no flash, an open menu stays put)
  const q = useQuery({
    queryKey: keys.bookings("page", query),
    queryFn: ({ signal }) => api<Page<Booking>>("bookings", { query, signal }),
    placeholderData: keepPreviousData,
  });
  const experts = useList<User>(keys.users(), "users", { role: "expert" });
  const cities = useListItems("city");
  const types = useInspectionTypes();
  const car = useLabels("car_make_model");
  const city = useLabels("city");
  const type = useTypeLabels();
  const remove = useMutation({
    mutationFn: (b: Booking) => api(`bookings/${b.id}`, { method: "DELETE" }),
    onSuccess: () => {
      setDeleting(null);
      say("Booking deleted.");
      void refresh(keys.bookings());
    },
    onError: (e) => {
      setDeleting(null);
      fail(e);
    },
  });
  const rows = q.data?.results ?? [];
  // the server's page size: a full page has more after it; the last page follows full ones (F-036)
  const size = !q.data ? 0 : q.data.next || page === 1 ? rows.length : Math.round((q.data.count - rows.length) / (page - 1));
  const filtered = Object.keys(own).some((k) => k !== "search" && !(when === "today" && k.startsWith("date_")));
  // every filter that hides bookings, said in words, each with its own ×: easy to see what is on
  const words = (v: string, find: (x: string) => string | undefined) =>
    many(v)
      .map((x) => find(x) ?? x)
      .join(", ");
  const tab = VIEWS.find((v) => v.id === view);
  const applied = [
    // the tab is a status filter too (Unassigned, Upcoming...): its × goes back to All
    view !== "all" && tab && { key: "tab", label: tab.label, clear: () => pick("all") },
    f.search && { key: "search", label: `“${f.search}”`, clear: () => set({ search: "" }) },
    f.city && { key: "city", label: words(f.city, (x) => cities.data?.find((c) => c.key === x)?.label), clear: () => set({ city: "" }) },
    f.type && {
      key: "type",
      label: words(f.type, (x) => types.find((t) => t.key === x)?.label),
      clear: () => set({ type: "", answers: [] }),
    },
    f.expert && {
      key: "expert",
      label: words(f.expert, (x) => {
        const u = experts.data?.find((e) => String(e.id) === x);
        return u && (u.name || u.username);
      }),
      clear: () => set({ expert: "" }),
    },
    !fixedStage && f.stage && { key: "stage", label: words(f.stage, (x) => STAGE_LABEL[x]), clear: () => set({ stage: "" }) },
    when !== "any" && {
      key: "date",
      label:
        when === "custom"
          ? [date_from && `from ${fmtDay(date_from)}`, date_to && `to ${fmtDay(date_to)}`].filter(Boolean).join(" ") || "Custom range"
          : DATES.find(([k]) => k === when)![1],
      clear: () => set({ when: "any", date_from: "", date_to: "" }),
    },
    rules.length > 0 && {
      key: "answers",
      label:
        rules.length === 1 ? answerWords(answerFields.data, rules[0]!) : `${rules.length} answers (${match === "all" ? "all" : "any"})`,
      clear: () => set({ answers: [] }),
    },
  ].filter((a): a is { key: string; label: string; clear: () => void } => !!a && !!a.label);
  const everything = useCount({}); // every booking, no tab, no filter: "Showing 3 of 37"
  const menu = (b: Booking) => {
    const allowed = allowedActions(b, can);
    return [
      { label: "Open booking", onClick: () => nav(`/booking/${b.id}`) },
      {
        label: b.assigned_expert ? "Reassign expert" : "Assign expert",
        onClick: () => setActing({ kind: "assign", b }),
        hidden: !allowed.has("assign"),
      },
      { label: "Reschedule", onClick: () => setActing({ kind: "reschedule", b }), hidden: !allowed.has("reschedule") },
      { label: "Cancel booking…", danger: true, onClick: () => setActing({ kind: "cancel", b }), hidden: !allowed.has("cancel") },
      {
        label: "Delete…",
        danger: true,
        onClick: () => setDeleting(b),
        hidden: !(can("bookings.delete") && canDelete(me?.role ?? "", b.stage)),
      },
    ];
  };
  const assignBtn = (b: Booking) =>
    can("bookings.assign") && b.stage === "draft" ? (
      <button
        className="sm assign-btn"
        onClick={(e) => {
          e.stopPropagation();
          setActing({ kind: "assign", b });
        }}
      >
        Assign expert
      </button>
    ) : (
      <ExpertCell id={b.assigned_expert} experts={experts.data ?? []} />
    );
  return (
    <>
      {/* no count by the title: each tab carries its own, so the selected tab's number is this list */}
      <PageHeader title="Bookings">
        <div className="seg" role="group" aria-label="Layout">
          <button aria-pressed={layout === "list"} onClick={() => setLayout("list")}>
            <List size={14} aria-hidden /> List
          </button>
          <button aria-pressed={layout === "board"} onClick={() => setLayout("board")}>
            <LayoutGrid size={14} aria-hidden /> Board
          </button>
        </div>
        {can("bookings.create") && (
          <button className="primary" onClick={() => nav("/booking/new")}>
            <Plus size={15} aria-hidden /> New booking
          </button>
        )}
      </PageHeader>
      <div className="tabs tabs-one-line" role="tablist" aria-label="Views">
        {VIEWS.filter((v) => !v.perm || can(v.perm)).map((v) => (
          <ViewTab key={v.id} v={v} on={view === v.id} onPick={() => pick(v.id)} own={own} />
        ))}
      </div>
      <div className="filters">
        <input
          aria-label="Filter bookings"
          className={`filter-search${f.search ? " set" : ""}`}
          placeholder="Filter: booking ID, customer, phone, chassis"
          value={f.search}
          onChange={(e) => {
            // a search looks for one booking: any day, any status
            set({ search: e.target.value, ...(e.target.value && !f.search ? { when: "any" as const } : {}) });
            if (e.target.value && view !== "all") setSp({ view: "all" });
          }}
        />
        <FilterPicks f={f} set={set} stage={stageShown} setStage={setStage} />
        <select
          aria-label="Date"
          className={when !== "any" ? "set" : ""}
          value={when}
          onChange={(e) => set({ when: e.target.value as When })}
        >
          <option value="any">Any date</option>
          <optgroup label="Dates">
            {DATES.filter(([k]) => k !== "any").map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </optgroup>
        </select>
        {when === "custom" && (
          <label className="date-range">
            <span className="sr-only">From</span>
            <input aria-label="From" type="date" value={date_from} onChange={(e) => set({ date_from: e.target.value })} />
            <span>to</span>
            <input aria-label="To" type="date" value={date_to} onChange={(e) => set({ date_to: e.target.value })} />
          </label>
        )}
        {can("submissions.view") && <AddAnswer f={f} fields={answerFields.data} onChange={(a) => set({ answers: a })} />}
      </div>
      <AnswerRow f={f} rules={rules} fields={answerFields.data} set={set} />
      {applied.length > 0 && (
        <div className="filters-on" role="status" aria-label="Filters on">
          <Filter size={14} aria-hidden />
          <span>
            Showing {q.data?.count ?? "…"}
            {everything !== undefined && ` of ${everything}`} bookings:
          </span>
          {applied.map((a) => (
            <span key={a.key} className="filter-chip">
              {a.label}
              <button className="icon-only" aria-label={`Remove ${a.label}`} onClick={a.clear}>
                <X size={13} aria-hidden />
              </button>
            </span>
          ))}
          <button
            className="link"
            onClick={() => {
              setF({ ...EMPTY, when: "any" });
              pick("all"); // the tab is a filter too
            }}
          >
            Clear all
          </button>
        </div>
      )}
      {layout === "board" && q.data?.next && (
        <p className="muted small">
          The board shows the first {rows.length} of {q.data.count}. Narrow the filters, or use List to page through them all.
        </p>
      )}
      {layout === "list" ? (
        <div className="table-card">
          <table className="rows">
            <thead>
              <tr>
                <th>Booking</th>
                <th>Car</th>
                <th>When</th>
                <th className="opt">Where</th>
                <th>Expert</th>
                <th>Status</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((b) => (
                <tr key={b.id} className="click" onClick={() => nav(`/booking/${b.id}`)}>
                  <td>
                    <Link to={`/booking/${b.id}`} className="cell-main" onClick={(e) => e.stopPropagation()}>
                      {b.booking_id}
                    </Link>
                    <div className="cell-sub">{String(b.answers.customer_name ?? "")}</div>
                  </td>
                  <td>
                    <div>{car(b.answers.car_make_model)}</div>
                    <div className="cell-sub">{type(b.inspection_type)}</div>
                  </td>
                  <td className="nowrap">{fmtSlot(b.answers.inspection_date, b.answers.inspection_time) || "—"}</td>
                  <td className="opt">{city(b.answers.city)}</td>
                  <td>{assignBtn(b)}</td>
                  <td>
                    <Pill tone={STAGE_TONE[shownStage(b)]}>{STAGE_LABEL[shownStage(b)] ?? b.stage}</Pill>
                    {b.conflict && (
                      <>
                        {" "}
                        <Pill tone="bad">Conflict</Pill>
                      </>
                    )}
                    {timingPills(b).map((t) => (
                      <Fragment key={t}>
                        {" "}
                        <Pill tone="warn">{t}</Pill>
                      </Fragment>
                    ))}
                  </td>
                  <td style={{ textAlign: "right" }}>
                    <MoreMenu label={`Actions for ${b.booking_id}`} items={menu(b)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {q.isError && <LoadError error={q.error} what="bookings" onRetry={q.refetch} />}
          {q.data && rows.length === 0 && (
            <Empty title="No bookings here">
              {filtered || f.search
                ? "Nothing matches these filters."
                : when === "today"
                  ? "Nothing here for today. Change the Date filter to see other days."
                  : "Nothing in this view right now."}
            </Empty>
          )}
          {q.data && (q.data.next || q.data.previous) && (
            <div className="table-foot">
              <span className="muted grow">
                {(page - 1) * size + 1}–{(page - 1) * size + rows.length} of {q.data.count}
              </span>
              <button className="sm" disabled={!q.data.previous} onClick={() => setPage(page - 1)}>
                Previous
              </button>
              <button className="sm" disabled={!q.data.next} onClick={() => setPage(page + 1)}>
                Next
              </button>
            </div>
          )}
        </div>
      ) : (
        <div className="board">
          {BOARD.filter((s) => ((view === "all" || view === "upcoming") && s !== "cancelled") || rows.some((b) => shownStage(b) === s)).map(
            (s) => {
              const col = rows.filter((b) => shownStage(b) === s);
              return (
                <section key={s} className="board-col" aria-label={STAGE_LABEL[s]}>
                  <h3>
                    <Pill tone={STAGE_TONE[s]}>{STAGE_LABEL[s]}</Pill> <span className="muted small">{col.length}</span>
                  </h3>
                  {col.map((b) => (
                    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- a bigger mouse target; the booking link inside is the keyboard path
                    <div key={b.id} className="board-card" onClick={() => nav(`/booking/${b.id}`)}>
                      <div className="bar" style={{ margin: 0 }}>
                        <Link to={`/booking/${b.id}`} className="cell-main grow" onClick={(e) => e.stopPropagation()}>
                          {b.booking_id}
                        </Link>
                        <MoreMenu label={`Actions for ${b.booking_id}`} items={menu(b)} />
                      </div>
                      <div className="small">{String(b.answers.customer_name ?? "")}</div>
                      <div className="cell-sub">
                        {car(b.answers.car_make_model)} · {fmtSlot(b.answers.inspection_date, b.answers.inspection_time)}
                      </div>
                      <div style={{ marginTop: 6 }}>{assignBtn(b)}</div>
                    </div>
                  ))}
                  {col.length === 0 && <p className="muted small">None</p>}
                </section>
              );
            },
          )}
        </div>
      )}
      {acting && (
        <Actions
          kind={acting.kind}
          booking={acting.b}
          experts={experts.data ?? []}
          onClose={() => setActing(null)}
          fail={fail}
          onDone={() => {
            setActing(null);
            say("Done.");
            void refresh(keys.bookings());
          }}
        />
      )}
      {deleting && (
        <Confirm
          title={`Delete ${deleting.booking_id}?`}
          danger
          confirmLabel="Delete booking"
          busy={remove.isPending}
          onCancel={() => setDeleting(null)}
          onConfirm={() => remove.mutate(deleting)}
        >
          <p>
            The booking{deleting.stage === "draft" ? "" : " and everything recorded on it"} is removed for good. This cannot be undone and
            is written to the audit log.
          </p>
          {me?.role !== "admin" && (
            <p className="muted small">
              Ops can only delete a draft that nobody has worked on. To stop a booking that is under way, cancel it instead.
            </p>
          )}
        </Confirm>
      )}
    </>
  );
}
