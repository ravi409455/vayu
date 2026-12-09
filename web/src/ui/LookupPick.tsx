import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { keys } from "../api/keys";
import type { FormField } from "../api/types";
import { asLookup, photoIds, type LookupOption } from "../lib/lookup";
import { OpenThumbs } from "./PreviewMedia";
import type { RenderProps } from "./FormRenderer";

const words = (ref: string) => {
  const key = ref.split(".").pop() ?? ref;
  return key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, " ");
};

/** A Lookup question (docs/plan-lookup-field.md): the picked entry and what it copied, read-only;
 *  Ops changing an inspection pick again from the expert's list (the server builds it). Elsewhere
 *  the list is the expert's phone's, so the web only shows the answer. */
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
    queryKey: keys.bookingPart(p.bookingId ?? "", "inspections", "lookup", p.lookupFor, f.key),
    enabled: can,
    queryFn: ({ signal }) => api<LookupOption[]>(`inspections/${p.lookupFor}/lookup/${f.key}`, { signal }),
  });
  const copied = Object.entries(current?.copied ?? {}).filter(([, v]) => v !== null && v !== "");
  return (
    <div className="lookup">
      {can &&
        (list.isError ? (
          <p className="error">Couldn't load the list. Try again.</p>
        ) : (
          <select
            aria-label={f.label || f.key}
            value={current?.id ?? ""}
            disabled={list.isLoading}
            onChange={(e) => {
              const o = list.data?.find((x) => x.id === e.target.value);
              onChange(o ? { id: o.id, label: o.label, copied: o.copied } : null);
            }}
          >
            <option value="">{list.isLoading ? "Loading the list…" : list.data?.length ? "Choose…" : "Nothing to pick"}</option>
            {(list.data ?? []).map((o) => (
              <option key={o.id} value={o.id}>
                {o.label || o.id}
              </option>
            ))}
          </select>
        ))}
      {!can && <p>{current?.label || "—"}</p>}
      {!readOnly && !p.lookupFor && <p className="muted small">Picked on the expert's phone.</p>}
      {copied.length > 0 && (
        <dl className="lookup-copied">
          {copied.map(([ref, v]) => (
            <div key={ref}>
              <dt>{words(ref)}</dt>
              <dd>{photoIds(v) ? <OpenThumbs ids={photoIds(v)!} video={false} label={words(ref)} size={48} /> : String(v)}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
