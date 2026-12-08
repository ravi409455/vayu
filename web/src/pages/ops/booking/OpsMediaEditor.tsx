import { Plus, RefreshCw, Undo2 } from "lucide-react";
import type { Booking, Inspection } from "../../../api/types";
import { Thumb } from "../../../ui/MediaThumb";
import { FilePick } from "./FilePick";
import type { MediaField } from "./parts";
import { useOpsFiles } from "./useOpsFiles";

/** A file Ops picked in the section editor: uploaded, but put into the inspection only on Save. */
export type StagedFile = { part: string; fieldKey: string; id: string; replaces?: string; preview: string };

/** A media field in the Inspection edit view (owner-approved layout): each file is a tile with its own
 *  Replace, an "Add" tile while there is room, and new files marked "Not saved" (Undo) until Save. */
export function OpsMediaEditor({
  booking,
  insp,
  f,
  ids,
  staged,
  onStage,
  onUndo,
}: {
  booking: Booking;
  insp?: Inspection;
  f: MediaField;
  ids: string[];
  /** this field's files picked and not saved yet */
  staged: StagedFile[];
  onStage: (s: StagedFile) => void;
  onUndo: (id: string) => void;
}) {
  const ops = useOpsFiles(booking, f, () => {}, undefined, insp);
  const video = f.type === "video";
  const added = staged.filter((s) => !s.replaces);
  const room = f.max - ids.length - added.length;
  async function put(file: File, replaces?: string) {
    const id = await ops.stage(file, replaces);
    if (id) onStage({ part: f.part, fieldKey: f.key, id, replaces, preview: URL.createObjectURL(file) });
  }
  const fresh = (s: StagedFile, name: string) => (
    <div className="ops-tile fresh" key={s.id}>
      {video ? <video className="thumb" src={s.preview} muted /> : <img className="thumb" src={s.preview} alt="" />}
      <span className="ops-new">Not saved</span>
      <button type="button" className="ops-on-tile" aria-label={`Undo ${name}`} onClick={() => onUndo(s.id)}>
        <Undo2 size={13} aria-hidden /> Undo
      </button>
    </div>
  );
  return (
    <div className="ops-media">
      <span className="ops-count">
        {ids.length + added.length} of {f.max}
      </span>
      <div className="ops-tiles">
        {ids.map((id, i) => {
          const swap = staged.find((s) => s.replaces === id);
          if (swap) return fresh(swap, `${f.label} ${i + 1}`);
          return (
            <div className="ops-tile" key={id}>
              <Thumb id={id} video={video} />
              {ops.allowed && (
                <FilePick
                  className="ops-on-tile"
                  busy={ops.busy}
                  accept={ops.accept}
                  label={`Replace ${f.label}${ids.length > 1 ? ` ${i + 1}` : ""}`}
                  onPick={(fs) => fs[0] && void put(fs[0], id)}
                >
                  <RefreshCw size={13} aria-hidden /> Replace
                </FilePick>
              )}
            </div>
          );
        })}
        {added.map((s, i) => fresh(s, `new ${f.label} ${i + 1}`))}
        {ops.allowed && room > 0 && (
          <FilePick
            className="ops-add"
            busy={ops.busy}
            accept={ops.accept}
            multiple={room > 1}
            label={`Add to ${f.label}`}
            onPick={(fs) => fs.slice(0, room).forEach((file) => void put(file))}
          >
            <Plus size={14} aria-hidden /> {ops.busy ? "Uploading…" : `Add ${ops.noun}`}
          </FilePick>
        )}
        {ids.length + added.length === 0 && !ops.allowed && <p className="muted small">No {video ? "videos" : "files"} yet.</p>}
      </div>
    </div>
  );
}
