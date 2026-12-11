/** The Review's changes and their saving (owner, 2026-12-11: saved when Ops press Save, no autosave).
 *  Each change remembers the saved answer it was made over. When the Review comes back newer (someone
 *  else saved, or a recalculation), a change whose question someone else changed meanwhile gives way:
 *  their answer shows, never overwritten; the other changes stay. */
import { useEffect, useRef, useState } from "react";
import { api, ApiError, explain } from "../../../api/client";
import { useRefresh } from "../../../api/hooks";
import { keys } from "../../../api/keys";
import type { Answers } from "../../../lib/formSpec";
import { discardFile } from "../../../lib/uploadManager";
import { useToast } from "../../../ui/kit";
import type { StagedFile } from "./OpsMediaEditor";

export type Review = {
  open: boolean;
  version: number;
  answers: Answers;
  /** suggested answers for questions still empty (their default formula) */
  defaults: Answers;
  overrides: { calc?: Record<string, number> };
  row_version: number;
  /** Show answer questions this person may change here ("form.key"; beta round 2) */
  editable_sources?: string[];
  /** questions this person sees but may not change (their access is "view") */
  view_only?: string[];
  /** who changed the Review last and when; null until someone does */
  last: { by: string; at: string } | null;
  /** the assigned expert's facts its formulas read (the server's EXPERT_FACTS) */
  expert?: { travel_rate: number | null };
};
export type Staged = StagedFile & { ref: string };
/** changes to shown answers, saved to the original question: ref -> [as seen, new] */
export type SourceChanges = Record<string, [unknown, unknown]>;
type Body = { answers: Answers; calc?: Record<string, number | null>; sources?: SourceChanges };

const json = (v: unknown) => JSON.stringify(v ?? null);
/** A question's saved answer as Ops see it: its answer, else the suggestion (which any save confirms). */
const savedOf = (r: Review, k: string) => (k in r.answers ? r.answers[k] : (r.defaults[k] ?? null));
const without = <T>(o: Record<string, T>, gone: (k: string, v: T) => boolean) =>
  Object.fromEntries(Object.entries(o).filter(([k, v]) => !gone(k, v)));

export function useReviewSave(bookingId: string, review: Review | undefined, labelOf: (key: string) => string) {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const key = keys.bookingPart(bookingId, "review");
  const [dirty, setDirty] = useState<Answers>({});
  const [srcDirty, setSrcDirty] = useState<SourceChanges>({});
  // a change its own form won't take yet (UPI needs its screenshot): it waits, with the reason
  const [srcWaiting, setSrcWaiting] = useState<Record<string, string>>({});
  const [staged, setStaged] = useState<Staged[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  // why the last save failed, or whose answers gave way; cleared by the next change
  const [problem, setProblem] = useState("");
  const rv = useRef<number | null>(null); // null until the Review was read once
  const latest = useRef(review);
  latest.current = review;
  // the saved answer each change was made over
  const base = useRef<Answers>({});
  // the changes as they are now (the tab closing, a save's catch after later renders)
  const now = useRef({ dirty, staged, saving });
  now.current = { dirty, staged, saving };

  useEffect(() => {
    if (!review) return;
    if (rv.current !== null && review.row_version > rv.current) {
      // saved meanwhile by someone else: their answer wins where it differs from what Ops changed over
      const theirs = Object.keys(now.current.dirty).filter((k) => k in base.current && json(savedOf(review, k)) !== json(base.current[k]));
      if (theirs.length) {
        setDirty((d) => without(d, (k) => theirs.includes(k)));
        theirs.forEach((k) => delete base.current[k]);
        setProblem(
          `Someone else changed ${theirs.map(labelOf).join(", ")} meanwhile; their answer is shown. ` +
            "Your other changes are kept: press Save.",
        );
      }
    }
    rv.current = Math.max(rv.current ?? 0, review.row_version); // an older copy never takes it back
  }, [review]); // eslint-disable-line react-hooks/exhaustive-deps -- a newer Review, once

  function dropStaged(keep: (s: Staged) => boolean) {
    now.current.staged
      .filter((x) => !keep(x))
      .forEach((x) => {
        URL.revokeObjectURL(x.preview);
        void discardFile(x.id); // uploaded but never put in: taken back
      });
    setStaged((all) => all.filter(keep));
  }
  // the tab closes: files picked and not put in are taken back (not while a save may still put them in)
  useEffect(
    () => () => {
      if (!now.current.saving) now.current.staged.forEach((x) => void discardFile(x.id));
    },
    [],
  );

  // one save at a time, each sending the row version the one before it got back
  const chain = useRef<Promise<unknown>>(Promise.resolve());
  function save(body: Body, quiet = false): Promise<void> {
    const next = chain.current.catch(() => {}).then(() => send(body, quiet));
    chain.current = next;
    return next;
  }
  async function send(body: Body, quiet: boolean) {
    try {
      const r = await api<Review>(`bookings/${bookingId}/review`, {
        method: "PATCH",
        // the suggestions Ops saw are confirmed with their first save
        body: { ...body, answers: { ...latest.current?.defaults, ...body.answers }, row_version: rv.current ?? 0 },
      });
      rv.current = r.row_version;
      // what was saved leaves the changes; an answer changed again while this was sent stays
      const done = (k: string, v: unknown) => k in body.answers && body.answers[k] === v;
      // saved: its saved answer is now what was sent (one changed again since is made over that)
      Object.keys(body.answers).forEach((k) => {
        if (done(k, now.current.dirty[k])) delete base.current[k];
        else if (k in base.current) base.current[k] = savedOf(r, k); // as the server stored it
      });
      setDirty((d) => without(d, done));
      const sent = body.sources ?? {};
      setSrcDirty((d) => without(d, (k, v) => sent[k]?.[1] === v[1]));
      setSrcWaiting((w) => without(w, (k) => k in sent));
      setStaged((all) => all.filter((x) => !(x.ref in sent)));
      setErrors({});
      setProblem("");
      say("Saved.");
      // an original answer changed: the booking, its inspection and report read it again
      await refresh(Object.keys(sent).length ? keys.booking(bookingId) : key, keys.bookingPart(bookingId, "activity"));
    } catch (e) {
      if (e instanceof ApiError && e.body.errors) setErrors(e.body.messages as Record<string, string>);
      if (!quiet) setProblem(`Not saved: ${explain(e)}`);
      const code = e instanceof ApiError ? e.code : "";
      if (!quiet && code !== "STALE_REVIEW") fail(e); // quiet: the caller says it
      if (body.sources && (code === "SOURCE_NEEDS_MORE" || code === "SOURCE_NOT_ASKED")) {
        // waits for what its form needs; every change sent with it waits too
        const why = explain(e);
        setSrcWaiting((w) => ({ ...w, ...Object.fromEntries(Object.keys(body.sources!).map((k) => [k, why])) }));
      } else if (body.sources && code !== "STALE_REVIEW") {
        // refused for good (its answer changed meanwhile, …): dropped, the saved answer shows again
        setSrcDirty((d) => without(d, (k) => k in body.sources!));
        dropStaged((x) => !(x.ref in body.sources!));
      }
      // someone else saved the Review first: theirs loads, and the changes over it give way (above)
      if (code === "STALE_REVIEW") await refresh(key, ...(body.sources ? [keys.booking(bookingId)] : []));
      throw e;
    }
  }

  function saveNow() {
    setSaving(true);
    void save({ answers: dirty, ...(Object.keys(srcDirty).length ? { sources: srcDirty } : {}) })
      .catch(() => {})
      .finally(() => setSaving(false));
  }
  function change(k: string, v: unknown) {
    if (!(k in base.current)) base.current[k] = latest.current ? savedOf(latest.current, k) : null;
    setProblem("");
    setDirty((d) => ({ ...d, [k]: v }));
  }
  function changeSources(f: (d: SourceChanges) => SourceChanges) {
    setProblem("");
    setSrcDirty(f);
  }
  /** Ops chose Discard: every change not saved is dropped, the saved answers show again. */
  function discard() {
    dropStaged(() => false);
    setDirty({});
    setSrcDirty({});
    setSrcWaiting({});
    setErrors({});
    setProblem("");
    base.current = {};
  }
  function undoSource(ref: string) {
    setSrcDirty((d) => without(d, (k) => k === ref));
    setSrcWaiting((w) => without(w, (k) => k === ref));
    dropStaged((x) => x.ref !== ref);
  }

  const unsaved = Object.keys(dirty).length + Object.keys(srcDirty).length;
  return {
    ...{ dirty, srcDirty, srcWaiting, staged, setStaged, errors, saving, problem, unsaved },
    ...{ save, saveNow, change, changeSources, undoSource, dropStaged, discard },
  };
}
