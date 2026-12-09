import { useList } from "../../../api/hooks";
import { keys } from "../../../api/keys";
import type { FormSummary } from "../../../api/types";
import { Field } from "../../../ui/kit";
import { MultiPick } from "../../../ui/MultiPick";

type Cfg = Record<string, unknown>;
type Rule = { op: string; ref?: string; value?: unknown; field?: string };
type Choice = { value: string; label: string; type?: string };

/** The parts an entry of a source answers (the server's lookup.parts_of). */
export function partsOf(f: FormSummary | undefined): string[] {
  if (!f) return [];
  if (f.type === "entry") return ["entry"];
  return f.type === "booking" ? ["booking"] : ["booking", "start", "inspection", "end"];
}

/** The rules that compare with the entry being filled (docs/plan-lookup-field.md). */
const RELATIVE: [op: string, words: string][] = [
  ["same_person", "Submitted by the same person as this entry"],
  ["same_day", "On the same day as this entry"],
  ["before", "Earlier than this entry"],
];
const NOT_TEXT = ["photo", "video", "file", "signature", "image", "show_answer", "lookup"];

/** A Lookup question's settings: whose entries, what a row shows and copies, which are listed. */
export function LookupSettings({ cfg, setCfg, choices }: { cfg: Cfg; setCfg: (c: Cfg) => void; choices: Choice[] }) {
  const forms = useList<FormSummary>(keys.forms(), "forms");
  const sources = (forms.data ?? []).filter((f) => f.type !== "review" && f.is_active);
  const source = sources.find((f) => f.key === cfg.source);
  const parts = partsOf(source);
  const ofSource = choices.filter((c) => parts.includes(c.value.split(".")[0]!));
  const pick = (c: Choice) => ({ value: c.value, label: c.label });
  // a row reads as text; photos can be copied too (their ids at the pick)
  const refs = ofSource.filter((c) => !NOT_TEXT.includes(c.type ?? "")).map(pick);
  const copyable = ofSource.filter((c) => c.type === "photo" || !NOT_TEXT.includes(c.type ?? "")).map(pick);
  const rules = (Array.isArray(cfg.rules) ? cfg.rules : []) as Rule[];
  const has = (op: string) => rules.some((r) => r.op === op);
  const toggle = (op: string, on: boolean) => setCfg({ rules: on ? [...rules, { op }] : rules.filter((r) => r.op !== op) });
  const list = (k: "show" | "copy") => (Array.isArray(cfg[k]) ? (cfg[k] as string[]) : []);

  return (
    <>
      <Field label="Look up entries of" tip="Only submitted entries. Any form, this one too (not the Review).">
        <select
          aria-label="Look up entries of"
          value={String(cfg.source ?? "")}
          onChange={(e) => setCfg({ source: e.target.value, show: [], copy: [] })}
        >
          <option value="">Choose a form…</option>
          {sources.map((f) => (
            <option key={f.key} value={f.key}>
              {f.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Each row in the list shows" tip="Up to 4 answers of the entry, the first one first.">
        <MultiPick
          label="Each row shows"
          all="Choose answers…"
          options={refs}
          value={list("show")}
          onChange={(v) => setCfg({ show: v.slice(0, 4) })}
        />
      </Field>
      <Field label="Copied in when picked" tip="Saved with the answer and shown read-only. They never change after the pick. Up to 8.">
        <MultiPick
          label="Copied in"
          all="Nothing copied"
          options={copyable}
          value={list("copy")}
          onChange={(v) => setCfg({ copy: v.slice(0, 8) })}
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
