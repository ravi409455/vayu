/** The bookings list's filters (city, type, expert, stage, answers), shared by the Bookings page
 *  and the Reports editor. */
import { Filter, Plus, X } from "lucide-react";
import { Fragment, useEffect, useState, type ReactNode } from "react";
import { useList } from "../api/hooks";
import { STAGE_LABEL, useInspectionTypes, useListItems } from "../api/labels";
import type { User } from "../api/types";
import { type When } from "../lib/bookingViews";
import { MultiPick, usePopover } from "./MultiPick";
import { keys } from "../api/keys";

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
  mine?: string; // "1": only bookings whose Lead owner is me (a dashboard's Mine)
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
export function answerWords(fields: AnswerField[] | undefined, [field, value]: AnswerPair): string {
  const q = fields?.find((a) => a.field === field);
  const said = many(value)
    .map((v) => (v === NOT_FILLED ? "Not filled" : (q?.options.find((o) => o.value === v)?.label ?? v)))
    .join(" or ");
  return `${q?.label ?? field} is ${said}`;
}

/** Filters saved before several answers were allowed held one answer and value. */
