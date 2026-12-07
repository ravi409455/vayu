/** The Review tab: Ops' Review of a booking from the check-in on (docs/plan-review-and-calculation.md). The
 *  form Admin built, filled here and saved as Ops go; Show answer questions read the booking and
 *  the inspection, Calculations work out live, and one line says who changed it last and when. */
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { History } from "lucide-react";
import { api, ApiError } from "../../../api/client";
import { useList, useRefresh } from "../../../api/hooks";
import { keys } from "../../../api/keys";
import type { Booking, FormField, FormVersion, Inspection, User } from "../../../api/types";
import { fmtStamp } from "../../../lib/format";
import { sourcesOf, type Answers } from "../../../lib/formSpec";
import { FormRenderer } from "../../../ui/FormRenderer";
import { Empty, LoadError, useToast } from "../../../ui/kit";
import { CalcOverwrite } from "./CalcOverwrite";
import type { Trees } from "./parts";

type Review = {
  open: boolean;
  version: number;
  answers: Answers;
  /** suggested answers for questions still empty (their default formula) */
  defaults: Answers;
  overrides: { calc?: Record<string, number> };
  row_version: number;
  /** who changed the Review last and when; null until someone does */
  last: { by: string; at: string } | null;
};

/** Typing pauses this long before what changed is saved (no request per keystroke). */
export const SAVE_AFTER_MS = 800;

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
}: {
  booking: Booking;
  insp?: Inspection;
  trees: Trees;
  bookingTree?: FormVersion | null;
}) {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const key = keys.bookingPart(booking.id, "review");
  const { review, tree } = useReview(booking.id);
  const users = useList<User>(keys.users(), "users").data;
  const [values, setValues] = useState<Answers>({});
  const [dirty, setDirty] = useState<Answers>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const rv = useRef(0);
  useEffect(() => {
    if (!review.data) return;
    rv.current = review.data.row_version;
    setValues({ ...review.data.defaults, ...review.data.answers, ...dirty });
  }, [review.data]); // eslint-disable-line react-hooks/exhaustive-deps -- the server's answers, with what is still being typed on top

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

  // one save at a time, each sending the row version the one before it got back
  const chain = useRef<Promise<unknown>>(Promise.resolve());
  function save(body: { answers: Answers; calc?: Record<string, number | null> }, quiet = false): Promise<void> {
    const next = chain.current.catch(() => {}).then(() => send(body, quiet));
    chain.current = next;
    return next;
  }
  async function send(body: { answers: Answers; calc?: Record<string, number | null> }, quiet: boolean) {
    // the suggestions Ops saw are confirmed with their first save
    const suggested = review.data?.defaults ?? {};
    try {
      const r = await api<Review>(`bookings/${booking.id}/review`, {
        method: "PATCH",
        body: { ...body, answers: { ...suggested, ...body.answers }, row_version: rv.current },
      });
      rv.current = r.row_version;
      // what was saved leaves `dirty`; an answer changed again while this was sent stays
      setDirty((d) => Object.fromEntries(Object.entries(d).filter(([k, v]) => !(k in body.answers) || body.answers[k] !== v)));
      setErrors({});
      say("Saved.");
      await refresh(key, keys.bookingPart(booking.id, "activity"));
    } catch (e) {
      if (e instanceof ApiError && e.body.errors) setErrors(e.body.messages as Record<string, string>);
      if (!quiet) fail(e); // quiet: the caller says it (Type over has its own message)
      if (e instanceof ApiError && e.status === 409) await refresh(key); // someone else saved: show theirs
      throw e;
    }
  }
  useEffect(() => {
    if (Object.keys(dirty).length === 0) return;
    const t = setTimeout(() => void save({ answers: dirty }).catch(() => {}), SAVE_AFTER_MS);
    return () => clearTimeout(t);
  }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps -- saves what changed once typing pauses

  if (review.isError) {
    const e = review.error;
    if (e instanceof ApiError && e.body.code === "NO_REVIEW_FORM")
      return <Empty title="No Review form yet">An Admin publishes it in Forms → Review.</Empty>;
    return <LoadError error={e} what="the Review" onRetry={review.refetch} />;
  }
  if (tree.isError) return <LoadError error={tree.error} what="the Review form" onRetry={tree.refetch} />;
  if (!review.data || !tree.data) return <p className="muted">Loading…</p>;
  if (!review.data.open)
    return <Empty title="Not open yet">The Review opens once the expert has checked in and any conflict is settled.</Empty>;
  const r = review.data;
  // a suggestion says so under its question while it is still the answer shown (one typed over is
  // Ops' own); who changed the Review last is one line above it
  const notes = Object.fromEntries(
    Object.entries(r.defaults)
      .filter(([k, v]) => JSON.stringify(values[k]) === JSON.stringify(v))
      .map(([k]) => [k, "Suggested · saved with your next change"]),
  );
  const parts = insp?.answers ?? {};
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
      {r.last && (
        <p className="muted small review-last">
          <History size={13} aria-hidden /> Last changed by {r.last.by} · {fmtStamp(r.last.at)}
        </p>
      )}
      <FormRenderer
        kind="review"
        tree={tree.data}
        values={values}
        ctx={{
          booking: booking.answers,
          start: parts.start,
          inspection: parts.inspection,
          end: parts.end,
          timing: timing ?? undefined,
          overrides: r.overrides.calc,
          labels,
        }}
        errors={errors}
        notes={notes}
        sources={sources}
        bookingId={booking.id}
        onChange={(k, v) => {
          setValues((x) => ({ ...x, [k]: v }));
          setDirty((d) => ({ ...d, [k]: v }));
        }}
        action={(f) =>
          f.type === "calc" && f.config.overwrite === true ? (
            <CalcOverwrite
              f={f}
              overwritten={r.overrides.calc?.[f.key] !== undefined}
              send={(value) => save({ answers: {}, calc: { [f.key]: value } }, true)}
              onSaved={() => {}}
            />
          ) : null
        }
      />
      <p className="muted small">{Object.keys(dirty).length ? "Saving…" : "Saved as you go."}</p>
    </div>
  );
}
