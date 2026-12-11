import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "../../../api/client";
import { fetchAll } from "../../../api/hooks";
import { keys } from "../../../api/keys";
import { useInspectionTypes, useLabels, useListItems, useTypeLabels } from "../../../api/labels";
import type { Booking, User } from "../../../api/types";
import { deniedAt } from "../../../lib/answer";
import { fmtSlot, fmtStamp, fmtTime } from "../../../lib/format";
import { Confirm, Field, Modal } from "../../../ui/kit";

const mins = (t: unknown) => {
  const m = /^(\d{1,2}):(\d{2})/.exec(String(t ?? ""));
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
};

/** Each expert's bookings that day and whether they are free at this booking's time: busy when
 *  another booking of theirs is within 90 minutes (the phone's AssignSheet, the same rule). */
export function availability(booking: Booking, day: Booking[], expertId: number) {
  const theirs = day.filter((o) => o.assigned_expert === expertId && o.id !== booking.id && o.stage !== "cancelled");
  const at = mins(booking.answers.inspection_time);
  const clash =
    at === null
      ? undefined
      : theirs.find((o) => {
          const t = mins(o.answers.inspection_time);
          return t !== null && Math.abs(t - at) < 90;
        });
  return { count: theirs.length, clash, at };
}

const initials = (n: string) =>
  n
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");

/** Pick an expert as on the phone: a search, and per expert their load that day and Free / Busy. */
function ExpertPick({
  booking,
  experts,
  value,
  onChange,
}: {
  booking: Booking;
  experts: User[];
  value: string;
  onChange: (id: string) => void;
}) {
  const [find, setFind] = useState("");
  const day = String(booking.answers.inspection_date ?? "");
  const q = useQuery({
    queryKey: keys.bookings("day", day),
    enabled: !!day,
    queryFn: ({ signal }) => fetchAll<Booking>("bookings", { date_from: day, date_to: day, order: "schedule" }, signal),
  });
  // who denied this booking before (the detail has it; the booking page has it cached already, and the
  // picker shows that copy at once while it checks for a newer one)
  const one = useQuery({
    queryKey: keys.booking(booking.id),
    queryFn: ({ signal }) => api<Booking>(`bookings/${booking.id}`, { signal }),
  });
  const denied = (id: number) => one.data?.denials?.find((d) => d.expert === id)?.at;
  const shown = experts.filter((u) => u.is_active && (!find || `${u.name} ${u.username}`.toLowerCase().includes(find.toLowerCase())));
  return (
    <div className="expert-pick">
      <label className="expert-find">
        <Search size={15} aria-hidden />
        <input aria-label="Find an expert" placeholder="Find an expert" value={find} onChange={(e) => setFind(e.target.value)} />
      </label>
      <div className="expert-list" role="radiogroup" aria-label="Expert">
        {shown.map((u) => {
          const a = availability(booking, q.data ?? [], u.id);
          const name = u.name || u.username;
          const on = value === String(u.id);
          return (
            <button
              type="button"
              key={u.id}
              role="radio"
              aria-checked={on}
              className={`expert-row${on ? " on" : ""}`}
              onClick={() => onChange(String(u.id))}
            >
              <span className="avatar sm">{initials(name)}</span>
              <span className="grow">
                <span className="expert-name">{name}</span>
                <span className="muted small">
                  {q.data ? `${a.count} booking${a.count === 1 ? "" : "s"} that day` : "Loading their day…"}
                </span>
                {q.data && a.clash ? (
                  <span className="small warn-text">
                    Busy: {String(a.clash.answers.booking_id ?? "")} at {fmtTime(a.clash.answers.inspection_time)}
                  </span>
                ) : q.data && a.at !== null ? (
                  <span className="small ok-text">Free at {fmtTime(booking.answers.inspection_time)}</span>
                ) : null}
                {denied(u.id) && <span className="small warn-text">{deniedAt(denied(u.id)!)}</span>}
              </span>
            </button>
          );
        })}
        {shown.length === 0 && <p className="muted small">No expert matches.</p>}
      </div>
    </div>
  );
}

export function Actions({
  kind,
  booking,
  experts,
  onClose,
  onDone,
  fail,
}: {
  kind: "assign" | "reschedule" | "cancel" | "release" | "type";
  booking: Booking;
  experts: User[];
  onClose: () => void;
  onDone: () => void;
  fail: (e: unknown) => void;
}) {
  const [expert, setExpert] = useState(String(booking.assigned_expert ?? ""));
  const [date, setDate] = useState(String(booking.answers.inspection_date ?? ""));
  const [time, setTime] = useState(String(booking.answers.inspection_time ?? ""));
  const [reason, setReason] = useState("");
  const [type, setType] = useState(booking.inspection_type);
  const reasons = useListItems(kind === "cancel" ? "cancel_reason" : "reschedule_reason", kind === "cancel" || kind === "reschedule");
  const types = useInspectionTypes();
  const typeLabel = useTypeLabels();
  const city = useLabels("city");
  const [busy, setBusy] = useState(false);
  const sending = useRef(false); // a double click sends once (F-112)
  const go = async (path: string, body: unknown) => {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    try {
      await api(`bookings/${booking.id}/${path}`, { body });
      onDone();
    } catch (e) {
      fail(e);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };
  if (kind === "release")
    return (
      <Confirm
        title="Force release this booking?"
        danger
        confirmLabel="Force release"
        onCancel={onClose}
        onConfirm={() => go("force-release", {})}
      >
        <p>The booking goes back to Assigned so you can give it to another expert. The expert&apos;s unsent answers are lost.</p>
      </Confirm>
    );
  const title = {
    assign: booking.assigned_expert ? "Reassign" : "Assign an expert",
    reschedule: "Reschedule",
    cancel: "Cancel this booking",
    type: "Change inspection type",
  }[kind];
  const picked = experts.find((u) => String(u.id) === expert);
  const button = kind === "assign" ? (picked ? `Assign ${(picked.name || picked.username).split(" ")[0]}` : "Assign") : title;
  const ok =
    kind === "assign"
      ? !!expert && expert !== String(booking.assigned_expert ?? "")
      : kind === "reschedule"
        ? !!date && !!time && !!reason
        : kind === "cancel"
          ? !!reason
          : !!type && type !== booking.inspection_type;
  const submit = () =>
    kind === "assign"
      ? go("assign", { expert: Number(expert) })
      : kind === "reschedule"
        ? go("reschedule", { date, time, reason })
        : kind === "cancel"
          ? go("cancel", { reason })
          : go("change-type", { inspection_type: type });
  return (
    <Modal
      title={title}
      onClose={onClose}
      actions={
        <>
          <button onClick={onClose}>Back</button>
          <button className={kind === "cancel" ? "danger" : "primary"} disabled={!ok || busy} onClick={submit}>
            {button}
          </button>
        </>
      }
    >
      {kind === "assign" && (
        <>
          <p className="muted small" style={{ marginTop: 0 }}>
            {[
              String(booking.answers.booking_id ?? ""),
              fmtSlot(booking.answers.inspection_date, booking.answers.inspection_time),
              typeLabel(booking.inspection_type),
              city(booking.answers.city),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <ExpertPick booking={booking} experts={experts} value={expert} onChange={setExpert} />
          <p className="muted small">They get a push and must accept before they can check in.</p>
        </>
      )}
      {kind === "reschedule" && (
        <>
          <Field label="New date">
            <input aria-label="New date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="New time">
            <input aria-label="New time" type="time" value={time} onChange={(e) => setTime(e.target.value)} />
          </Field>
        </>
      )}
      {(kind === "reschedule" || kind === "cancel") && (
        <Field label="Reason">
          <select aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)}>
            <option value="">Choose…</option>
            {(reasons.data ?? [])
              .filter((r) => !r.archived)
              .map((r) => (
                <option key={r.key} value={r.key}>
                  {r.label}
                </option>
              ))}
          </select>
        </Field>
      )}
      {kind === "type" && (
        <Field label="Inspection type">
          <select aria-label="Inspection type" value={type} onChange={(e) => setType(e.target.value)}>
            {types
              .filter((t) => t.available)
              .map((t) => (
                <option key={t.key} value={t.key}>
                  {typeLabel(t.key)}
                </option>
              ))}
          </select>
        </Field>
      )}
    </Modal>
  );
}
