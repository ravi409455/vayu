import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { keys } from "../api/keys";
import type { FormField } from "../api/types";
import { fmtStamp } from "../lib/format";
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
  const can = !readOnly && !!p.lookupFor && !!p.bookingId;
  const list = useQuery({
    queryKey: keys.bookingPart(p.bookingId ?? "", "inspections", "lookup", p.lookupFor, p.kind, f.key),
    enabled: can,
    queryFn: ({ signal }) => api<LookupOption[]>(`inspections/${p.lookupFor}/lookup/${p.kind}/${f.key}`, { signal }),
  });
  // the saved pick stays visible even when the list no longer offers it
  const options = [...(list.data ?? [])];
  if (current && !options.some((o) => o.id === current.id)) options.unshift({ ...current, at: null });
  const copied = copiedPairs(current).filter(([, v]) => v !== null && v !== "");
  return (
    <div className="lookup">
      {can && list.isError && <LoadError error={list.error} what="the list" onRetry={list.refetch} />}
      {can && !list.isError ? (
        <select
          aria-label={f.label || f.key}
          value={current?.id ?? ""}
          disabled={list.isLoading}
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
