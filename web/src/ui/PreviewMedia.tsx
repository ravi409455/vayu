import { FileText, ImageOff } from "lucide-react";
import { useState } from "react";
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
    <img className="preview-media" src={links.url} alt="" />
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
