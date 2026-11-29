import { useRef, useState } from "react";
import { api, explain } from "../../../api/client";
import type { Booking } from "../../../api/types";
import { useAuth } from "../../../auth";
import { fmtClock, fmtSlot, fmtStamp, ist } from "../../../lib/format";
import { fmtMinutes, timingFlags, type Flag } from "../../../lib/timing";
import { Field, Modal, Pill, useToast } from "../../../ui/kit";

/** Admin / Ops: booked, arrived (check-in), started ("Start inspection"), finished (wrap-up).
 *  Late is the check-in after the booked time; too quick is start -> finish; the wait is only shown. */
export function TimingCard({
  booking,
  typeLabel,
  onChanged,
}: {
  booking: Booking;
  typeLabel: (k: unknown) => string;
  onChanged: () => void;
}) {
  const { can } = useAuth();
  const { say, fail } = useToast();
  const [reviewing, setReviewing] = useState("");
  const [correcting, setCorrecting] = useState(false);
  const t = booking.timing;
  if (!t || (!t.arrived_at && !t.late && !t.quick)) return null; // nothing to show before check-in
  const a = booking.answers;
  const flags = timingFlags(t);
  const review = (flag: Flag) => {
    const f = flags.find((x) => x.flag === flag);
    if (!f) return null;
    return f.reviewedAt ? (
      <span className="muted small">
        Reviewed by {f.reviewedBy} · {fmtStamp(f.reviewedAt)}
      </span>
    ) : (
      can("bookings.review_timing") && (
        <button
          className="sm"
          disabled={reviewing === flag}
          onClick={async () => {
            setReviewing(flag);
            try {
              await api(`bookings/${booking.id}/timing-review`, { body: { flag } });
              say("Marked reviewed.");
              onChanged();
            } catch (e) {
              fail(e);
            } finally {
              setReviewing("");
            }
          }}
        >
          Mark reviewed
        </button>
      )
    );
  };
  const late = t.late_minutes;
  const lateWords =
    late === null
      ? ""
      : late > 0
        ? `${fmtMinutes(late)} late · grace ${t.grace_minutes}`
        : late < 0
          ? `${fmtMinutes(-late)} early`
          : "on time";
  const notYet = <span className="muted">not yet</span>;
  return (
    <section className="card" aria-label="Timing" style={{ marginBottom: 12 }}>
      <dl className="details timing-rows">
        <dt>Booked</dt>
        <dd>{fmtSlot(a.inspection_date, a.inspection_time) || notYet}</dd>
        <dt>Arrived</dt>
        <dd>
          {t.arrived_at ? fmtClock(t.arrived_at) : notYet}
          {t.arrived_at && lateWords && <span className="muted small"> {lateWords}</span>}
          {t.late && <Pill tone="bad">Arrived late</Pill>}
          {review("late")}
        </dd>
        <dt>Started</dt>
        <dd>
          {t.began_at ? fmtClock(t.began_at) : notYet}
          {t.wait_minutes != null && <span className="muted small"> waited {fmtMinutes(t.wait_minutes)}</span>}
          {t.began_at && can("bookings.review_timing") && (
            <button className="sm" onClick={() => setCorrecting(true)}>
              Correct time
            </button>
          )}
        </dd>
        <dt>Finished</dt>
        <dd>
          {t.ended_at ? fmtClock(t.ended_at) : notYet}
          {t.duration_minutes !== null && (
            <span className="muted small">
              {" "}
              took {fmtMinutes(t.duration_minutes)} · {typeLabel(booking.inspection_type)} needs {t.min_minutes}
            </span>
          )}
          {t.quick && <Pill tone="bad">Too quick</Pill>}
          {review("quick")}
        </dd>
      </dl>
      {booking.unverified_time && (
        <div className="banner warn" style={{ margin: 0 }}>
          Time not verified: this phone&apos;s clock wasn&apos;t checked, so the server&apos;s times are used.
        </div>
      )}
      {correcting && (
        <CorrectStart
          booking={booking}
          onClose={() => setCorrecting(false)}
          onDone={() => {
            setCorrecting(false);
            say("Start time corrected.");
            onChanged();
          }}
        />
      )}
    </section>
  );
}

/** "2026-11-29T11:30" (India) for a datetime-local input, and back to an ISO moment. */
const toLocal = (iso: string | null | undefined) => {
  if (!iso) return "";
  const at = ist(new Date(iso));
  return `${at.day}T${at.hhmm}`;
};
export const fromLocal = (v: string) => `${v}:00+05:30`;

/** Admin / Ops: set when the inspection really began (between check-in and wrap-up), with a reason. */
export function CorrectStart({ booking, onClose, onDone }: { booking: Booking; onClose: () => void; onDone: () => void }) {
  const t = booking.timing;
  const [at, setAt] = useState(toLocal(t?.began_at));
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sending = useRef(false); // a double click sends once
  const save = async () => {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      await api(`bookings/${booking.id}/start-time`, { body: { began_at: fromLocal(at), reason: reason.trim() } });
      onDone();
    } catch (e) {
      setError(explain(e));
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };
  return (
    <Modal
      title="Correct the start time"
      onClose={onClose}
      actions={
        <>
          <button onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!at || !reason.trim() || busy} onClick={save}>
            Save
          </button>
        </>
      }
    >
      <p className="muted small">
        Checked in {fmtClock(t?.arrived_at) || "—"} · finished {fmtClock(t?.ended_at) || "not yet"}
      </p>
      <Field label="Started at">
        <input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
      </Field>
      <Field label="Reason">
        <input type="text" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
      </Field>
      {error && (
        <div className="banner bad" role="alert">
          {error}
        </div>
      )}
    </Modal>
  );
}
