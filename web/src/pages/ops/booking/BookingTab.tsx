import { useEffect, useState } from "react";
import { answerErrors, api, ApiError, explain } from "../../../api/client";
import type { Booking, FormPage, FormSection, FormVersion } from "../../../api/types";
import { useAuth } from "../../../auth";
import type { Answers } from "../../../lib/formSpec";
import { saveDirty } from "../../../lib/saveDirty";
import { AnswerSheet } from "../../../ui/AnswerSheet";
import { FormRenderer } from "../../../ui/FormRenderer";
import { type Stale, StaleDialog } from "../../../ui/StaleDialog";
import { Confirm, useToast } from "../../../ui/kit";
import { useUnsaved } from "../../../ui/useUnsaved";
import { nChanges } from "../../../lib/format";
import { SectionEditor } from "./SectionEditor";
import { onlySection } from "./parts";

export function BookingTab({
  booking,
  tree,
  onSaved,
  onUnsaved,
}: {
  booking: Booking;
  tree: FormVersion;
  onSaved: () => void;
  /** How many changes are not saved, for the page's tab switch (web review UI-AB-3) */
  onUnsaved?: (n: number) => void;
}) {
  const { can } = useAuth();
  const { say, fail } = useToast();
  const [values, setValues] = useState<Answers>(booking.answers);
  const [dirty, setDirty] = useState<Answers>({});
  const [stale, setStale] = useState<Stale | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<{ page: FormPage; section: FormSection } | null>(null);
  const [saving, setSaving] = useState(false);
  // typed booking changes are never lost without asking: a tab switch (the page asks), a link, closing
  // the browser tab, or opening another section's Edit (web review UI-AB-3)
  const unsaved = Object.keys(dirty).length;
  const guard = useUnsaved();
  useEffect(() => {
    onUnsaved?.(unsaved);
    guard.onDirty(unsaved > 0);
  }, [unsaved]); // eslint-disable-line react-hooks/exhaustive-deps -- tells the page, nothing more
  useEffect(() => () => onUnsaved?.(0), []); // eslint-disable-line react-hooks/exhaustive-deps -- the tab closed
  useEffect(() => {
    setValues({ ...booking.answers, ...dirty });
  }, [booking.row_version]); // eslint-disable-line react-hooks/exhaustive-deps -- takes the server's answers only for a new row version; unsaved edits stay on top
  const change = (k: string, v: unknown) => {
    setValues({ ...values, [k]: v });
    setDirty({ ...dirty, [k]: v });
    setErrors({ ...errors, [k]: "" });
  };
  const cancel = () => {
    setDirty({});
    setErrors({});
    setValues(booking.answers);
    setEditing(null);
  };
  async function save(rowVersion = booking.row_version) {
    setSaving(true);
    try {
      const r = await saveDirty(
        (rv, ch) => api(`bookings/${booking.id}`, { method: "PATCH", body: { row_version: rv, answers: ch } }),
        rowVersion,
        dirty,
      );
      if (!r.ok) return setStale(r.stale);
      setDirty({});
      setStale(null);
      setEditing(null);
      say("Saved.");
      onSaved();
    } catch (e) {
      if (answerErrors(e)) setErrors(answerErrors(e)!);
      else if (e instanceof ApiError && e.code === "FIELD_ACCESS")
        setErrors(Object.fromEntries(((e.body.keys as string[]) ?? []).map((k) => [k, "You cannot change this now."])));
      else if (e instanceof ApiError && e.code === "DUPLICATE_BOOKING_ID") setErrors({ booking_id: explain(e) });
      else fail(e);
    } finally {
      setSaving(false);
    }
  }
  const editor = editing && (
    <SectionEditor title="Booking" changes={Object.keys(dirty).length} saving={saving} onSave={() => save()} onCancel={cancel}>
      <FormRenderer
        kind="booking"
        tree={tree}
        pages={onlySection(editing.page, editing.section)}
        values={values}
        errors={errors}
        readOnlyKeys={["assigned_expert", "inspection_type"]}
        onChange={change}
      />
    </SectionEditor>
  );
  // owner, 2026-12-07: booking details change before check-in or after the inspection, never during it
  const during = booking.stage === "in_progress";
  return (
    <>
      {during && (
        <div className="banner" role="note">
          Booking details can't be changed while the inspection is in progress. You can still cancel the booking.
        </div>
      )}
      <AnswerSheet
        part={{ kind: "booking", tree, values }}
        onEdit={
          can("bookings.edit") && !during
            ? (page, section) =>
                guard.guard(() => {
                  cancel();
                  setEditing({ page, section });
                })
            : undefined
        }
        editing={editing ? { sectionId: editing.section.id, node: editor } : null}
      />
      {guard.blocker}
      {guard.leaving && (
        <Confirm
          title={`Discard ${nChanges(unsaved)}?`}
          confirmLabel="Discard"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            cancel();
            guard.leave();
          }}
          onCancel={guard.stay}
        >
          They are not saved.
        </Confirm>
      )}
      {stale && (
        <StaleDialog
          info={stale}
          mine={Object.keys(dirty)}
          onRetry={() => save(stale.rowVersion)}
          onKeep={() => setStale(null)}
          onReload={() => {
            setDirty({});
            setStale(null);
            onSaved();
          }}
        />
      )}
    </>
  );
}
