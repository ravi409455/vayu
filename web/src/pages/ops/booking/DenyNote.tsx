import { Phone, Play } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { Booking, LastDeny } from "../../../api/types";
import { answerChip, voiceLength } from "../../../lib/answer";
import { fmtClock } from "../../../lib/format";
import { mediaUrl } from "../../../ui/MediaThumb";
import { Pill } from "../../../ui/kit";

/** A deny's voice note: fetched and played only when Ops press Play (signed link, Ops / Admin). */
export function VoiceNote({ id, seconds }: { id: string; seconds: number }) {
  const [src, setSrc] = useState<string | null>(null);
  const [gone, setGone] = useState(false);
  if (gone) return <span className="muted small">Voice note deleted after 90 days</span>;
  if (src) return <audio className="voice-player" controls autoPlay src={src} aria-label={`Voice note ${voiceLength(seconds)}`} />;
  return (
    <button
      type="button"
      className="sm voice-btn"
      onClick={(e) => {
        e.stopPropagation(); // inside a clickable row
        void mediaUrl(id).then((l) => (l?.url ? setSrc(l.url) : setGone(!!l?.removed)));
      }}
    >
      <Play size={13} aria-hidden /> Voice note {voiceLength(seconds)}
    </button>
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
        Denied by {deny.by.name} · {fmtClock(deny.at)}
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

/** The expert's answer on an assigned booking (Bookings rows and board, booking header). */
export function AnswerPill({ booking }: { booking: Booking }) {
  const c = booking.stage === "assigned" ? answerChip(booking.answer) : null;
  return c ? <Pill tone={c.tone}>{c.text}</Pill> : null;
}
