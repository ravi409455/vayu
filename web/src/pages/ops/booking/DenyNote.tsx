import { Phone, Play } from "lucide-react";
import { useState, type CSSProperties, type ReactNode } from "react";
import { api, ApiError } from "../../../api/client";
import type { Booking, LastDeny } from "../../../api/types";
import { answerChip, voiceLength } from "../../../lib/answer";
import { fmtStamp } from "../../../lib/format";
import type { MediaLinks } from "../../../ui/MediaThumb";
import { Pill } from "../../../ui/kit";

/** A deny's voice note: fetched and played only when Ops press Play (signed link, Ops / Admin). A note
 *  not there (still arriving, damaged, deleted after its days) says the server's words. */
export function VoiceNote({ id, seconds }: { id: string; seconds: number }) {
  const [src, setSrc] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  // inside a clickable row: no click on the player opens the booking
  const stop = (e: React.MouseEvent) => e.stopPropagation();
  if (src)
    return (
      // focus moves to the player that replaced the button
      <audio
        className="voice-player"
        controls
        autoPlay
        autoFocus
        src={src}
        aria-label={`Voice note ${voiceLength(seconds)}`}
        onClick={stop}
      />
    );
  return (
    <span>
      <button
        type="button"
        className="sm voice-btn"
        disabled={busy}
        onClick={(e) => {
          stop(e);
          setBusy(true);
          setNote(null);
          api<MediaLinks>(`media/${id}/url`)
            .then((l) => setSrc(l.url))
            .catch((e) => setNote(e instanceof ApiError ? e.message : "Couldn't load the voice note. Try again."))
            .finally(() => setBusy(false));
        }}
      >
        <Play size={13} aria-hidden /> {busy ? "Loading…" : `Voice note ${voiceLength(seconds)}`}
      </button>
      <span className="muted small" role="status">
        {note ? ` ${note}` : ""}
      </span>
    </span>
  );
}

/** Why the last expert sent this booking back: shown on Unassigned until the next assign. */
export function DenyNote({
  deny,
  phone,
  wide,
  children,
}: {
  deny: LastDeny;
  phone?: string;
  /** the booking page: the whole reason, not one line */
  wide?: boolean;
  children?: ReactNode;
}) {
  const first = deny.by.name.split(" ")[0];
  return (
    <div className={`deny-note${wide ? " page-deny" : ""}`}>
      <span className="deny-who">
        Denied by {deny.by.name} · {fmtStamp(deny.at)}
      </span>
      {deny.reason && (
        <q className="deny-reason" title={deny.reason}>
          {deny.reason}
        </q>
      )}
      {deny.voice && <VoiceNote id={deny.voice.id} seconds={deny.voice.seconds} />}
      {(children || phone) && (
        <div className="bar" style={{ margin: 0 }}>
          {children}
          {phone && (
            <a className="btn sm" href={`tel:${phone}`}>
              <Phone size={13} aria-hidden /> Call {first}
            </a>
          )}
        </div>
      )}
    </div>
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
