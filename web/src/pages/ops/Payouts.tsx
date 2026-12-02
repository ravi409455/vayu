/** Expert payouts (owner, 2026-12-02): what each expert is owed for a span of inspection dates,
 *  from the Review Ops fill. Admin picks which Review question is the pay and which yes/no says a
 *  booking counts; nothing here knows the fee. */
import { Fragment, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ChevronDown, ChevronRight, Download } from "lucide-react";
import { api } from "../../api/client";
import { keys } from "../../api/keys";
import { addDays, fmtDay, today } from "../../lib/format";
import { Empty, LoadError, PageHeader } from "../../ui/kit";
import { CustomRange, presetRange, rangeText } from "./Dashboards";

type Question = { key: string; label: string };
type Row = { id: string; booking_id: string; date: string; expert: number | null; reviewed: boolean; counts: boolean; pay: number };
type Expert = { expert: number | null; name: string; approved: number; waiting: number; pay: number };
type Data = {
  date_from: string;
  date_to: string;
  pay: string | null;
  when: string | null;
  options: { pay: Question[]; when: Question[] };
  rows: Row[];
  experts: Expert[];
};
type Preset = "month" | "last" | "custom";
/** "Count only when": every reviewed booking (the server's EVERY) */
const EVERY = "all";

export const rupees = (n: number) => `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** Last month, first day to last day. */
export function lastMonth(now = new Date()): [string, string] {
  const first = `${today(now).slice(0, 8)}01`;
  const end = addDays(first, -1);
  return [`${end.slice(0, 8)}01`, end];
}

export function Payouts() {
  const [preset, setPreset] = useState<Preset>("month");
  const [custom, setCustom] = useState<[string, string]>(presetRange("month"));
  const [pay, setPay] = useState<string | undefined>();
  const [when, setWhen] = useState<string | undefined>();
  const [open, setOpen] = useState<number | null | undefined>();
  const [from, to] = preset === "custom" ? custom : preset === "last" ? lastMonth() : presetRange("month");
  const query = { date_from: from, date_to: to, ...(pay && { pay }), ...(when && { when }) };
  const q = useQuery({
    queryKey: keys.payouts(query),
    queryFn: ({ signal }) => api<Data>("payouts", { query, signal }),
  });
  const d = q.data;
  const total = d?.experts.reduce((n, e) => n + e.pay, 0) ?? 0;
  const counted = d?.experts.reduce((n, e) => n + e.approved, 0) ?? 0;
  const waiting = d?.experts.reduce((n, e) => n + e.waiting, 0) ?? 0;
  const csv = `/api/v1/payouts?${new URLSearchParams({ ...query, export: "csv" })}`;
  return (
    <>
      <PageHeader title="Payouts" subtitle={rangeText(from, to)}>
        <div className="seg" role="group" aria-label="Inspection dates">
          {(
            [
              ["month", "This month"],
              ["last", "Last month"],
            ] as const
          ).map(([k, l]) => (
            <button key={k} aria-pressed={preset === k} onClick={() => setPreset(k)}>
              {l}
            </button>
          ))}
          <CustomRange
            on={preset === "custom"}
            value={custom}
            onApply={(r) => {
              setCustom(r);
              setPreset("custom");
            }}
          />
        </div>
        <a className="btn sm dash-export" href={csv} download title="One row per booking, with every Review answer">
          <Download size={14} aria-hidden />
          Download CSV
        </a>
      </PageHeader>
      {q.isError && <LoadError error={q.error} what="the payouts" onRetry={q.refetch} />}
      {d && (
        <>
          <div className="payout-pick">
            <label>
              Pay is
              <select value={d.pay ?? ""} onChange={(e) => setPay(e.target.value)} disabled={d.options.pay.length === 0}>
                {d.options.pay.length === 0 && <option value="">No number in the Review</option>}
                {d.options.pay.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Count only when
              <select value={d.when ?? EVERY} onChange={(e) => setWhen(e.target.value)}>
                {d.options.when.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label} is Yes
                  </option>
                ))}
                <option value={EVERY}>Every reviewed booking</option>
              </select>
            </label>
          </div>
          <div className="dash-group payout-stats">
            <div className="dash-stats">
              <div className="dash-stat">
                <span className="dash-stat-label">Pay total</span>
                <span className="dash-stat-value">{rupees(total)}</span>
              </div>
              <div className="dash-stat">
                <span className="dash-stat-label">Counted bookings</span>
                <span className="dash-stat-value">{counted}</span>
              </div>
              <div className="dash-stat">
                <span className="dash-stat-label">Completed, not counted yet</span>
                <span className={`dash-stat-value${waiting ? " warn-text" : ""}`}>{waiting}</span>
              </div>
            </div>
          </div>
          {d.experts.length === 0 ? (
            <Empty title="No completed bookings">Nothing was inspected and completed in these dates.</Empty>
          ) : (
            <table className="rows payout-table">
              <thead>
                <tr>
                  <th>Expert</th>
                  <th className="num">Counted</th>
                  <th className="num">Not yet</th>
                  <th className="num">Pay</th>
                </tr>
              </thead>
              <tbody>
                {d.experts.map((e) => {
                  const shown = open === e.expert;
                  const Icon = shown ? ChevronDown : ChevronRight;
                  return (
                    <Fragment key={e.expert ?? "none"}>
                      <tr>
                        <td>
                          <button
                            className="link payout-expert"
                            aria-expanded={shown}
                            onClick={() => setOpen(shown ? undefined : e.expert)}
                          >
                            <Icon size={14} aria-hidden />
                            {e.name}
                          </button>
                        </td>
                        <td className="num">{e.approved}</td>
                        <td className={`num${e.waiting ? " warn-text" : ""}`}>{e.waiting}</td>
                        <td className="num">
                          <strong>{e.approved ? rupees(e.pay) : "—"}</strong>
                        </td>
                      </tr>
                      {shown &&
                        d.rows
                          .filter((r) => r.expert === e.expert)
                          .map((r) => (
                            <tr key={r.id} className="payout-row">
                              <td>
                                <Link to={`/booking/${r.id}?tab=review`}>{r.booking_id}</Link>
                              </td>
                              <td>{fmtDay(r.date)}</td>
                              <td className="muted">{r.counts ? "Counted" : r.reviewed ? "Reviewed, not counted" : "Not reviewed"}</td>
                              <td className="num">{r.counts ? rupees(r.pay) : "—"}</td>
                            </tr>
                          ))}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          )}
        </>
      )}
    </>
  );
}
