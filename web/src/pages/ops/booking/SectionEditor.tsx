/** Edit one section in place: its inputs, and a bar pinned to the bottom of the screen with what
 *  changed, Cancel and Save (owner, 2026-12-09: a long section hid its buttons). A refused save turns
 *  the bar red and says why, with "Show me" to go to the first question that needs something. */
export function SectionEditor({
  title,
  children,
  onSave,
  onCancel,
  saving,
  changes,
  refused,
  onShow,
}: {
  title: string;
  children: React.ReactNode;
  onSave: () => void;
  onCancel: () => void;
  saving: boolean;
  changes: number;
  refused?: string | null;
  onShow?: () => void;
}) {
  return (
    <>
      <div className="two-col">{children}</div>
      <div className={`edit-bar${refused ? " refused" : ""}`} role={refused ? "alert" : undefined}>
        <span className="grow">
          {refused ? (
            <>
              {refused}{" "}
              <button type="button" className="link" onClick={onShow}>
                Show me
              </button>
            </>
          ) : changes ? (
            `${changes} change${changes === 1 ? "" : "s"}`
          ) : (
            <span className="muted">No changes</span>
          )}
        </span>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="primary" disabled={!changes || saving} onClick={onSave}>
          {saving ? "Saving…" : "Save changes"}
        </button>
      </div>
    </>
  );
}
