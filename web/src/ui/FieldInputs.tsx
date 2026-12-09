/** One input per field type, and the field wrapper (label, help, error) the renderer draws. */
import { ChevronDown, MapPin } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchAll } from "../api/hooks";
import { ist } from "../lib/format";
import { useInspectionTypes, useListItems } from "../api/labels";
import type { FormField, MasterList, Option, User } from "../api/types";
import { Field } from "./kit";
import { keys } from "../api/keys";
import type { RenderProps } from "./FormRenderer";
import { MediaField } from "./MediaField";
import { sourcesOf } from "../lib/formSpec";
import { CalcOutcome } from "./Calc";
import { AnswerValue } from "./AnswerSheet";
import { Thumb } from "./MediaThumb";
import { MediaViewer } from "./PreviewMedia";
import { usePopover } from "./MultiPick";
import { MEDIA_TYPES, optionTone } from "../lib/fieldTypes";
import type { Outcome } from "../rules/formula";

/** Another form's answer, read-only: the source question's own reader (photos, text, …). */
function ShownAnswer({ f, p }: { f: FormField; p: RenderProps }) {
  const ref = String(f.config.source ?? "");
  const [ns, key] = ref.split(".") as [string, string];
  // this form's own questions are read live, as they are being answered
  const own = ns === p.kind;
  // a question hidden from this person never reaches the browser, so it can't be a source here
  const source = p.sources?.[ref] ?? (own ? sourcesOf({ [ns]: p.tree })[ref] : undefined);
  const value = own ? p.values[key] : (p.ctx as Record<string, Record<string, unknown> | undefined> | undefined)?.[ns]?.[key];
  if (!source && ns === "booking" && value != null && value !== "") return <div className="shown-answer">{String(value)}</div>; // the booking form isn't loaded here
  if (!source) return <p className="muted">This question isn't in this booking's forms.</p>;
  // set "Can be edited here" and this person may change the original: its own input
  if (p.editableSources?.includes(ref) && p.onSourceChange && (!MEDIA_TYPES.includes(source.type) || p.sourceMedia))
    return <ShownEdit source={source} value={value} part={ns} sourceRef={ref} onChange={(v) => p.onSourceChange!(ref, v)} p={p} />;
  if (value == null || value === "" || (Array.isArray(value) && value.length === 0)) return <p className="muted">Not answered yet</p>;
  if (MEDIA_TYPES.includes(source.type) && Array.isArray(value) && value.length > 0)
    return <ShownFiles label={source.label || source.key} ids={value.map(String)} video={source.type === "video"} />;
  return (
    <div className="shown-answer">
      <AnswerValue f={source} v={value} />
    </div>
  );
}

const PART_NAME: Record<string, string> = { booking: "Booking", start: "Check-in", inspection: "Inspection", end: "Wrap-up" };

/** A shown answer that may be changed here: the original question's input; a change goes there. */
function ShownEdit({
  source,
  value,
  part,
  sourceRef,
  onChange,
  p,
}: {
  source: FormField;
  value: unknown;
  part: string;
  sourceRef: string;
  onChange: (v: unknown) => void;
  p: RenderProps;
}) {
  const common = { disabled: false, "aria-label": source.label || source.key };
  const input = MEDIA_TYPES.includes(source.type)
    ? p.sourceMedia!(source, sourceRef)
    : (INPUTS[source.type] ?? INPUTS.short_text!)({
        f: source,
        value,
        str: (value ?? "") as string | number,
        derived: undefined,
        readOnly: false,
        onChange,
        p,
        common,
      });
  const where = PART_NAME[part] ?? part;
  const waiting = p.sourceErrors?.[sourceRef];
  return (
    <div className="shown-edit">
      {input}
      {waiting && (
        <span className="error">
          Not saved yet · {waiting}{" "}
          <button type="button" className="link" onClick={() => p.onSourceUndo?.(sourceRef)}>
            Undo
          </button>
        </span>
      )}
      <span className="answer-note">
        From {where} · changing it changes the {where.toLowerCase()} answer
      </span>
    </div>
  );
}

/** Photos and videos of another form: large enough to judge by, and each opens full size (a video
 *  plays) — a thumbnail alone is too small to check a T-shirt or a payment screenshot. */
function ShownFiles({ label, ids, video }: { label: string; ids: string[]; video: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="shown-answer shown-files">
      {ids.map((id, i) => (
        <button
          key={id}
          type="button"
          className="shown-file"
          aria-label={`Open ${label} ${i + 1} of ${ids.length}`}
          onClick={() => setOpen(id)}
        >
          <Thumb id={id} video={video} size={160} />
        </button>
      ))}
      {open && <MediaViewer id={open} video={video} title={label} onClose={() => setOpen(null)} />}
    </div>
  );
}

/** ref -> label of the questions a formula here may name, for "Waiting for …": this form's and,
 *  where given (the Review), the other forms'. */
function questionNames(p: RenderProps): Record<string, string> {
  return {
    ...Object.fromEntries(Object.entries(p.sources ?? {}).map(([ref, f]) => [ref, f.label || f.key])),
    ...Object.fromEntries(
      p.tree.pages.flatMap((pg) => pg.sections.flatMap((s) => s.fields.map((f) => [`${p.kind}.${f.key}`, f.label || f.key]))),
    ),
  };
}

type InputArgs = {
  f: FormField;
  value: unknown;
  str: string | number;
  derived: unknown;
  readOnly: boolean;
  onChange: (v: unknown) => void;
  p: RenderProps;
  common: Record<string, unknown>;
};
const textInput = ({ common, str, onChange }: InputArgs) => (
  <input {...common} value={String(str)} onChange={(e) => onChange(e.target.value)} />
);
const stamp = (type: "date" | "time" | "datetime", input: (a: InputArgs) => ReactNode) => (a: InputArgs) =>
  a.f.config.auto === true ? (
    <AutoStamp
      type={type}
      value={a.value as string | undefined}
      label={a.f.label || a.f.key}
      disabled={a.readOnly}
      preview={a.p.preview}
      onChange={a.onChange}
    />
  ) : (
    input(a)
  );
const number = ({ f, common, str, onChange }: InputArgs) => (
  <input
    {...common}
    type="number"
    inputMode="decimal"
    value={String(str)}
    placeholder={f.type === "currency" ? "₹" : String(f.config.unit ?? "")}
    onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
  />
);
const media = ({ f, value, readOnly, onChange, p }: InputArgs) => (
  <MediaField f={f} value={value} readOnly={readOnly} onChange={onChange} p={p} />
);

/** The input for each field type (lib/fieldTypes TYPES has the rest of what a type is; "image" is
 *  a picture shown above, not an input). */
export const INPUTS: Record<string, (a: InputArgs) => ReactNode> = {
  short_text: textInput,
  long_text: ({ common, str, onChange }) => <textarea {...common} value={String(str)} onChange={(e) => onChange(e.target.value)} />,
  number,
  currency: number,
  phone: ({ common, str, onChange }) => <input {...common} type="tel" value={String(str)} onChange={(e) => onChange(e.target.value)} />,
  date: stamp("date", ({ common, str, onChange }) => (
    <input {...common} type="date" value={String(str)} onChange={(e) => onChange(e.target.value)} />
  )),
  time: stamp("time", ({ common, str, onChange }) => (
    <input {...common} type="time" value={String(str)} onChange={(e) => onChange(e.target.value)} />
  )),
  datetime: stamp("datetime", ({ common, str, onChange }) => (
    <input {...common} type="datetime-local" value={String(str).slice(0, 16)} onChange={(e) => onChange(e.target.value)} />
  )),
  yes_no: ({ f, value, readOnly, onChange }) => (
    <Choices
      name={f.key}
      disabled={readOnly}
      label={f.label}
      value={value === true ? "yes" : value === false ? "no" : ""}
      plain
      options={[
        { key: "yes", label: "Yes" },
        { key: "no", label: "No" },
      ]}
      onChange={(k) => onChange(k === "yes")}
    />
  ),
  single_choice: ({ f, value, str, readOnly, onChange, common }) => {
    const opts = (f.config.options as Option[]) ?? [];
    if (f.config.allow_typed === true)
      return <TypedPick label={f.label} options={opts} value={String(str)} disabled={readOnly} onChange={onChange} common={common} />;
    return f.config.display === "dropdown" || (f.config.display !== "buttons" && opts.length > 5) ? (
      <select {...common} value={String(str)} onChange={(e) => onChange(e.target.value || null)}>
        <option value="">Choose…</option>
        {opts.map((o) => (
          <option key={o.key} value={o.key}>
            {o.label}
          </option>
        ))}
      </select>
    ) : (
      <Choices
        name={f.key}
        disabled={readOnly}
        label={f.label}
        value={String(str)}
        options={opts}
        onChange={(k) => onChange(value === k ? null : k)}
      />
    );
  },
  multi_choice: ({ f, value, readOnly, onChange: set }) => {
    const opts = (f.config.options as Option[]) ?? [];
    const chosen = Array.isArray(value) ? (value as string[]) : [];
    const onChange = (next: unknown) => set(pickMulti(opts, chosen, next as string[]));
    // past 8 answers the phone shows a box that opens a list with ticks (Fields.kt MultiChoice): so does the web
    if (opts.length > 8)
      return (
        <>
          <AnswerPick label={f.label} options={opts} chosen={chosen} disabled={readOnly} onChange={onChange} />
          {f.config.allow_typed === true && (
            <TypedMore label={f.label} options={opts} chosen={chosen} disabled={readOnly} onChange={onChange} />
          )}
        </>
      );
    return (
      <div role="group" aria-label={f.label} style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {/* the same chips as one choice and the expert's phone: each takes its answer's colour */}
        {opts.map((o) => {
          const on = chosen.includes(o.key);
          return (
            <button
              type="button"
              key={o.key}
              role="checkbox"
              aria-checked={on}
              disabled={readOnly}
              className={`choice ${optionTone(o) ?? ""}`.trimEnd()}
              onClick={() => onChange(on ? chosen.filter((x) => x !== o.key) : [...chosen, o.key])}
            >
              {o.label}
            </button>
          );
        })}
        {f.config.allow_typed === true && (
          <TypedMore label={f.label} options={opts} chosen={chosen} disabled={readOnly} onChange={onChange} />
        )}
      </div>
    );
  },
  form_choice: ({ f, str, readOnly, onChange }) => (
    <TypeSelect value={String(str)} disabled={readOnly} label={f.label} onChange={(v) => onChange(v || null)} />
  ),
  master_list: ({ f, str, readOnly, onChange, common }) => (
    <ListSelect
      common={common}
      list={String(f.config.list ?? "")}
      value={String(str)}
      disabled={readOnly}
      label={f.label}
      onChange={(v) => onChange(v || null)}
    />
  ),
  user_picker: ({ f, value, readOnly, onChange }) => (
    <UserSelect
      role={String(f.config.role ?? "expert")}
      value={value as number | null}
      disabled={readOnly}
      label={f.label}
      onChange={onChange}
    />
  ),
  gps: ({ f, value, readOnly, onChange, p }) => (
    <Gps
      value={value as { lat: number; lng: number } | undefined}
      disabled={readOnly}
      onChange={onChange}
      preview={p.preview}
      auto={f.config.auto !== false}
    />
  ),
  photo: media,
  video: media,
  file: media,
  signature: media,
  derived: ({ f, derived }) => (
    <p>
      <strong>{derived === true ? String(f.config.true_label ?? "Yes") : String(f.config.false_label ?? "No")}</strong>
    </p>
  ),
  calc: ({ f, derived, p }) => <CalcOutcome f={f} outcome={derived as Outcome | null} names={questionNames(p)} />,
  show_answer: ({ f, p }) => <ShownAnswer f={f} p={p} />,
};

export function FieldInput({
  f,
  value,
  derived,
  required,
  error,
  readOnly,
  onChange,
  p,
}: {
  f: FormField;
  value: unknown;
  derived: unknown;
  required: boolean;
  error?: string;
  readOnly: boolean;
  onChange: (v: unknown) => void;
  p: RenderProps;
}) {
  const label = `${f.label || f.key}${required ? " *" : ""}`;
  const err = error === "required" ? "This is needed." : error;
  const uid = useId();
  const ids = { help: `${uid}-help`, error: `${uid}-err` };
  // the control says it is required, whether it is wrong, and which text explains it (F-179)
  const described = [f.helper_text && ids.help, err && ids.error].filter(Boolean).join(" ") || undefined;
  const common = {
    disabled: readOnly,
    "aria-label": f.label || f.key,
    "aria-required": required || undefined,
    "aria-invalid": err ? true : undefined,
    "aria-describedby": described,
  };
  const str = (value ?? "") as string | number;
  if (f.type === "image") {
    if (p.role !== "expert" && !p.preview) return null; // shown to the expert, not in Ops' views
    const asset = typeof f.config.asset === "string" ? f.config.asset : "";
    return (
      <div className="field">
        <span className="label-row">{f.label}</span>
        {asset ? (
          <img className="static-image" src={`/api/v1/form-assets/${asset}`} alt={f.label || "Picture"} />
        ) : (
          <p className="muted">No picture yet.</p>
        )}
        {f.helper_text && <span className="help">{f.helper_text}</span>}
      </div>
    );
  }
  const input = (INPUTS[f.type] ?? INPUTS.short_text!)({ f, value, str, derived, readOnly, onChange, p, common });
  const note = p.notes?.[f.key];
  return (
    <Field bare label={label} help={f.helper_text || undefined} error={err} ids={ids}>
      {input}
      {p.action?.(f)}
      {note && <span className="answer-note">{note}</span>}
    </Field>
  );
}

/** A long multi-choice question, as on the phone: one box with the chosen answers ("Minor
 *  Scratches, Rusted"); a click opens the list with ticks and a search. */
function AnswerPick({
  label,
  options,
  chosen,
  disabled,
  onChange,
}: {
  label: string;
  options: Option[];
  chosen: string[];
  disabled: boolean;
  onChange: (next: string[]) => void;
}) {
  const [open, setOpen, box] = usePopover();
  const [find, setFind] = useState("");
  const text = chosen.map((k) => options.find((o) => o.key === k)?.label ?? k).join(", ");
  const shown = find ? options.filter((o) => o.label.toLowerCase().includes(find.toLowerCase())) : options;
  return (
    <span className="multi-pick answer-pick" ref={box}>
      <button
        type="button"
        className="answer-box"
        disabled={disabled}
        aria-label={`${label}: ${text || "nothing chosen"}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => {
          setFind("");
          setOpen(!open);
        }}
      >
        <span className={`pick-text${text ? "" : " muted"}`}>{text || "Choose one or more…"}</span>
        <ChevronDown size={16} aria-hidden />
      </button>
      {open && (
        <div className="filter-pop pick-pop answer-pop" role="dialog" aria-label={label}>
          <input autoFocus aria-label={`Find in ${label}`} placeholder="Find…" value={find} onChange={(e) => setFind(e.target.value)} />
          <div className="pick-list">
            {shown.map((o) => (
              <label key={o.key}>
                <input
                  type="checkbox"
                  checked={chosen.includes(o.key)}
                  onChange={() => onChange(chosen.includes(o.key) ? chosen.filter((x) => x !== o.key) : [...chosen, o.key])}
                />
                {o.label}
              </label>
            ))}
            {shown.length === 0 && <p className="muted small">Nothing matches.</p>}
          </div>
        </div>
      )}
    </span>
  );
}

/** Picked answers read at a glance: green when fine, red only for a defect; Yes / No stays neutral. */
function Choices({
  name,
  options,
  value,
  onChange,
  disabled,
  label,
  plain,
}: {
  name: string;
  options: { key: string; label: string; is_defect?: boolean; severity?: string | null; tone?: string | null }[];
  value: string;
  onChange: (k: string) => void;
  disabled: boolean;
  label: string;
  plain?: boolean;
}) {
  return (
    <div role="radiogroup" aria-label={label} style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
      {options.map((o) => (
        <button
          type="button"
          key={o.key}
          role="radio"
          aria-checked={value === o.key}
          disabled={disabled}
          name={name}
          className={`choice${plain ? "" : ` ${optionTone(o) ?? ""}`}`.trimEnd()}
          onClick={() => onChange(o.key)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function ListSelect({
  list,
  value,
  onChange,
  disabled,
  label,
  common,
}: {
  common?: Record<string, unknown>;
  list: string;
  value: string;
  onChange: (v: string) => void;
  disabled: boolean;
  label: string;
}) {
  const q = useListItems(list);
  const lists = useQuery({
    queryKey: keys.masterLists(),
    staleTime: 300_000,
    queryFn: ({ signal }) => fetchAll<MasterList>("master-lists", undefined, signal),
  });
  const items = (q.data ?? []).filter((i) => !i.archived || i.key === value);
  if (lists.data?.find((l) => l.key === list)?.allow_typed)
    return (
      <TypedPick
        label={label}
        options={items.filter((i) => !i.archived)}
        value={value}
        disabled={disabled}
        onChange={(v) => onChange(v === null ? "" : String(v))}
        common={common}
      />
    );
  return (
    <select aria-label={label} disabled={disabled} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose…</option>
      {items.map((i) => (
        <option key={i.key} value={i.key}>
          {i.label}
        </option>
      ))}
    </select>
  );
}

function TypeSelect({
  value,
  onChange,
  disabled,
  label,
}: {
  value: string;
  onChange: (v: string) => void;
  disabled: boolean;
  label: string;
}) {
  const types = useInspectionTypes().filter((t) => t.available || t.key === value);
  return (
    <select aria-label={label} disabled={disabled} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose…</option>
      {types.map((t) => (
        <option key={t.key} value={t.key}>
          {t.label}
        </option>
      ))}
    </select>
  );
}

function UserSelect({
  role,
  value,
  onChange,
  disabled,
  label,
}: {
  role: string;
  value: number | null | undefined;
  onChange: (v: unknown) => void;
  disabled: boolean;
  label: string;
}) {
  const q = useQuery({
    queryKey: keys.users({ role }),
    retry: false,
    staleTime: 300_000,
    queryFn: ({ signal }) => fetchAll<User>("users", { role }, signal),
  });
  if (q.isError) return <input aria-label={label} disabled value={value ?? ""} readOnly />;
  return (
    <select
      aria-label={label}
      disabled={disabled}
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
    >
      <option value="">Choose…</option>
      {(q.data ?? [])
        .filter((u) => u.is_active)
        .map((u) => (
          <option key={u.id} value={u.id}>
            {u.name || u.username}
          </option>
        ))}
    </select>
  );
}

/** Browser location, taken by itself as soon as the field appears. If it is refused or not
 *  available the field just says so (and offers another try): it never blocks the job. */
const pad = (n: number) => String(n).padStart(2, "0");
/** "Now" in the shapes the server stores, in India time: 2026-11-23, 15:30, 2026-11-23T15:30:00+05:30. */
export function nowAs(type: string, d = new Date()): string {
  const at = ist(d);
  if (type === "date") return at.day;
  if (type === "time") return at.hhmm;
  return `${at.day}T${at.hhmm}:${pad(at.seconds)}+05:30`;
}

/** A date or time the Admin set to "automatic": stamped when the page opens, never typed. */
function AutoStamp({
  type,
  value,
  label,
  disabled,
  preview,
  onChange,
}: {
  type: string;
  value?: string;
  label: string;
  disabled: boolean;
  preview?: boolean;
  onChange: (v: unknown) => void;
}) {
  const done = useRef(false);
  useEffect(() => {
    if (done.current || value || disabled || preview) return;
    done.current = true;
    onChange(nowAs(type));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- stamps once when the page opens, never again
  const shown = value
    ? type === "datetime"
      ? new Date(value).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })
      : value
    : preview
      ? "Stamped when the expert opens this page"
      : "…";
  return (
    <p className="auto-stamp" data-testid={`auto-${label}`}>
      {shown} <span className="muted small">(automatic)</span>
    </p>
  );
}

function Gps({
  value,
  onChange,
  disabled,
  preview,
  auto = true,
}: {
  value?: { lat: number; lng: number; accuracy?: number };
  onChange: (v: unknown) => void;
  disabled: boolean;
  preview?: boolean;
  auto?: boolean;
}) {
  const [state, setState] = useState<"idle" | "busy" | "unavailable">("idle");
  const asked = useRef(false);
  function capture() {
    if (!("geolocation" in navigator)) return setState("unavailable");
    setState("busy");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setState("idle");
        onChange({
          lat: +pos.coords.latitude.toFixed(6),
          lng: +pos.coords.longitude.toFixed(6),
          accuracy: Math.round(pos.coords.accuracy),
        });
      },
      () => setState("unavailable"),
      { enableHighAccuracy: true, timeout: 10_000 },
    );
  }
  useEffect(() => {
    if (asked.current || value || disabled || preview || !auto) return;
    asked.current = true;
    capture();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- asks for the location once when the page opens, never again
  return (
    <div aria-live="polite">
      {value ? (
        <p className="ok" data-testid="gps-value">
          <MapPin size={14} aria-hidden /> {value.lat}, {value.lng}
          {value.accuracy !== undefined && <span className="muted small"> (±{value.accuracy} m)</span>}
        </p>
      ) : state === "busy" ? (
        <p className="muted" role="status">
          Finding your location…
        </p>
      ) : state === "unavailable" ? (
        <p className="muted" role="status">
          GPS unavailable
        </p>
      ) : preview ? (
        <p className="muted small">
          {auto ? "Taken automatically when the expert opens this page." : "The expert taps a button to capture it."}
        </p>
      ) : null}
      {!disabled && !preview && !auto && !value && state === "idle" && (
        <button type="button" onClick={capture}>
          Capture my location
        </button>
      )}
      {!disabled && !preview && (value || state === "unavailable") && state !== "busy" && (
        <button type="button" className="link" onClick={capture}>
          {value ? "Update location" : "Try again"}
        </button>
      )}
    </div>
  );
}

type Pickable = { key: string; label: string };
/** The option a typed text spells (any case), or the text itself: the server does the same. */
const keyFor = (options: Pickable[], text: string) => {
  const t = text.trim().replace(/\s+/g, " ");
  return options.find((o) => o.label.trim().toLowerCase() === t.toLowerCase())?.key ?? t;
};

/** A list that also takes a typed answer (owner, 2026-12-02): the browser's own suggestions
 *  narrow the options as you type; text that is no option is kept as typed. */
function TypedPick({
  label,
  options,
  value,
  disabled,
  onChange,
  common,
}: {
  label: string;
  options: Pickable[];
  value: string;
  disabled: boolean;
  onChange: (v: unknown) => void;
  common?: Record<string, unknown>;
}) {
  const id = useId();
  const shown = options.find((o) => o.key === value)?.label ?? value;
  const [text, setText] = useState(shown);
  // follow the value only when it changes from outside: never rewrite what is being typed
  const sent = useRef(value);
  useEffect(() => {
    if (value !== sent.current) setText(shown);
    sent.current = value;
  }, [value, shown]);
  return (
    <>
      <input
        {...common}
        list={id}
        aria-label={label}
        disabled={disabled}
        value={text}
        placeholder="Search or type your own"
        maxLength={100}
        onChange={(e) => {
          const v = e.target.value.trim() ? keyFor(options, e.target.value) : null;
          setText(e.target.value);
          sent.current = v === null ? "" : v;
          onChange(v);
        }}
      />
      <datalist id={id}>
        {options.map((o) => (
          <option key={o.key} value={o.label} />
        ))}
      </datalist>
    </>
  );
}

/** Multi-choice: typed answers as ticked boxes (untick to remove), and a box to add one more. */
function TypedMore({
  label,
  options,
  chosen,
  disabled,
  onChange,
}: {
  label: string;
  options: Pickable[];
  chosen: string[];
  disabled: boolean;
  onChange: (v: unknown) => void;
}) {
  const id = useId();
  const [text, setText] = useState("");
  const typed = chosen.filter((v) => !options.some((o) => o.key === v));
  const add = () => {
    const v = keyFor(options, text);
    if (v && !chosen.some((c) => c.toLowerCase() === v.toLowerCase())) onChange([...chosen, v]);
    setText("");
  };
  return (
    <>
      {typed.map((v) => (
        <label className="check" key={v}>
          <input type="checkbox" checked disabled={disabled} onChange={() => onChange(chosen.filter((x) => x !== v))} /> {v}
        </label>
      ))}
      {!disabled && (
        <div className="typed-add">
          <input
            list={id}
            aria-label={`Type your own answer for ${label}`}
            placeholder="Type your own"
            maxLength={100}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                add();
              }
            }}
          />
          <datalist id={id}>
            {options.map((o) => (
              <option key={o.key} value={o.label} />
            ))}
          </datalist>
          <button type="button" className="sm" disabled={!text.trim()} onClick={add}>
            Add
          </button>
        </div>
      )}
    </>
  );
}

/** A multi-choice answer after a tap: an answer that "Clears the other answers" ("OK") stands
 *  alone; picking it drops the rest, and picking another (or typing one) drops it. */
export function pickMulti(opts: Option[], before: string[], after: string[]): string[] {
  const alone = new Set(opts.filter((o) => o.alone).map((o) => o.key));
  const added = after.filter((k) => !before.includes(k));
  if (added.some((k) => alone.has(k))) return added.filter((k) => alone.has(k)).slice(-1);
  return added.length ? after.filter((k) => !alone.has(k)) : after;
}
