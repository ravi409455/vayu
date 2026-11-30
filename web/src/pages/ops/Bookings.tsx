import { Filter, LayoutGrid, List, Plus, X } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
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
  answer: string;
  value: string;
};
export const EMPTY: Filters = {
  search: "",
  city: "",
  expert: "",
  type: "",
  stage: "",
  when: "today",
  date_from: "",
  date_to: "",
  answer: "",
  value: "",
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

/** "+ Answer": a small button whose pop-over picks a question and its answer (a Type first: each
 *  type has its own questions). A picked answer shows as a chip; its × removes it. */
function AnswerPicker({
  f,
  fields,
  picked,
  onChange,
}: {
  f: Filters;
  fields: AnswerField[] | undefined;
  picked: AnswerField | undefined;
  onChange: (p: Partial<Filters>) => void;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const said = f.value === NOT_FILLED ? "Not filled" : picked?.options.find((o) => o.value === f.value)?.label;
  return (
    <span className="answer-pick" ref={box}>
      {picked && said ? (
        <span className="filter-chip">
          <button className="link" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
            {picked.label} is {said}
          </button>
          <button className="icon-only" aria-label="Remove the answer filter" onClick={() => onChange({ answer: "", value: "" })}>
            <X size={13} aria-hidden />
          </button>
        </span>
      ) : (
        <button className="filter-add" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Plus size={13} aria-hidden /> Answer
        </button>
      )}
      {open && (
        <div className="filter-pop" role="dialog" aria-label="Filter by an answer">
          {!f.type ? (
            <p className="muted small">Pick a Type first: each type has its own questions.</p>
          ) : fields?.length === 0 ? (
            <p className="muted small">This type has no questions to filter by.</p>
          ) : (
            <>
              <select aria-label="Answer" value={f.answer} onChange={(e) => onChange({ answer: e.target.value, value: "" })}>
                <option value="">Pick a question</option>
                {(fields ?? []).map((a) => (
                  <option key={a.field} value={a.field}>
                    {a.label}
                  </option>
                ))}
              </select>
              {picked && (
                <select
                  aria-label="Answer value"
                  value={f.value}
                  onChange={(e) => {
                    onChange({ value: e.target.value });
                    if (e.target.value) setOpen(false);
                  }}
                >
                  <option value="">Pick an answer</option>
                  {picked.options.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                  <option value={NOT_FILLED}>Not filled</option>
                </select>
              )}
            </>
          )}
        </div>
      )}
    </span>
  );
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
    ...(sp.get("all") ? EMPTY : loadJSON<Filters>(key, EMPTY)),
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
  // an answer filter counts only once its value is chosen too
  // typing in the filter asks the server once it pauses, not on every key (F-085)
  const search = useDebounced(f.search, 250);
  const { when, date_from, date_to, ...rest } = f;
  const own = Object.fromEntries(
    Object.entries({ ...rest, search, ...dateRange(when, { from: date_from, to: date_to }) }).filter(
      ([k, v]) => v !== "" && !((k === "answer" || k === "value") && !(f.type && f.answer && f.value)),
    ),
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
  // an answer is picked once a type is: only that type's questions (plus check-in and wrap-up)
  const answerFields = useQuery({
    queryKey: keys.answerFields(f.type),
    enabled: can("submissions.view") && !!f.type,
    queryFn: ({ signal }) => api<AnswerField[]>("bookings/answer-fields", { query: { type: f.type }, signal }),
  });
  const picked = f.type ? (answerFields.data ?? []).find((a) => a.field === f.answer) : undefined;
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
  const said = f.value === NOT_FILLED ? "Not filled" : picked?.options.find((o) => o.value === f.value)?.label;
  const applied = [
    f.search && { key: "search", label: `“${f.search}”`, clear: () => set({ search: "" }) },
    f.city && { key: "city", label: cities.data?.find((c) => c.key === f.city)?.label ?? f.city, clear: () => set({ city: "" }) },
    f.type && {
      key: "type",
      label: types.find((t) => t.key === f.type)?.label ?? f.type,
      clear: () => set({ type: "", answer: "", value: "" }),
    },
    f.expert && {
      key: "expert",
      label: (() => {
        const u = experts.data?.find((x) => String(x.id) === f.expert);
        return u ? u.name || u.username : "Expert";
      })(),
      clear: () => set({ expert: "" }),
    },
    !fixedStage && f.stage && { key: "stage", label: STAGE_LABEL[f.stage] ?? f.stage, clear: () => set({ stage: "" }) },
    when !== "any" && {
      key: "date",
      label:
        when === "custom"
          ? [date_from && `from ${fmtDay(date_from)}`, date_to && `to ${fmtDay(date_to)}`].filter(Boolean).join(" ") || "Custom range"
          : DATES.find(([k]) => k === when)![1],
      clear: () => set({ when: "any", date_from: "", date_to: "" }),
    },
    picked && said && { key: "answer", label: `${picked.label} is ${said}`, clear: () => set({ answer: "", value: "" }) },
  ].filter((a): a is { key: string; label: string; clear: () => void } => !!a && !!a.label);
  const everything = useCount(viewQuery(view)); // the tab with no filters at all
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
        <select aria-label="City" className={f.city ? "set" : ""} value={f.city} onChange={(e) => set({ city: e.target.value })}>
          <option value="">All cities</option>
          <optgroup label="Cities">
            {(cities.data ?? []).map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
              </option>
            ))}
          </optgroup>
        </select>
        <select
          aria-label="Type"
          className={f.type ? "set" : ""}
          value={f.type}
          onChange={(e) => set({ type: e.target.value, answer: "", value: "" })}
        >
          <option value="">All types</option>
          <optgroup label="Types">
            {types.map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
              </option>
            ))}
          </optgroup>
        </select>
        <select aria-label="Expert" className={f.expert ? "set" : ""} value={f.expert} onChange={(e) => set({ expert: e.target.value })}>
          <option value="">All experts</option>
          <optgroup label="Experts">
            {(experts.data ?? []).map((u) => (
              <option key={u.id} value={u.id}>
                {u.name || u.username}
              </option>
            ))}
          </optgroup>
        </select>
        <select aria-label="Stage" className={stageShown ? "set" : ""} value={stageShown} onChange={(e) => setStage(e.target.value)}>
          <option value="">All stages</option>
          <optgroup label="Stages">
            {Object.entries(STAGE_LABEL).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </optgroup>
        </select>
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
        {can("submissions.view") && <AnswerPicker f={f} fields={answerFields.data} picked={picked} onChange={(p) => set(p)} />}
      </div>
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
          <button className="link" onClick={() => setF({ ...EMPTY, when: "any" })}>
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
