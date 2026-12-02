/** Reports (owner, 2026-12-02): saved templates of booking columns, each downloaded as a
 *  formatted Excel file for a span of inspection dates. Nothing here knows about pay; the
 *  "Expert payout" report is only a template. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { Download, Plus } from "lucide-react";
import { api } from "../../api/client";
import { useRefresh } from "../../api/hooks";
import { keys } from "../../api/keys";
import { useAuth } from "../../auth";
import { addDays, fmtStamp, today } from "../../lib/format";
import { Empty, LoadError, Modal, PageHeader } from "../../ui/kit";

export type Column = { ref: string; header: string; type: string };
export type ReportTemplate = {
  id: number;
  name: string;
  columns: Column[];
  filters: Record<string, string>;
  sort: string[];
  created_by: string | null;
  created_at: string;
  last_download_at: string | null;
  last_download_by: string | null;
  row_version: number;
};

/** How long after a download click the list asks again (the file is made by then). */
const REFRESH_AFTER_MS = 3000;

type Span = "today" | "7" | "week" | "last_week" | "month" | "last_month" | "custom";
export const SPANS: [Span, string][] = [
  ["today", "Today"],
  ["7", "Last 7 days"],
  ["week", "This week"],
  ["last_week", "Last week"],
  ["month", "This month"],
  ["last_month", "Last month"],
];

/** The inspection dates a preset covers (weeks run Monday to Sunday). */
export function spanDates(s: Exclude<Span, "custom">, now = new Date()): [string, string] {
  const t = today(now);
  const monday = addDays(t, -((new Date(`${t}T00:00:00Z`).getUTCDay() + 6) % 7));
  const first = `${t.slice(0, 8)}01`;
  if (s === "today") return [t, t];
  if (s === "7") return [addDays(t, -6), t];
  if (s === "week") return [monday, t];
  if (s === "last_week") return [addDays(monday, -7), addDays(monday, -1)];
  if (s === "month") return [first, t];
  const end = addDays(first, -1);
  return [`${end.slice(0, 8)}01`, end];
}

export function Reports() {
  const { can } = useAuth();
  const nav = useNavigate();
  const [taking, setTaking] = useState<ReportTemplate | null>(null);
  const list = useQuery({
    queryKey: keys.reportTemplates(),
    queryFn: ({ signal }) => api<ReportTemplate[]>("report-templates", { signal }),
  });
  const manage = can("exports.manage");
  return (
    <>
      <PageHeader title="Reports">
        {manage && (
          <button className="primary" onClick={() => nav("/reports/new")}>
            <Plus size={15} aria-hidden /> New report
          </button>
        )}
      </PageHeader>
      {list.isError && <LoadError error={list.error} what="the reports" onRetry={list.refetch} />}
      {list.data?.length === 0 && (
        <Empty title="Make your first report">Pick the booking columns you need, then download them for any dates.</Empty>
      )}
      {!!list.data?.length && (
        <div className="card flush">
          <table className="rows">
            <thead>
              <tr>
                <th>Name</th>
                <th>Created by</th>
                <th>Created</th>
                <th>Last download</th>
                <th className="num">Columns</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data.map((t) => (
                <tr key={t.id}>
                  <td>{manage ? <Link to={`/reports/${t.id}`}>{t.name}</Link> : t.name}</td>
                  <td>{t.created_by ?? "—"}</td>
                  <td>{fmtStamp(t.created_at)}</td>
                  <td>{t.last_download_at ? `${fmtStamp(t.last_download_at)} · ${t.last_download_by ?? ""}` : "Never"}</td>
                  <td className="num">{t.columns.length}</td>
                  <td className="num">
                    {can("exports.download") && (
                      <button className="sm" onClick={() => setTaking(t)}>
                        <Download size={14} aria-hidden /> Download
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {taking && <DownloadDialog t={taking} onClose={() => setTaking(null)} />}
    </>
  );
}

/** Pick the inspection dates; see how many bookings that is; download the Excel file. */
export function DownloadDialog({ t, onClose }: { t: ReportTemplate; onClose: () => void }) {
  const refresh = useRefresh();
  const [span, setSpan] = useState<Span>("7");
  const [custom, setCustom] = useState<[string, string]>(spanDates("7"));
  const [from, to] = span === "custom" ? custom : spanDates(span);
  const bad = !from || !to || to < from;
  const range = { date_from: from, date_to: to };
  const count = useQuery({
    queryKey: keys.reportTemplates("count", t.id, range),
    enabled: !bad,
    queryFn: ({ signal }) => api<{ bookings: number }>(`report-templates/${t.id}/download`, { query: { ...range, count: "1" }, signal }),
  });
  const href = `/api/v1/report-templates/${t.id}/download?${new URLSearchParams(range)}`;
  return (
    <Modal
      title={`Download “${t.name}”`}
      onClose={onClose}
      actions={
        <>
          <button onClick={onClose}>Cancel</button>
          {bad ? (
            <button className="primary" disabled>
              <Download size={14} aria-hidden /> Download Excel
            </button>
          ) : (
            <a
              className="btn primary"
              href={href}
              download
              onClick={() => {
                // "Last download" changes once the server has made the file
                setTimeout(() => void refresh(keys.reportTemplates()), REFRESH_AFTER_MS);
                onClose();
              }}
            >
              <Download size={14} aria-hidden /> Download Excel
            </a>
          )}
        </>
      }
    >
      <p className="muted small">Inspection date</p>
      <div className="seg wrap" role="group" aria-label="Inspection dates">
        {SPANS.map(([k, l]) => (
          <button key={k} aria-pressed={span === k} onClick={() => setSpan(k)}>
            {l}
          </button>
        ))}
        <button aria-pressed={span === "custom"} onClick={() => setSpan("custom")}>
          Custom
        </button>
      </div>
      <div className="date-range report-range">
        <input
          aria-label="From"
          type="date"
          value={from}
          onChange={(e) => {
            setCustom([e.target.value, to]);
            setSpan("custom");
          }}
        />
        <span>to</span>
        <input
          aria-label="To"
          type="date"
          value={to}
          onChange={(e) => {
            setCustom([from, e.target.value]);
            setSpan("custom");
          }}
        />
      </div>
      <p className="muted small" role="status">
        {bad
          ? "The end date must be on or after the start."
          : count.isError
            ? "Could not count the bookings; the download may still work."
            : count.data
              ? `${count.data.bookings} booking${count.data.bookings === 1 ? "" : "s"}`
              : "Counting…"}
      </p>
    </Modal>
  );
}
