import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import { keys } from "../../api/keys";
import type { Entry, EntryForm, FormVersion } from "../../api/types";
import { fmtStamp } from "../../lib/format";
import { useDebounced } from "../../lib/useDebounced";
import { dateRange, DATES, type When } from "../../lib/bookingViews";
import { AddAnswer, type AnswerField, AnswerRow, EMPTY, type Filters } from "../../ui/BookingFilters";
import { MultiPick } from "../../ui/MultiPick";
import { AnswerValue } from "../../ui/AnswerSheet";
import { Empty, LoadError, PageHeader, Pill, Tabs, useToast } from "../../ui/kit";

const PAST: string[] = ["any", "today", "yesterday", "last7", "month", "custom"];
const DEFAULT_COLUMNS = 5;
const NO_COLUMN = ["photo", "video", "file", "signature", "image", "gps"]; // nothing to show in a cell

type Page = { count: number; next: string | null; previous: string | null; results: Entry[] };
const PAGE = 50; // the server's page size
const STATUSES = [
  ["submitted", "Entries"],
  ["draft", "My drafts"],
  ["archived", "Archived"],
] as const;

/** Work → Forms: the forms filled on their own that this person may fill or look into. */
export function EntryForms() {
  const forms = useList<EntryForm>(keys.entries("forms"), "entry-forms");
  const nav = useNavigate();
  return (
    <>
      <PageHeader title="Forms" subtitle="Fill a form or look up its entries." />
      {forms.isError && <LoadError error={forms.error} what="forms" onRetry={forms.refetch} />}
      {forms.isSuccess && forms.data.length === 0 && <Empty title="No forms for you yet">Admin adds them under Templates → Forms.</Empty>}
      <div className="entry-forms">
        {(forms.data ?? []).map((f) => (
          <section key={f.id} className="card" aria-label={f.name}>
            <h3 style={{ marginTop: 0 }}>
              {f.name} {!f.is_active && <Pill>Switched off</Pill>}
            </h3>
            <p className="muted small">
              {f.entries} entries
              {f.last_at && ` · Last: ${fmtStamp(f.last_at)}`}
              {f.my_drafts > 0 && ` · ${f.my_drafts} draft${f.my_drafts === 1 ? "" : "s"} of yours`}
            </p>
            <div className="bar" style={{ margin: 0 }}>
              {f.can.fill && f.is_active && (
                <button className="primary" onClick={() => nav(`/entry-forms/${f.id}/new`)}>
                  New entry
                </button>
              )}
              <button onClick={() => nav(`/entry-forms/${f.id}`)}>See entries</button>
            </div>
          </section>
        ))}
      </div>
    </>
  );
}

/** One form's entries: the person's own columns, filters as on Bookings, and Entries / My drafts / Archived. */
export function EntryList() {
  const { formId } = useParams();
  return <FormEntries key={formId} formId={formId!} />; // each form starts with its own columns and filters
}

function FormEntries({ formId }: { formId: string }) {
  const nav = useNavigate();
  const [status, setStatus] = useState<(typeof STATUSES)[number][0]>("submitted");
  const [q, setQ] = useState("");
  // the Date menu of the bookings list, past days only: entries are filled, never booked ahead
  const [when, setWhen] = useState<When>("any");
  const [custom, setCustom] = useState({ from: "", to: "" });
  const { date_from: from, date_to: to } = dateRange(when, custom);
  // each person's own columns for this form, kept on the server: they follow the person anywhere
  const { fail } = useToast();
  const refresh = useRefresh();
  const mine = useQuery({
    queryKey: keys.entries("columns", formId),
    queryFn: ({ signal }) => api<{ keys: string[] }>(`entry-forms/${formId}/my-columns`, { signal }),
  });
  const chosen = mine.data?.keys ?? [];
  const setChosen = (next: string[]) =>
    api(`entry-forms/${formId}/my-columns`, { method: "PUT", body: { keys: next } }).then(
      () => refresh(keys.entries("columns", formId)),
      fail,
    );
  const [page, setPage] = useState(1);
  const [by, setBy] = useState<string[]>([]);
  // the answer chips and their format are the bookings list's own (BookingFilters)
  const [picked, setPicked] = useState<Pick<Filters, "answers" | "match">>({ answers: [], match: "all" });
  const filtersOf = useQuery({
    queryKey: keys.entries("filters", formId),
    queryFn: ({ signal }) =>
      api<{ answers: AnswerField[]; people: { id: number; name: string }[] }>(`entry-forms/${formId}/filters`, { signal }),
  });
  // one form, so one "type": the bookings editor asks for a type only to know whose questions
  const f: Filters = { ...EMPTY, ...picked, type: "entry" };
  const set = (p: Partial<Filters>) => setPicked((x) => ({ answers: p.answers ?? x.answers, match: p.match ?? x.match }));
  const typed = useDebounced(q.trim(), 300); // one request when typing stops, not per key
  const forms = useList<EntryForm>(keys.entries("forms"), "entry-forms");
  const form = forms.data?.find((f) => String(f.id) === formId);
  const query = {
    status,
    page: String(page),
    ...(typed ? { q: typed } : {}),
    ...(from ? { from } : {}),
    ...(to ? { to } : {}),
    ...(by.length ? { by: by.join(",") } : {}),
    ...(picked.answers.length ? { answers: JSON.stringify(picked.answers), match: picked.match } : {}),
  };
  const { page: _page, ...rest } = query; // the export takes every page
  // a new search or filter starts again at page 1
  useEffect(() => setPage(1), [status, typed, from, to, by, picked]);
  const rows = useQuery({
    queryKey: keys.entries("list", formId, query),
    queryFn: ({ signal }) => api<Page>(`entry-forms/${formId}/entries?${new URLSearchParams(query)}`, { signal }),
  });
  const version = useQuery({
    queryKey: keys.formVersion(form?.version),
    enabled: !!form?.version,
    queryFn: ({ signal }) => api<FormVersion>(`form-versions/${form!.version}`, { signal }),
  });
  const fields = (version.data?.pages ?? []).flatMap((p) => p.sections.flatMap((s) => s.fields)).filter((f) => !NO_COLUMN.includes(f.type));
  // none chosen: the form's first questions
  const cols = chosen.length ? fields.filter((f) => chosen.includes(f.key)) : fields.slice(0, DEFAULT_COLUMNS);
  return (
    <>
      <PageHeader title={form?.name ?? "Entries"} subtitle={form ? `Entries numbered ${form.entry_prefix}` : undefined}>
        {rows.data && rows.data.count > 0 && (
          // the entries shown (every page), with the columns shown, as one Excel file
          <a
            className="btn"
            href={`/api/v1/entry-forms/${formId}/export?${new URLSearchParams({ ...rest, columns: cols.map((c) => c.key).join(",") })}`}
            download
          >
            <Download size={14} aria-hidden /> Export to Excel
          </a>
        )}
        {form?.can.fill && form.is_active && (
          <button className="primary" onClick={() => nav(`/entry-forms/${formId}/new`)}>
            New entry
          </button>
        )}
      </PageHeader>
      <Tabs tabs={STATUSES.map(([id, label]) => ({ id, label }))} value={status} onChange={setStatus} />
      <div className="filters">
        <input
          aria-label="Filter entries"
          className={`filter-search${q ? " set" : ""}`}
          placeholder="Filter: entry ID or answers"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select aria-label="Date" className={when !== "any" ? "set" : ""} value={when} onChange={(e) => setWhen(e.target.value as When)}>
          {DATES.filter(([k]) => PAST.includes(k)).map(([k, l]) => (
            <option key={k} value={k}>
              {l}
            </option>
          ))}
        </select>
        {when === "custom" && (
          <label className="date-range">
            <span className="sr-only">From</span>
            <input aria-label="From" type="date" value={custom.from} onChange={(e) => setCustom({ ...custom, from: e.target.value })} />
            <span>to</span>
            <input aria-label="To" type="date" value={custom.to} onChange={(e) => setCustom({ ...custom, to: e.target.value })} />
          </label>
        )}
        <MultiPick
          label="Filled by"
          all="Anyone"
          options={(filtersOf.data?.people ?? []).map((u) => ({ value: String(u.id), label: u.name }))}
          value={by}
          onChange={setBy}
        />
        <AddAnswer f={f} fields={filtersOf.data?.answers} onChange={(a) => set({ answers: a })} />
        <span className="grow" />
        <span className="pick-end">
          <MultiPick
            label="Columns"
            fixed="Columns"
            all="Default columns"
            options={fields.map((x) => ({ value: x.key, label: x.label || x.key }))}
            value={chosen}
            onChange={setChosen}
          />
        </span>
      </div>
      <AnswerRow f={f} rules={picked.answers} fields={filtersOf.data?.answers} set={set} />
      {rows.isError && <LoadError error={rows.error} what="entries" onRetry={rows.refetch} />}
      <section className="table-card">
        <table className="rows" aria-label="Entries">
          <thead>
            <tr>
              <th>Entry</th>
              {cols.map((f) => (
                <th key={f.key}>{f.label}</th>
              ))}
              <th>Filled by</th>
              <th>{status === "draft" ? "Started" : "Submitted"}</th>
            </tr>
          </thead>
          <tbody>
            {(rows.data?.results ?? []).map((e) => (
              <tr key={e.id} className="click" onClick={() => nav(`/entries/${e.id}`)}>
                <td>
                  <Link className="cell-main mono" to={`/entries/${e.id}`} onClick={(ev) => ev.stopPropagation()}>
                    {e.entry_id || "Draft"}
                  </Link>
                </td>
                {cols.map((f) => (
                  <td key={f.key}>
                    <AnswerValue f={f} v={e.answers[f.key]} />
                  </td>
                ))}
                <td>{e.created_by.name}</td>
                <td className="muted">{fmtStamp(e.submitted_at ?? e.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.isSuccess && rows.data.results.length === 0 && <Empty title="Nothing here">No entries match.</Empty>}
      </section>
      {rows.isSuccess && rows.data.count > 0 && (
        <div className="table-foot">
          <span className="muted grow">
            {(page - 1) * PAGE + 1}–{(page - 1) * PAGE + rows.data.results.length} of {rows.data.count} · newest first
          </span>
          {(rows.data.next || rows.data.previous) && (
            <>
              <button className="sm" disabled={!rows.data.previous} onClick={() => setPage(page - 1)}>
                Previous
              </button>
              <button className="sm" disabled={!rows.data.next} onClick={() => setPage(page + 1)}>
                Next
              </button>
            </>
          )}
        </div>
      )}
    </>
  );
}
