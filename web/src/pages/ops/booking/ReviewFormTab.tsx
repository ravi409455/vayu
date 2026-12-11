/** The Review tab: Ops' Review of a booking from the check-in on (docs/plan-review-and-calculation.md). The
 *  form Admin built, filled here and saved when Ops press Save (useReviewSave); Show answer questions
 *  read the booking and the inspection, Calculations work out live, and one line says who changed it
 *  last and when. */
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { History } from "lucide-react";
import { api, ApiError } from "../../../api/client";
import { useList, useRefresh } from "../../../api/hooks";
import { keys } from "../../../api/keys";
import type { Booking, FormField, FormVersion, Inspection, User } from "../../../api/types";
import { fmtStamp, nChanges } from "../../../lib/format";
import { sourcesOf, type Answers } from "../../../lib/formSpec";
import { FormRenderer } from "../../../ui/FormRenderer";
import { Confirm, Empty, LoadError, useToast } from "../../../ui/kit";
import { useUnsaved } from "../../../ui/useUnsaved";
import { CalcOverwrite } from "./CalcOverwrite";
import { OpsMediaEditor } from "./OpsMediaEditor";
import { toMediaField, type Part } from "./parts";
import type { Trees } from "./parts";
import { useReviewSave, type Review } from "./useReviewSave";

/** A booking's Review and the form version it uses (shared by the tab and the activity names). */
export function useReview(bookingId: string, enabled = true) {
  const review = useQuery({
    queryKey: keys.bookingPart(bookingId, "review"),
    enabled,
    queryFn: ({ signal }) => api<Review>(`bookings/${bookingId}/review`, { signal }),
    retry: (n, e) => !(e instanceof ApiError && e.status === 409) && n < 2,
  });
  const version = review.data?.version;
  const tree = useQuery({
    queryKey: keys.formVersion(version),
    enabled: version !== undefined,
    queryFn: ({ signal }) => api<FormVersion>(`form-versions/${version}`, { signal }),
  });
  return { review, tree };
}

export function ReviewFormTab({
  booking,
  insp,
  trees,
  bookingTree,
  onUnsaved,
}: {
  booking: Booking;
  insp?: Inspection;
  trees: Trees;
  bookingTree?: FormVersion | null;
  /** how many changes are not saved: the booking page asks before a tab switch drops them */
  onUnsaved?: (n: number) => void;
}) {
  const { fail } = useToast();
  const refresh = useRefresh();
  const { review, tree } = useReview(booking.id);
  const users = useList<User>(keys.users(), "users").data;
  const fields = useMemo(() => tree.data?.pages.flatMap((p) => p.sections.flatMap((s) => s.fields)) ?? [], [tree.data]);
  const s = useReviewSave(booking.id, review.data, (k) => fields.find((f) => f.key === k)?.label || k);
  // the server's answers, with the changes not saved on top
  const values: Answers = useMemo(
    () => (review.data ? { ...review.data.defaults, ...review.data.answers, ...s.dirty } : {}),
    [review.data, s.dirty],
  );

  const sources = useMemo(
    () => sourcesOf({ booking: bookingTree, start: trees.start, inspection: trees.inspection, end: trees.end }),
    [bookingTree, trees.start, trees.inspection, trees.end],
  );
  // a user question in a formula is matched by the person's username, as on the server
  const labels = useMemo(() => {
    const names = Object.fromEntries((users ?? []).map((u) => [String(u.id), u.username]));
    const all = { ...sources, ...sourcesOf({ review: tree.data }) };
    return Object.fromEntries(
      Object.entries(all)
        .filter(([, f]) => f.type === "user_picker")
        .map(([ref]) => [ref, names]),
    );
  }, [users, sources, tree.data]);

  // nothing is lost without asking: a tab switch (the booking page), a link out, closing the browser tab
  const guard = useUnsaved();
  const [discarding, setDiscarding] = useState(false);
  useEffect(() => {
    onUnsaved?.(s.unsaved);
    guard.onDirty(s.unsaved > 0);
  }, [s.unsaved]); // eslint-disable-line react-hooks/exhaustive-deps -- tells the page, nothing more
  useEffect(() => () => onUnsaved?.(0), []); // eslint-disable-line react-hooks/exhaustive-deps -- the tab closed

  // asking before changes not saved are lost goes on whatever shows (a form loading, the Review closing)
  const asking = (
    <>
      {guard.blocker}
      {guard.leaving && (
        <Confirm
          title={`Discard ${nChanges(s.unsaved)}?`}
          confirmLabel="Discard"
          cancelLabel="Keep editing"
          danger
          onConfirm={guard.leave}
          onCancel={guard.stay}
        >
          They are not saved.
        </Confirm>
      )}
    </>
  );
  // a reload that fails keeps the form (and its changes) on screen; only a first load that failed shows the error
  const instead =
    review.isError && !review.data ? (
      review.error instanceof ApiError && review.error.body.code === "NO_REVIEW_FORM" ? (
        <Empty title="No Review form yet">An Admin publishes it in Forms → Review.</Empty>
      ) : (
        <LoadError error={review.error} what="the Review" onRetry={review.refetch} />
      )
    ) : tree.isError && !tree.data ? (
      <LoadError error={tree.error} what="the Review form" onRetry={tree.refetch} />
    ) : !review.data || !tree.data ? (
      <p className="muted">Loading…</p>
    ) : !review.data.open ? (
      <Empty title="Not open yet">The Review opens once the expert has checked in and any conflict is settled.</Empty>
    ) : null;
  if (instead || !review.data || !tree.data)
    return (
      <>
        {instead}
        {asking}
      </>
    );
  const r = review.data;
  // a suggestion says so under its question while it is still the answer shown (one typed over is
  // Ops' own); who changed the Review last is one line above it
  const notes = Object.fromEntries(
    Object.entries(r.defaults)
      .filter(([k, v]) => JSON.stringify(values[k]) === JSON.stringify(v))
      .map(([k]) => [k, "Suggested · saved with your next change"]),
  );
  // shown answers being changed here read as the new value until saved
  const parts0: Record<string, Answers | undefined> = { ...(insp?.answers ?? {}) };
  const parts = { ...parts0 };
  const bookingAnswers: Answers = { ...booking.answers };
  for (const [ref, [, v]] of Object.entries(s.srcDirty)) {
    const [ns, k] = ref.split(".") as [string, string];
    if (ns === "booking") bookingAnswers[k] = v;
    else parts[ns] = { ...(parts[ns] ?? {}), [k]: v };
  }
  const seen = (ref: string) => {
    const [ns, k] = ref.split(".") as [string, string];
    return ns === "booking" ? booking.answers[k] : parts0[ns]?.[k];
  };
  // what Vayu knows of the timing, as the server's TIMING_FACTS; unknown stays empty
  const t = booking.timing;
  const timing = t && {
    late: t.late_minutes === null ? null : t.late,
    late_minutes: t.late_minutes,
    quick: t.duration_minutes === null ? null : t.quick,
    duration_minutes: t.duration_minutes,
  };
  return (
    <div className="review-form two-col">
      {/* only while something is changed (owner, 2026-12-11, option B): at the top, kept in view */}
      {(s.unsaved > 0 || s.saving || s.problem) && (
        <div className={`changes-bar${s.problem ? " bad" : ""}`} role="region" aria-label="Changes not saved">
          <span role="status" className="grow">
            {s.problem || (s.saving ? "Saving…" : `${nChanges(s.unsaved)} not saved`)}
          </span>
          {s.unsaved > 0 && (
            <button disabled={s.saving} onClick={() => setDiscarding(true)}>
              Discard
            </button>
          )}
          {s.unsaved > 0 && (
            <button className="primary" disabled={s.saving} onClick={s.saveNow}>
              {s.saving ? "Saving…" : "Save"}
            </button>
          )}
        </div>
      )}
      {discarding && (
        <Confirm
          title={`Discard ${nChanges(s.unsaved)}?`}
          confirmLabel="Discard"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            s.discard();
            setDiscarding(false);
          }}
          onCancel={() => setDiscarding(false)}
        >
          They are not saved.
        </Confirm>
      )}
      {r.last && (
        <p className="muted small review-last">
          <History size={13} aria-hidden /> Last changed by {r.last.by} · {fmtStamp(r.last.at)}
        </p>
      )}
      <FormRenderer
        kind="review"
        readOnlyKeys={r.view_only}
        tree={tree.data}
        values={values}
        ctx={{
          booking: bookingAnswers,
          start: parts.start,
          inspection: parts.inspection,
          end: parts.end,
          timing: timing ?? undefined,
          expert: r.expert,
          overrides: r.overrides.calc,
          labels,
        }}
        errors={s.errors}
        notes={notes}
        sources={sources}
        editableSources={r.editable_sources}
        onSourceChange={(ref, v) => s.changeSources((d) => ({ ...d, [ref]: [ref in d ? d[ref]![0] : (seen(ref) ?? null), v] }))}
        sourceErrors={s.srcWaiting}
        onSourceUndo={s.undoSource}
        sourceMedia={(source, ref) => {
          const [ns] = ref.split(".") as [Part];
          const have = ((seen(ref) as string[] | undefined) ?? []).map(String);
          return (
            <OpsMediaEditor
              booking={booking}
              insp={insp}
              f={toMediaField(source, ns, "")}
              ids={have}
              staged={s.staged.filter((x) => x.ref === ref)}
              onStage={(x) => {
                if (x.replaces) {
                  // a replacement changes nothing the form checks: put in at once
                  void api(`media/${x.id}/attach`, { body: { replaces: x.replaces } })
                    .then(() => refresh(keys.booking(booking.id)))
                    .catch(fail)
                    .finally(() => URL.revokeObjectURL(x.preview));
                  return;
                }
                s.setStaged((all) => [...all, { ...x, ref }]);
                s.changeSources((d) => ({
                  ...d,
                  [ref]: [ref in d ? d[ref]![0] : (seen(ref) ?? null), [...((d[ref]?.[1] as string[]) ?? have), x.id]],
                }));
              }}
              onUndo={(id) => {
                s.changeSources((d) => {
                  const now = ((d[ref]?.[1] as string[]) ?? []).filter((i) => i !== id);
                  const { [ref]: _gone, ...rest } = d;
                  return now.length > have.length ? { ...rest, [ref]: [d[ref]![0], now] } : rest;
                });
                s.dropStaged((x) => x.id !== id);
              }}
            />
          );
        }}
        bookingId={booking.id}
        onChange={s.change}
        action={(f) =>
          f.type === "calc" && f.config.overwrite === true ? (
            <CalcOverwrite
              f={f}
              overwritten={r.overrides.calc?.[f.key] !== undefined}
              send={(value) => s.save({ answers: {}, calc: { [f.key]: value } }, true)}
              onSaved={() => {}}
            />
          ) : null
        }
      />
      {asking}
    </div>
  );
}
