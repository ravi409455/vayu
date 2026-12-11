import { useList } from "../../../api/hooks";
import { keys } from "../../../api/keys";
import type { FormSummary } from "../../../api/types";
import { MAX_COPY, MAX_SHOW, NOT_TEXT, SOURCE_TYPES } from "../../../lib/lookup";
import { fieldsOnly, nsOf, useVersions, type RefChoice } from "../../../lib/useChoices";
import { Field, LoadError } from "../../../ui/kit";
import { MultiPick } from "../../../ui/MultiPick";

type Cfg = Record<string, unknown>;
type Rule = { op: string; ref?: string; value?: unknown; field?: string };

/** The rules that compare with the entry being filled (docs/plan-lookup-field.md). */
const RELATIVE: [op: string, words: string][] = [
  ["same_person", "Done by the same expert as this one"],
  ["same_day", "On the same day as this one"],
  ["before", "Earlier than this one"],
];

/** The forms a Lookup may read (the check-in, the wrap-up, an inspection form), and the questions
 *  of the one chosen: its own and the booking's, as the server names them (booking.x, start.x). */
export function useSource(source: unknown) {
  const forms = useList<FormSummary>(keys.forms(), "forms");
  const sources = (forms.data ?? []).filter((f) => SOURCE_TYPES.includes(f.type) && f.is_active);
  const chosen = sources.find((f) => f.key === source);
  const booking = (forms.data ?? []).find((f) => f.type === "booking");
  const want = [booking, chosen]
    .filter((f): f is FormSummary => !!f?.published_version)
    .map((f) => ({ ns: nsOf(f.type), id: f.published_version!.id }));
  const trees = useVersions(want);
  const choices: RefChoice[] = chosen ? fieldsOnly(trees ?? []) : [];
  const pick = (c: RefChoice) => ({ value: c.value, label: c.label });
  return {
    forms,
    sources,
    // a row reads as text; photos can be copied too (their ids at the pick)
    shown: choices.filter((c) => !NOT_TEXT.includes(c.type)).map(pick),
    copyable: choices.filter((c) => c.type === "photo" || !NOT_TEXT.includes(c.type)).map(pick),
  };
}

function SourceSelect({ value, onChange, sources }: { value: unknown; onChange: (key: string) => void; sources: FormSummary[] }) {
  return (
    <Field label="Look up entries of" tip="Earlier check-ins, inspections or wrap-ups (this form's too).">
      <select aria-label="Look up entries of" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose a form…</option>
        {sources.map((f) => (
          <option key={f.key} value={f.key}>
            {f.name}
          </option>
        ))}
      </select>
    </Field>
  );
}

/** Step 2 of Add field for a Lookup: the source and the first answer a row shows, so the new
 *  question is complete when it is made (the server refuses one without them). */
export function LookupStart({ cfg, setCfg }: { cfg: Cfg; setCfg: (c: Cfg) => void }) {
  const s = useSource(cfg.source);
  if (s.forms.isError) return <LoadError error={s.forms.error} what="the forms" onRetry={s.forms.refetch} />;
  const first = Array.isArray(cfg.show) ? String(cfg.show[0] ?? "") : "";
  return (
    <>
      <SourceSelect value={cfg.source} sources={s.sources} onChange={(source) => setCfg({ source, show: [], copy: [] })} />
      {!!cfg.source && (
        <Field label="Each row shows" tip="The answer that names the entry in the list. Add more later.">
          <select aria-label="Each row shows" value={first} onChange={(e) => setCfg({ show: e.target.value ? [e.target.value] : [] })}>
            <option value="">{s.shown.length ? "Choose an answer…" : "Loading…"}</option>
            {s.shown.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </Field>
      )}
    </>
  );
}

/** A Lookup question's settings: whose entries, what a row shows and copies, which are listed. */
export function LookupSettings({ cfg, setCfg }: { cfg: Cfg; setCfg: (c: Cfg) => void }) {
  const s = useSource(cfg.source);
  const rules = (Array.isArray(cfg.rules) ? cfg.rules : []) as Rule[];
  const has = (op: string) => rules.some((r) => r.op === op);
  const toggle = (op: string, on: boolean) => setCfg({ rules: on ? [...rules, { op }] : rules.filter((r) => r.op !== op) });
  const list = (k: "show" | "copy") => (Array.isArray(cfg[k]) ? (cfg[k] as string[]) : []);
  if (s.forms.isError) return <LoadError error={s.forms.error} what="the forms" onRetry={s.forms.refetch} />;
  if (s.forms.isLoading) return <p className="muted">Loading the forms…</p>;
  return (
    <>
      <SourceSelect value={cfg.source} sources={s.sources} onChange={(source) => setCfg({ source, show: [], copy: [] })} />
      <Field
        label="Each row in the list shows"
        tip="The entry's answers, the first one first."
        help={list("show").length >= MAX_SHOW ? `That's the most: ${MAX_SHOW}.` : `Up to ${MAX_SHOW}.`}
      >
        <MultiPick
          label="Each row shows"
          all="Choose answers…"
          options={s.shown}
          value={list("show")}
          onChange={(v) => setCfg({ show: v.slice(0, MAX_SHOW) })}
        />
      </Field>
      <Field
        label="Copied in when picked"
        tip="Saved with the answer and shown read-only. They never change after the pick."
        help={list("copy").length >= MAX_COPY ? `That's the most: ${MAX_COPY}.` : `Up to ${MAX_COPY}.`}
      >
        <MultiPick
          label="Copied in"
          all="Nothing copied"
          options={s.copyable}
          value={list("copy")}
          onChange={(v) => setCfg({ copy: v.slice(0, MAX_COPY) })}
        />
      </Field>
      <fieldset className="plain">
        <legend>Only entries where</legend>
        {RELATIVE.map(([op, words]) => (
          <label key={op} className="check-row">
            <input type="checkbox" checked={has(op)} onChange={(e) => toggle(op, e.target.checked)} /> {words}
          </label>
        ))}
        <label className="check-row">
          <input type="checkbox" checked={cfg.once === true} onChange={(e) => setCfg({ once: e.target.checked })} /> Each entry can be
          picked only once
        </label>
      </fieldset>
      <Field label="Order">
        <select aria-label="Order" value={String(cfg.order ?? "newest")} onChange={(e) => setCfg({ order: e.target.value })}>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
        </select>
      </Field>
    </>
  );
}
