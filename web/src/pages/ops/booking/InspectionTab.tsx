import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { answerErrors, api, ApiError } from "../../../api/client";
import type { Booking, FormField, FormPage, FormSection, FormVersion, Inspection } from "../../../api/types";
import { useAuth } from "../../../auth";
import { missingFields, sourcesOf } from "../../../lib/formSpec";
import { fmtStamp } from "../../../lib/format";
import { saveDirty } from "../../../lib/saveDirty";
import { isEmpty } from "../../../rules/rules";
import { AnswerSheet, defectOf, readableFields, type SheetFilter } from "../../../ui/AnswerSheet";
import { FormRenderer } from "../../../ui/FormRenderer";
import { type Stale, StaleDialog } from "../../../ui/StaleDialog";
import { Confirm, Empty, Modal, useToast } from "../../../ui/kit";
import { OpsMediaEditor, type StagedFile } from "./OpsMediaEditor";
import { discardFile } from "../../../lib/uploadManager";
import { CalcOverwrite } from "./CalcOverwrite";
import { SectionEditor } from "./SectionEditor";
import { type Activity, NO_ANSWERS, onlySection, type Part, PART_ORDER, type Parts, toMediaField, type Trees } from "./parts";

type Editing = { part: Part; page: FormPage; section: FormSection; focus?: string };

/** Every "part.key" a rule reads. */
function varsOf(rule: unknown): string[] {
  if (Array.isArray(rule)) return rule.flatMap(varsOf);
  if (rule && typeof rule === "object") {
    const o = rule as Record<string, unknown>;
    return typeof o.var === "string" ? [o.var] : Object.values(o).flatMap(varsOf);
  }
  return [];
}
const shown = (f: FormField, v: unknown) => {
  const opts = (f.config.options as { key: string; label: string }[] | undefined) ?? [];
  return (Array.isArray(v) ? v : [v]).map((k) => opts.find((o) => o.key === k)?.label ?? String(k)).join(", ");
};
const listed = (names: string[]) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);

/** A refused save in words: each question's reason (a photo "needed because Windshield is
 *  'Scratches'"), and one line for the bar. */
export function explainRefusal(
  tree: Pick<FormVersion, "pages">,
  part: Part,
  values: Record<string, unknown>,
  errs: Record<string, string>,
) {
  const fields = tree.pages.flatMap((p) => p.sections.flatMap((s) => s.fields));
  const byKey = (k: string) => fields.find((f) => f.key === k);
  const errors = { ...errs };
  const needed: string[] = [];
  const other: string[] = [];
  for (const [k, m] of Object.entries(errs)) {
    const f = byKey(k);
    const name = f?.label || k;
    if (!/required|needed/i.test(m)) {
      other.push(name);
      continue;
    }
    needed.push(name);
    // what made it needed: its "required if" rule, or, for a question always required, the rule that shows it
    const why = varsOf(f?.required_if ?? (f?.required ? f.show_if : null))
      .map((v) => {
        const [p, key] = v.split(".");
        const g = p === part && key ? byKey(key) : undefined;
        return g && !isEmpty(values[key!]) ? `${g.label} is "${shown(g, values[key!])}"` : null;
      })
      .filter(Boolean);
    if (why.length) errors[k] = `Needed because ${why.join(" and ")}.`;
  }
  const text = [
    needed.length ? `${listed(needed)} ${needed.length > 1 ? "are" : "is"} needed.` : "",
    other.length ? `${listed(other)} ${other.length > 1 ? "need" : "needs"} a fix.` : "",
  ]
    .filter(Boolean)
    .join(" ");
  return { errors, text: `Not saved: ${text}` };
}

export function InspectionTab({
  booking,
  insp,
  trees,
  activity,
  onSaved,
  expertName,
  onUnsaved,
}: {
  booking: Booking;
  insp?: Inspection;
  trees: Trees;
  activity: Activity[];
  onSaved: () => void;
  expertName?: string;
  /** how many changes are not saved yet: the page asks before a tab switch throws them away */
  onUnsaved?: (n: number) => void;
}) {
  const { can } = useAuth();
  const { say, fail } = useToast();
  const [vals, setVals] = useState<Parts>(NO_ANSWERS);
  const [dirty, setDirty] = useState<Parts>(NO_ANSWERS);
  const [stale, setStale] = useState<Stale | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState<SheetFilter>("all");
  const [showChecks, setShowChecks] = useState(false);
  const [editing, setEditing] = useState<Editing | null>(null);
  // a save the server refused, in words for the bar ("Not saved: Windshield Photo is needed.")
  const [refused, setRefused] = useState<string | null>(null);
  // what waits for "Discard N changes?": opening another section, Cancel / Esc, or a link
  const [asking, setAsking] = useState<{ then: () => void } | null>(null);
  // the answer the page goes back to after Save or Cancel (owner: reach the exact checkpoint)
  const back = useRef<string | null>(null);
  const navigate = useNavigate();
  const [saving, setSaving] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [taking, setTaking] = useState(false);
  const [giving, setGiving] = useState(false);
  // photos and files picked in the section editor: uploaded, put in only on Save (owner)
  const [staged, setStaged] = useState<StagedFile[]>([]);
  const rv = insp?.row_version;
  const fromServer = (i: Inspection, d: Parts): Parts => ({
    inspection: { ...(i.answers.inspection ?? {}), ...d.inspection },
    start: { ...(i.answers.start ?? {}), ...d.start },
    end: { ...(i.answers.end ?? {}), ...d.end },
  });
  useEffect(() => {
    if (insp) setVals(fromServer(insp, dirty));
  }, [insp?.id, rv]); // eslint-disable-line react-hooks/exhaustive-deps -- takes the server's answers only for a new inspection or row version; unsaved edits stay on top
  const edited = useMemo(() => {
    const out: Record<Part, Set<string>> = { inspection: new Set(), start: new Set(), end: new Set() };
    activity
      .filter((r) => r.kind === "inspection_edited" && r.by && r.by.role !== "expert")
      .forEach((r) =>
        r.keys.forEach((k) => {
          const [part, key] = k.split(".");
          if (part && key && part in out) out[part as Part].add(key);
        }),
      );
    return out;
  }, [activity]);
  const unsaved = PART_ORDER.reduce((n, p) => n + Object.keys(dirty[p]).length, 0) + staged.length;
  const cancelRef = useRef<() => void>(() => {});
  useEffect(() => onUnsaved?.(unsaved), [unsaved]); // eslint-disable-line react-hooks/exhaustive-deps -- tells the page, nothing more
  // nothing is lost without asking: closing or reloading the tab, or a link to another page
  useEffect(() => {
    if (!unsaved) return;
    const leave = (e: BeforeUnloadEvent) => e.preventDefault();
    const link = (e: MouseEvent) => {
      const a = (e.target as Element).closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || a.target === "_blank" || e.metaKey || e.ctrlKey || e.shiftKey || a.origin !== location.origin) return;
      if (a.closest(".review-index") || a.getAttribute("href")?.startsWith("#")) return; // jumps within this page
      e.preventDefault();
      e.stopPropagation();
      const to = a.pathname + a.search + a.hash;
      setAsking({
        then: () => {
          cancelRef.current();
          navigate(to);
        },
      });
    };
    window.addEventListener("beforeunload", leave);
    document.addEventListener("click", link, true);
    return () => {
      window.removeEventListener("beforeunload", leave);
      document.removeEventListener("click", link, true);
    };
  }, [unsaved, navigate]);
  // Esc cancels the edit (asking first when something changed); a dialog's own Esc comes first
  const tryCancelRef = useRef<() => void>(() => {});
  useEffect(() => {
    if (!editing) return;
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector('[role="dialog"], [role="alertdialog"]'))
        tryCancelRef.current();
    };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [editing]);
  // open at the answer that was clicked (outlined); after Save or Cancel, back to it in the read view
  useEffect(() => {
    requestAnimationFrame(() => {
      if (editing) {
        const el = editing.focus
          ? document.querySelector(`.sheet-edit [data-field="${CSS.escape(editing.focus)}"]`)
          : document.querySelector(".sheet-edit");
        el?.scrollIntoView({ block: editing.focus ? "center" : "start" });
        el?.classList.toggle("is-focus", !!editing.focus);
      } else if (back.current) {
        document.querySelector(`[data-row="${CSS.escape(back.current)}"]`)?.scrollIntoView({ block: "center" });
        back.current = null;
      }
    });
  }, [editing]);
  if (!insp) return <Empty title="No inspection yet">It shows here once the expert submits it.</Empty>;
  const ctxFor = (part: Part) => ({
    booking: booking.answers,
    // the check-in's late question shows to Ops as it did to the expert (beta #13)
    timing: { late_minutes: insp.checkin_late_minutes ?? null },
    settings: insp.settings ?? {},
    ...Object.fromEntries(PART_ORDER.filter((p) => p !== part).map((p) => [p, vals[p]])),
  });
  const parts = PART_ORDER.filter((p) => trees[p]).map((p) => ({ part: p, tree: trees[p]! }));
  const rows = parts.flatMap(({ part, tree }) =>
    readableFields(part, tree, vals[part], ctxFor(part)).map((r) => ({ ...r, part, v: vals[part][r.f.key] })),
  );
  const answered = rows.filter((r) => !isEmpty(r.v)).length;
  const defects = rows.map((r) => defectOf(r.f, r.v)).filter(Boolean) as string[];
  const editedCount = rows.filter((r) => edited[r.part].has(r.f.key)).length;
  const missing = parts.reduce((n, { part, tree }) => n + missingFields(part, tree, vals[part], ctxFor(part)).length, 0);
  const mineKeys = PART_ORDER.flatMap((p) => Object.keys(dirty[p]));
  const change = (part: Part) => (k: string, v: unknown) => {
    setVals({ ...vals, [part]: { ...vals[part], [k]: v } });
    setDirty({ ...dirty, [part]: { ...dirty[part], [k]: v } });
    setErrors({ ...errors, [k]: "" });
    setRefused(null);
  };
  const dropStaged = (keep: (s: StagedFile) => boolean = () => false) => {
    staged
      .filter((s) => !keep(s))
      .forEach((s) => {
        URL.revokeObjectURL(s.preview);
        void discardFile(s.id); // uploaded but never put in: taken back
      });
    setStaged(staged.filter(keep));
  };
  const close = () => {
    if (editing) back.current = editing.focus ? `${editing.part}.${editing.focus}` : null;
    setRefused(null);
    setEditing(null);
  };
  const cancel = () => {
    dropStaged();
    setDirty(NO_ANSWERS);
    setErrors({});
    setVals(fromServer(insp, NO_ANSWERS));
    close();
  };
  cancelRef.current = cancel;
  const tryCancel = () => (unsaved ? setAsking({ then: cancel }) : cancel());
  tryCancelRef.current = tryCancel;
  const open = (next: Editing) => {
    const go = () => {
      cancel();
      back.current = null;
      setEditing(next);
    };
    if (unsaved) setAsking({ then: go });
    else go();
  };
  const showFirstProblem = () => {
    const el = document.querySelector(".sheet-edit .field:has(.error)");
    el?.scrollIntoView({ block: "center" });
    el?.querySelector<HTMLElement>("button, input, textarea, select")?.focus({ preventScroll: true });
  };
  async function save(rowVersion = insp!.row_version) {
    setSaving(true);
    try {
      // the answers first: putting a file in changes the row version the answers are checked against
      if (mineKeys.length) {
        const r = await saveDirty(
          (v, ch) => api(`inspections/${insp!.id}`, { method: "PATCH", body: { row_version: v, answers: ch } }),
          rowVersion,
          dirty,
        );
        if (!r.ok) return setStale(r.stale);
        setDirty(NO_ANSWERS);
      }
      for (const s of staged) {
        await api(`media/${s.id}/attach`, { body: s.replaces ? { replaces: s.replaces } : {} });
        URL.revokeObjectURL(s.preview);
        setStaged((all) => all.filter((x) => x.id !== s.id)); // put in: a retry skips it
      }
      setStale(null);
      close();
      say("Saved. Ratings and Key Checks were recalculated.");
      onSaved();
    } catch (e) {
      const errs = answerErrors(e);
      if (errs && editing) {
        // owner, 2026-12-09: a refused save was silent, the reason far down a long section
        const r = explainRefusal(trees[editing.part]!, editing.part, vals[editing.part], errs);
        setErrors(r.errors);
        setRefused(r.text);
        requestAnimationFrame(showFirstProblem);
      } else if (errs) setErrors(errs);
      else if (e instanceof ApiError && e.code === "FIELD_ACCESS") {
        setErrors(Object.fromEntries(((e.body.keys as string[]) ?? []).map((k) => [k, "You cannot change this now."])));
        setRefused("Not saved: some answers can't be changed now.");
      } else fail(e);
    } finally {
      setSaving(false);
    }
  }
  // a half-done one only once Ops took it over: the expert may still be working on it (beta #19)
  const halfDone = insp.status === "draft";
  const canEdit = can("submissions.edit") && (!halfDone || !!insp.taken_over_at);
  const pageCounts = parts
    .flatMap(({ part, tree }) =>
      tree.pages.map((p) => {
        const mine = rows.filter((r) => r.part === part && r.page.id === p.id);
        return {
          id: `${part}-p${p.id}`,
          title: p.title,
          n: mine.length,
          done: mine.filter((r) => !isEmpty(r.v)).length,
          defects: mine.filter((r) => defectOf(r.f, r.v)).length,
        };
      }),
    )
    .filter((p) => p.n > 0);
  const major = defects.filter((d) => d === "Major").length;
  const keyChecks = trees.inspection?.key_checks ?? [];
  const checkValue = (k: string) => insp.scores?.key_checks?.[k]?.value || "";
  const filledChecks = keyChecks.filter((k) => checkValue(k.key));
  const whose = expertName ? `${expertName}'s` : "the expert's";
  const takeOver = async () => {
    try {
      await api(`bookings/${booking.id}/take-over`, { method: "POST" });
      say("Taken over. You can fill the gaps and complete it.");
      onSaved();
    } catch (e) {
      fail(e);
    } finally {
      setTaking(false);
    }
  };
  const giveBack = async () => {
    try {
      await api(`bookings/${booking.id}/give-back`, { method: "POST" });
      say("Given back. The expert's phone can send it again.");
      onSaved();
    } catch (e) {
      fail(e);
    } finally {
      setGiving(false);
    }
  };
  const complete = async () => {
    try {
      await api(`bookings/${booking.id}/complete`, { method: "POST" });
      setCompleting(false);
      say("Completed.");
      onSaved();
    } catch (e) {
      setCompleting(false);
      if (answerErrors(e)) setErrors(answerErrors(e)!);
      fail(e);
    }
  };
  return (
    <>
      {halfDone && booking.stage === "in_progress" && (
        <section className="card progress-copy" aria-label="Progress copy">
          <div className="grow">
            <h3>{insp.taken_over_at ? "Taken over from the expert" : `Progress copy from ${whose} phone`}</h3>
            <p className="muted small">
              {insp.taken_over_at
                ? `Taken over ${fmtStamp(insp.taken_over_at)}. ${expertName ?? "The expert"}'s phone can no longer send it. Fill the gaps, then complete it.`
                : `${insp.progress_at ? `Sent ${fmtStamp(insp.progress_at)}` : "Nothing sent yet"}. Read-only: the expert may still be working. Take it over to change or complete it.`}
            </p>
          </div>
          {can("submissions.edit") && (
            <div className="progress-acts">
              {insp.taken_over_at && <button onClick={() => setGiving(true)}>Give back</button>}
              <button className="primary" onClick={() => (insp.taken_over_at ? setCompleting(true) : setTaking(true))}>
                {insp.taken_over_at ? "Complete inspection" : "Take over"}
              </button>
            </div>
          )}
        </section>
      )}
      {taking && (
        <Confirm
          title={`Take over from ${expertName ?? "the expert"}?`}
          confirmLabel="Take over"
          danger
          onConfirm={takeOver}
          onCancel={() => setTaking(false)}
        >
          <p>
            Call {expertName ?? "the expert"} first. After this, their phone can't send this inspection; whatever it has not sent yet stays
            on the phone.
          </p>
        </Confirm>
      )}
      {giving && (
        <Confirm
          title={`Give back to ${expertName ?? "the expert"}?`}
          confirmLabel="Give back"
          onConfirm={giveBack}
          onCancel={() => setGiving(false)}
        >
          <p>
            Their phone can send it again. When it does, it replaces what you changed here. To make them start again instead, use Force
            release.
          </p>
        </Confirm>
      )}
      {completing && (
        <Confirm
          title="Complete this inspection?"
          confirmLabel="Complete"
          busy={missing > 0 || mineKeys.length > 0}
          onConfirm={complete}
          onCancel={() => setCompleting(false)}
        >
          <p>You finish it for {expertName ?? "the expert"}. Their phone shows it Completed by Ops.</p>
          {missing > 0 && (
            <p className="warn-text">
              {missing} required answer{missing === 1 ? " is" : "s are"} missing. Fill {missing === 1 ? "it" : "them"} below first.
            </p>
          )}
          {missing === 0 && mineKeys.length > 0 && <p className="warn-text">Save your changes first.</p>}
        </Confirm>
      )}
      <section className="card summary-strip" aria-label="Inspection summary">
        <div>
          <div className="muted small">Answered</div>
          <div className="big">
            {answered} <span className="muted small">of {rows.length}</span>
          </div>
          <div className="progress thin">
            <div style={{ width: `${rows.length ? (answered / rows.length) * 100 : 0}%` }} />
          </div>
        </div>
        <div>
          <div className="muted small">Defects</div>
          <div className={`big${defects.length ? " bad-text" : ""}`}>{defects.length}</div>
          <div className="muted small">
            {major} major · {defects.length - major} other
          </div>
        </div>
        {keyChecks.length > 0 && (
          <div>
            <div className="muted small">Key Checks</div>
            <div className="big">
              {filledChecks.length} <span className="muted small">of {keyChecks.length} filled</span>
            </div>
            <button className="link small" onClick={() => setShowChecks(true)}>
              See all {keyChecks.length}
            </button>
          </div>
        )}
        <div>
          <div className="muted small">Required, not answered</div>
          <div className={`big${missing ? " warn-text" : ""}`}>{missing}</div>
        </div>
      </section>
      {showChecks && (
        <Modal title="Key Checks" onClose={() => setShowChecks(false)}>
          <p className="muted small">
            {filledChecks.length} of {keyChecks.length} filled. Change them on the Review tab.
          </p>
          {(
            [
              ["Filled", filledChecks],
              ["Not filled", keyChecks.filter((k) => !checkValue(k.key))],
            ] as const
          ).map(
            ([title, list]) =>
              list.length > 0 && (
                <section key={title} aria-label={title}>
                  <h3 className="muted small">{title}</h3>
                  <dl className="kc-list">
                    {list.map((k) => (
                      <div key={k.key}>
                        <dt>{k.label}</dt>
                        <dd className={checkValue(k.key) ? "" : "muted"}>{checkValue(k.key) || "—"}</dd>
                      </div>
                    ))}
                  </dl>
                </section>
              ),
          )}
        </Modal>
      )}
      <div className="bar sheet-filters">
        <div className="seg" role="group" aria-label="Show">
          {(
            [
              ["all", `All ${rows.length}`],
              ["defects", `Defects ${defects.length}`],
              ["edited", `Edited by Ops ${editedCount}`],
              ["empty", `Not answered ${rows.length - answered}`],
            ] as const
          ).map(([k, l]) => (
            <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
              {l}
            </button>
          ))}
        </div>
        <span className="grow" />
        {insp.last_edited_by && (
          <span className="muted small">
            Last edited by {insp.last_edited_by}, {fmtStamp(insp.last_edited_at)}
          </span>
        )}
      </div>
      <div className="review">
        <nav className="card review-index" aria-label="Inspection pages">
          {pageCounts.map((p) => (
            <a
              key={p.id}
              href={`#${p.id}`}
              onClick={(e) => {
                e.preventDefault();
                document.getElementById(p.id)?.scrollIntoView({ behavior: "smooth", block: "start" });
              }}
            >
              <span className="grow ellipsis">{p.title}</span>
              {p.defects > 0 && (
                <span className="pill bad" title="Defects">
                  {p.defects}
                </span>
              )}
              <span className={`small ${p.done === p.n ? "ok" : "muted"}`} title="Answered">
                {p.done === p.n ? "✓" : `${p.done}/${p.n}`}
              </span>
            </a>
          ))}
        </nav>
        <div className="review-main">
          {parts.map(({ part, tree }) => (
            <AnswerSheet
              key={part}
              part={{ kind: part, tree, values: vals[part], ctx: ctxFor(part) }}
              filter={filter}
              edited={edited[part]}
              anchor={(p) => `${part}-p${p.id}`}
              action={(f) =>
                f.type === "calc" && f.config.overwrite === true && insp?.status === "submitted" && can("ratings.override") ? (
                  <CalcOverwrite
                    f={f}
                    overwritten={
                      (insp.overrides?.calc as Record<string, Record<string, number>> | undefined)?.[part]?.[f.key] !== undefined
                    }
                    send={(value) =>
                      api(`inspections/${insp.id}/overrides`, {
                        method: "PATCH",
                        body: { calc: { [part]: { [f.key]: value } }, row_version: insp.row_version },
                      })
                    }
                    onSaved={onSaved}
                  />
                ) : null
              }
              onEdit={canEdit ? (page, section, focus) => open({ part, page, section, focus }) : undefined}
              editing={
                editing?.part === part
                  ? {
                      sectionId: editing.section.id,
                      node: (
                        <SectionEditor
                          title={editing.section.title || editing.page.title}
                          changes={unsaved}
                          saving={saving}
                          refused={refused}
                          onShow={showFirstProblem}
                          onSave={() => save()}
                          onCancel={tryCancel}
                        >
                          <FormRenderer
                            kind={part}
                            tree={tree}
                            pages={onlySection(editing.page, editing.section)}
                            values={vals[part]}
                            ctx={ctxFor(part)}
                            sources={sourcesOf({ inspection: trees.inspection, start: trees.start, end: trees.end })}
                            errors={errors}
                            bookingId={booking.id}
                            onChange={change(part)}
                            mediaEditor={(f, ids) => (
                              <OpsMediaEditor
                                booking={booking}
                                insp={insp}
                                f={toMediaField(f, part, "")}
                                ids={ids}
                                staged={staged.filter((s) => s.part === part && s.fieldKey === f.key)}
                                onStage={(s) => setStaged((all) => [...all, s])}
                                onUndo={(id) => dropStaged((s) => s.id !== id)}
                              />
                            )}
                          />
                        </SectionEditor>
                      ),
                    }
                  : null
              }
            />
          ))}
          {filter !== "all" &&
            rows.filter((r) =>
              filter === "defects" ? defectOf(r.f, r.v) : filter === "edited" ? edited[r.part].has(r.f.key) : isEmpty(r.v),
            ).length === 0 && <Empty>Nothing to show with this filter.</Empty>}
        </div>
      </div>
      {asking && (
        <Confirm
          title={`Discard ${unsaved} change${unsaved === 1 ? "" : "s"}${editing ? ` in ${editing.section.title || editing.page.title}` : ""}?`}
          confirmLabel="Discard"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            const then = asking.then;
            setAsking(null);
            then();
          }}
          onCancel={() => setAsking(null)}
        >
          {null}
        </Confirm>
      )}
      {stale && (
        <StaleDialog
          info={stale}
          mine={mineKeys}
          onRetry={() => save(stale.rowVersion)}
          onReload={() => {
            setDirty(NO_ANSWERS);
            setStale(null);
            close();
            onSaved();
          }}
        />
      )}
    </>
  );
}
