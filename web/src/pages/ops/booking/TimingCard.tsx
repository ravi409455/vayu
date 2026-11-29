import { useRef, useState, type ReactNode } from "react";
import { api, explain } from "../../../api/client";
import type { Booking } from "../../../api/types";
import { useAuth } from "../../../auth";
import { fmtClock, fmtSlot, fmtStamp, ist } from "../../../lib/format";
import { fmtMinutes, timingFlags, type Flag } from "../../../lib/timing";
import { Field, Modal, Pill, useToast } from "../../../ui/kit";

type Mark = "done" | "ok" | "bad" | "todo";
type Step = { label: string; time: string | null; mark: Mark; notes?: ReactNode; gap?: ReactNode; gapBad?: boolean };

/** Admin / Ops, on every booking: Booked -> Arrived (check-in) -> Started ("Start inspection") ->
 *  Finished (wrap-up) as one line, filled up to where the booking is. Late is the check-in after the
 *  booked time; too quick is start -> finish; the wait is only shown. Dots: dark done, green fine,
 *  red needs review, hollow not yet. */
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
  if (!t || booking.stage === "cancelled") return null; // Experts never see timing; nothing to time
  const a = booking.answers;
  const flags = timingFlags(t);
  const open = (flag: Flag) => {
    const f = flags.find((x) => x.flag === flag);
    return !!f && !f.reviewedAt;
  };
  /** "Needs review" + its button, or who reviewed it. */
  const review = (flag: Flag) => {
    const f = flags.find((x) => x.flag === flag);
    if (!f) return null;
    if (f.reviewedAt)
      return (
        <span className="pill" title={`Reviewed ${fmtStamp(f.reviewedAt)}`}>
          Reviewed · {f.reviewedBy}
        </span>
      );
    return (
      <>
        <Pill tone="bad">Needs review</Pill>
        {can("bookings.review_timing") && (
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
        )}
      </>
    );
  };
  const late = t.late_minutes;
  const lateWords = late === null ? "" : late > 0 ? `${fmtMinutes(late)} late` : late < 0 ? `${fmtMinutes(-late)} early` : "on time";
  const type = typeLabel(booking.inspection_type);
  const steps: Step[] = [
    { label: "Booked", time: fmtSlot(a.inspection_date, a.inspection_time) || null, mark: "done" },
    {
      label: "Arrived",
      time: booking.arrived_at ? fmtClock(booking.arrived_at) : null,
      mark: !booking.arrived_at ? "todo" : open("late") ? "bad" : t.late ? "done" : "ok",
      notes: booking.arrived_at && (
        <>
          {lateWords && <span className={t.late ? (open("late") ? "bad-text" : "") : "ok-text"}>{lateWords}</span>}
          {t.late && review("late")}
        </>
      ),
      gap:
        t.wait_minutes != null
          ? `waited ${fmtMinutes(t.wait_minutes)}`
          : booking.arrived_at && !booking.began_at && booking.stage === "in_progress"
            ? "waiting"
            : null,
    },
    {
      label: "Started",
      time: booking.began_at ? fmtClock(booking.began_at) : null,
      mark: booking.began_at ? "done" : "todo",
      notes: booking.began_at && can("bookings.review_timing") && (
        <button className="link" onClick={() => setCorrecting(true)}>
          Correct time
        </button>
      ),
      gap: t.duration_minutes != null ? `took ${fmtMinutes(t.duration_minutes)}` : null,
      gapBad: t.quick,
    },
    {
      label: "Finished",
      time: t.ended_at ? fmtClock(t.ended_at) : null,
      mark: !t.ended_at ? "todo" : open("quick") ? "bad" : t.quick ? "done" : "ok",
      notes: t.ended_at && (
        <>
          <span className={t.quick ? (open("quick") ? "bad-text" : "") : "ok-text"}>
            {t.quick ? "Too quick · " : ""}
            {type} needs {fmtMinutes(t.min_minutes)}
          </span>
          {t.quick && review("quick")}
        </>
      ),
    },
  ];
  return (
    <section className="card timing-card" aria-label="Timing" style={{ marginBottom: 12 }}>
      <ol className="timing-line">
        {steps.map((s, i) => (
          <li key={s.label} className={`tl-step tl-${s.mark}`}>
            <span className="tl-dot" aria-hidden="true" />
            {i < steps.length - 1 && (
              <span className={`tl-line${steps[i + 1]?.mark !== "todo" ? " on" : ""}`} aria-hidden="true">
                {s.gap && <span className={`tl-gap${s.gapBad ? " bad-text" : ""}`}>{s.gap}</span>}
              </span>
            )}
            <span className="tl-label">{s.label}</span>
            <span className={`tl-time${s.time ? "" : " muted"}`}>{s.time ?? "not yet"}</span>
            {s.notes && <span className="tl-notes">{s.notes}</span>}
          </li>
        ))}
      </ol>
      {booking.unverified_time && (
        <div className="banner warn" style={{ margin: "10px 0 0" }}>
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
  const [at, setAt] = useState(toLocal(booking.began_at));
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
        Checked in {fmtClock(booking.arrived_at) || "—"} · finished {fmtClock(t?.ended_at) || "not yet"}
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
