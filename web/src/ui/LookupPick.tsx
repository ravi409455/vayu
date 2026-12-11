import { useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { keys } from "../api/keys";
import type { FormField } from "../api/types";
import { fmtStamp } from "../lib/format";
import { useDebounced } from "../lib/useDebounced";
import { asLookup, copiedPairs, copiedText, photoIds, words, type LookupOption } from "../lib/lookup";
import { AnswerValue } from "./AnswerSheet";
import type { RenderProps } from "./FormRenderer";
import { LoadError } from "./kit";
import { OpenThumbs } from "./PreviewMedia";

/** One copied answer: read as its own question reads it when that question is at hand (the
 *  check-in's, inspection's or wrap-up's), else as plain words. */
function Copied({ refName, v, p }: { refName: string; v: unknown; p: RenderProps }) {
  const source = p.sources?.[refName];
  const ids = photoIds(v);
  return (
    <div>
      <dt>{source?.label || words(refName)}</dt>
      <dd>
        {ids ? (
          <OpenThumbs ids={ids} video={false} label={source?.label || words(refName)} size={48} />
        ) : source ? (
          <AnswerValue f={source} v={v} />
        ) : (
          copiedText(v, fmtStamp)
        )}
      </dd>
    </div>
  );
}

/** Typing in an answer the list depends on pauses this long before the list is asked again. */
const ASK_AFTER_MS = 400;

/** A Lookup question (docs/plan-lookup-field.md): the picked entry and what it copied, read-only;
 *  Ops changing an inspection pick again from the expert's list (the server builds it). */
export function LookupPick({
  f,
  value,
  readOnly,
  onChange,
  p,
}: {
  f: FormField;
  value: unknown;
  readOnly: boolean;
  onChange: (v: unknown) => void;
  p: RenderProps;
}) {
  const current = asLookup(value);
  const byBooking = !p.lookupFor && !!p.lookupByBooking;
  const can = !readOnly && (!!p.lookupFor || byBooking) && !!p.bookingId;
  // by booking: only the answers the list depends on (the check-in time, those a rule compares
  // with), so typing elsewhere on the page never asks the server again
  // ...once typing in them stops (a rule may compare with a typed answer)
  const askedNow = JSON.stringify(byBooking ? askedAnswers(f, p.values) : {});
  const askedJson = useDebounced(askedNow, ASK_AFTER_MS);
  const list = useQuery<LookupOption[]>({
    queryKey: byBooking
      ? keys.bookingPart(p.bookingId ?? "", "inspections", "lookup", "filler", p.kind, f.key, askedJson)
      : keys.bookingPart(p.bookingId ?? "", "inspections", "lookup", p.lookupFor, p.kind, f.key),
    enabled: can,
    placeholderData: (before) => before, // the last list stays (locked) while the new one comes
    queryFn: ({ signal }) =>
      byBooking
        ? api<LookupOption[]>(`bookings/${p.bookingId}/lookup`, {
            method: "POST",
            body: { part: p.kind, key: f.key, answers: JSON.parse(askedJson) as Record<string, unknown> },
            signal,
          })
        : api<LookupOption[]>(`inspections/${p.lookupFor}/lookup/${p.kind}/${f.key}`, { signal }),
  });
  // the saved pick stays visible even when the list no longer offers it
  // a list that failed to come keeps the last good one on screen, locked
  const lastGood = useRef<LookupOption[] | undefined>(undefined);
  if (list.data && !list.isPlaceholderData) lastGood.current = list.data;
  const shown = list.data ?? lastGood.current;
  const options = [...(shown ?? [])];
  if (current && !options.some((o) => o.id === current.id)) options.unshift({ ...current, at: null });
  const copied = copiedPairs(current).filter(([, v]) => v !== null && v !== "");
  return (
    <div className="lookup">
      {can && list.isError && <LoadError error={list.error} what="the list" onRetry={list.refetch} />}
      {can && (shown || !list.isError) ? (
        <select
          aria-label={f.label || f.key}
          value={current?.id ?? ""}
          disabled={list.isLoading || list.isPlaceholderData || list.isError || askedJson !== askedNow}
          onChange={(e) => {
            const o = options.find((x) => x.id === e.target.value);
            onChange(o ? { id: o.id, label: o.label, copied: o.copied } : null);
          }}
        >
          <option value="">{list.isLoading ? "Loading the list…" : options.length ? "Choose…" : "Nothing to pick"}</option>
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.label || "(no details)"}
            </option>
          ))}
        </select>
      ) : (
        <p>{current?.label || "—"}</p>
      )}
      {copied.length > 0 && (
        <dl className="lookup-copied">
          {copied.map(([ref, v]) => (
            <Copied key={ref} refName={ref} v={v} p={p} />
          ))}
        </dl>
      )}
    </div>
  );
}

/** The answers a by-booking list is built from: the check-in time and those a rule compares with. */
function askedAnswers(f: FormField, values: Record<string, unknown> | undefined): Record<string, unknown> {
  const rules = Array.isArray(f.config.rules) ? (f.config.rules as { op?: unknown; field?: unknown }[]) : [];
  const read = [
    "checkin_time",
    ...rules.filter((r) => r.op === "equals_field" && typeof r.field === "string").map((r) => r.field as string),
  ];
  return Object.fromEntries(read.filter((k) => values?.[k] !== undefined).map((k) => [k, values![k]]));
}
