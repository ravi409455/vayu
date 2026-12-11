import { ChevronDown, Pause, Play, X } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { api, ApiError } from "../../../api/client";
import type { Booking } from "../../../api/types";
import { answerChip, beforeVisit, voiceLength } from "../../../lib/answer";
import { fmtStamp } from "../../../lib/format";
import type { MediaLinks } from "../../../ui/MediaThumb";
import { Pill } from "../../../ui/kit";
import { usePopover } from "../../../ui/MultiPick";

/** A deny's voice note: our own small player (play / pause, a bar, "0:05 / 0:14"). The signed link is
 *  fetched only at the first Play (Ops / Admin); a note not there (still arriving, damaged, deleted
 *  after its days) says the server's words and can be tried again. */
export function VoiceNote({ id, seconds }: { id: string; seconds: number }) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [at, setAt] = useState(0);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => () => audio.current?.pause(), []);
  const start = (a: HTMLAudioElement) => a.play().catch(() => setNote("Couldn't play it. Try again."));
  const toggle = () => {
    if (audio.current) return playing ? audio.current.pause() : void start(audio.current);
    setBusy(true);
    setNote(null);
    api<MediaLinks>(`media/${id}/url`)
      .then((l) => {
        const a = new Audio(l.url);
        a.ontimeupdate = () => setAt(a.currentTime);
        a.onplay = () => setPlaying(true);
        a.onpause = () => setPlaying(false);
        a.onended = () => {
          setPlaying(false);
          setAt(0);
        };
        audio.current = a;
        return start(a);
      })
      .catch((e) => setNote(e instanceof ApiError ? e.message : "Couldn't load the voice note. Try again."))
      .finally(() => setBusy(false));
  };
  return (
    <div className="voice">
      <div className="voice-row">
        <button
          type="button"
          className="voice-play"
          disabled={busy}
          aria-label={playing ? "Pause voice note" : `Play voice note ${voiceLength(seconds)}`}
          onClick={toggle}
        >
          {playing ? <Pause size={13} aria-hidden /> : <Play size={13} aria-hidden />}
        </button>
        <span className="voice-track" aria-hidden>
          <i style={{ width: `${Math.min(100, (at / Math.max(seconds, 1)) * 100)}%` }} />
        </span>
        <span className="voice-clock">{busy ? "Loading…" : `${voiceLength(at)} / ${voiceLength(seconds)}`}</span>
      </div>
      {note && (
        <span className="muted small" role="status">
          {note}
        </span>
      )}
    </div>
  );
}

/** A booking a deny sent back to Unassigned: a red "Denied" chip beside the stage (Bookings rows and
 *  board, booking header). Its pop-up says who, when, how long before the visit, the reason or the
 *  voice note, and offers Assign. */
export function DeniedChip({ booking, onAssign, left }: { booking: Booking; onAssign?: () => void; left?: boolean }) {
  const [open, setOpen, box] = usePopover();
  const deny = booking.last_deny;
  if (booking.stage !== "draft" || !deny) return null;
  const ahead = beforeVisit(deny.at, booking.answers.inspection_date, booking.answers.inspection_time);
  return (
    // inside a clickable row: nothing in here opens the booking
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
    <span className="deny-chip" ref={box} onClick={(e) => e.stopPropagation()}>
      <button type="button" className="pill bad pill-btn" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
        Denied <ChevronDown size={12} aria-hidden />
      </button>
      {open && (
        <div className={`filter-pop deny-pop${left ? " left" : ""}`} role="dialog" aria-label="Why it was denied">
          <div className="deny-head">
            <b>{deny.by.name} denied</b>
            <button type="button" className="icon-btn" aria-label="Close" onClick={() => setOpen(false)}>
              <X size={16} aria-hidden />
            </button>
          </div>
          <span className="muted small">
            {fmtStamp(deny.at)}
            {ahead ? ` · ${ahead}` : ""}
          </span>
          {deny.reason && <q className="deny-reason">{deny.reason}</q>}
          {deny.voice && <VoiceNote id={deny.voice.id} seconds={deny.voice.seconds} />}
          {onAssign && (
            <div className="deny-actions">
              <button
                type="button"
                className="sm primary"
                onClick={() => {
                  setOpen(false);
                  onAssign();
                }}
              >
                Assign someone else
              </button>
            </div>
          )}
        </div>
      )}
    </span>
  );
}

/** The expert's answer on an assigned booking (Bookings rows and board, booking header); a time
 *  change adds a line under it. [style]: its own box (the board card's spacing). */
export function AnswerPill({ booking, style }: { booking: Booking; style?: CSSProperties }) {
  const c = booking.stage === "assigned" ? answerChip(booking.answer) : null;
  if (!c) return null;
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", gap: 2, ...style }}>
      <Pill tone={c.tone}>{c.text}</Pill>
      {c.sub && <span className="cell-sub">{c.sub}</span>}
    </span>
  );
}
