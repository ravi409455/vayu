import { FileText, ImageOff, Minus, Plus } from "lucide-react";
import { useRef, useState } from "react";
import { Modal } from "./kit";
import { isPdf, REMOVED_NOTE, Thumb, useMediaUrl } from "./MediaThumb";

/** A photo or video large, in place. [onOpen]: a click on the photo opens the large viewer (the
 *  side panel); without it the photo is the large view itself, at full size (beta #10). */
export function PreviewMedia({ id, video, onOpen }: { id: string; video: boolean; onOpen?: () => void }) {
  const links = useMediaUrl(id);
  if (!links) return <div className="preview-media empty" role="img" aria-label="Not ready yet" />;
  if (links.removed)
    return (
      <div className="preview-media doc" role="note">
        <ImageOff size={40} aria-hidden />
        <span>{REMOVED_NOTE}.</span>
      </div>
    );
  if (isPdf(links))
    return (
      <a className="preview-media doc" href={links.url} target="_blank" rel="noreferrer">
        <FileText size={40} aria-hidden />
        <span>Open the PDF</span>
      </a>
    );
  if (video) return <video className="preview-media" src={links.url} controls preload="metadata" />;
  return onOpen ? (
    <button type="button" className="preview-open" aria-label="Open larger" onClick={onOpen}>
      <img className="preview-media" src={links.preview_url ?? links.url} alt="" />
    </button>
  ) : (
    <ZoomImg key={links.url} src={links.url} />
  );
}

export const ZOOMS = [1, 1.5, 2, 3, 4];

/** The full-size photo with small − / 100% / + buttons in its corner; once zoomed in, drag to move
 *  around; 100% shows the whole photo again (owner). A new photo starts whole (keyed by its link). */
function ZoomImg({ src }: { src: string }) {
  const [step, setStep] = useState(0);
  const [at, setAt] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const z = ZOOMS[step]!;
  // never past the photo's edge: at zoom z it may move (z − 1) / 2 of the box each way
  const clamp = (v: { x: number; y: number }, zoom = z) => {
    const w = ((box.current?.clientWidth ?? 0) * (zoom - 1)) / 2;
    const h = ((box.current?.clientHeight ?? 0) * (zoom - 1)) / 2;
    return { x: Math.max(-w, Math.min(w, v.x)), y: Math.max(-h, Math.min(h, v.y)) };
  };
  const go = (next: number) => {
    setStep(next);
    setAt((a) => clamp(a, ZOOMS[next]!));
  };
  return (
    <div
      ref={box}
      className={`zoom-box${z > 1 ? " zoomed" : ""}`}
      onPointerDown={(e) => {
        if (z === 1) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { x: at.x, y: at.y, px: e.clientX, py: e.clientY };
      }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (d) setAt(clamp({ x: d.x + e.clientX - d.px, y: d.y + e.clientY - d.py }));
      }}
      onPointerUp={() => (drag.current = null)}
      onPointerCancel={() => (drag.current = null)}
    >
      <img
        className="preview-media"
        src={src}
        alt=""
        draggable={false}
        style={{ transform: `translate(${at.x}px, ${at.y}px) scale(${z})` }}
      />
      <div className="zoom-bar" role="group" aria-label="Zoom" onPointerDown={(e) => e.stopPropagation()}>
        <button type="button" aria-label="Zoom out" disabled={step === 0} onClick={() => go(step - 1)}>
          <Minus size={14} aria-hidden />
        </button>
        <button type="button" aria-label="Whole photo" title="Whole photo" onClick={() => go(0)}>
          {Math.round(z * 100)}%
        </button>
        <button type="button" aria-label="Zoom in" disabled={step === ZOOMS.length - 1} onClick={() => go(step + 1)}>
          <Plus size={14} aria-hidden />
        </button>
      </div>
    </div>
  );
}

/** The pop-up viewer the Review tab uses, for one file. */
export function MediaViewer({ id, video, title, onClose }: { id: string; video: boolean; title: string; onClose: () => void }) {
  return (
    <Modal title={title} wide onClose={onClose}>
      <PreviewMedia id={id} video={video} />
    </Modal>
  );
}

/** Thumbnails that each open the viewer on a click (Inspection data, beta #10). */
export function OpenThumbs({ ids, video, label, size }: { ids: string[]; video: boolean; label: string; size?: number }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      {ids.map((id, i) => (
        <button
          key={id}
          type="button"
          className="thumb-open"
          aria-label={`Open ${label} ${i + 1} of ${ids.length}`}
          onClick={() => setOpen(id)}
        >
          <Thumb id={id} video={video} size={size} />
        </button>
      ))}
      {open && <MediaViewer id={open} video={video} title={label} onClose={() => setOpen(null)} />}
    </>
  );
}
