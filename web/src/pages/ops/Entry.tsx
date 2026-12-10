import { useEffect, useMemo, useState } from "react";
import { Download } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { answerErrors, api } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import { keys } from "../../api/keys";
import type { Entry, EntryForm, EntryLogRow, FormField, FormVersion } from "../../api/types";
import { fmtStamp } from "../../lib/format";
import { cloneAnswers, type Answers } from "../../lib/formSpec";
import { isEmpty } from "../../rules/rules";
import { entryOwner } from "../../lib/uploader";
import { AnswerSheet, readableFields, type SheetFilter } from "../../ui/AnswerSheet";
import { FormRenderer } from "../../ui/FormRenderer";
import { Confirm, Empty, LoadError, PageHeader, Pill, Tabs, usePageTitle, useToast } from "../../ui/kit";
import { MoreMenu } from "../../ui/Menu";
import { Thumb } from "../../ui/MediaThumb";
import { MediaViewer, PreviewMedia } from "../../ui/PreviewMedia";

const FILES = ["photo", "video", "file", "signature"];
const TYPE_GROUPS = [
  ["photo", "Photos"],
  ["video", "Videos"],
  ["file", "Documents"],
  ["signature", "Signatures"],
] as const;
const ids = (v: unknown) => (Array.isArray(v) ? (v as string[]) : v ? [String(v)] : []);

function useForm(formId?: number | string) {
  const forms = useList<EntryForm>(keys.entries("forms"), "entry-forms");
  const form = forms.data?.find((f) => String(f.id) === String(formId));
  const tree = useQuery({
    queryKey: keys.formVersion(form?.version),
    enabled: !!form?.version,
    queryFn: ({ signal }) => api<FormVersion>(`form-versions/${form!.version}`, { signal }),
  });
  return { form, tree: tree.data, error: forms.error ?? tree.error };
}

function useEntry(id?: string) {
  return useQuery({ queryKey: keys.entries("one", id), queryFn: ({ signal }) => api<Entry>(`entries/${id}`, { signal }) });
}

/** Filling: a new entry (nothing exists until Save draft or Submit) or a draft / submitted one
 *  being changed. Changes always go onto the form's newest version. */
export function EntryFill() {
  const { formId, id } = useParams();
  const entry = useEntry(id);
  const { form, tree, error } = useForm(formId ?? entry.data?.form);
  const nav = useNavigate();
  const refresh = useRefresh();
  const { say, fail } = useToast();
  // Clone: the entry it was opened from sends its answers along
  const cloned = (useLocation().state as { answers?: Answers } | null)?.answers;
  const [values, setValues] = useState<Record<string, unknown>>(id ? {} : (cloned ?? {}));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const e = id ? entry.data : undefined;
  useEffect(() => {
    if (e) setValues(e.answers);
  }, [e?.id, e?.row_version]); // eslint-disable-line react-hooks/exhaustive-deps -- only the server's newer copy replaces what is typed
  if (error) return <LoadError error={error} what="the form" />;
  if (!form || !tree || (id && !e)) return <p className="muted pad">Loading…</p>;
  const draft = !e || e.status === "draft";
  const fileKeys = tree.pages
    .flatMap((p) => p.sections.flatMap((s) => s.fields))
    .filter((f) => FILES.includes(f.type))
    .map((f) => f.key);
  const missing = draft
    ? readableFields("entry", tree, values)
        .filter(({ f }) => f.required && isEmpty(values[f.key]))
        .map(({ f }) => f.label)
    : [];
  const save = async (submit: boolean) => {
    setBusy(true);
    try {
      const body = { answers: values, submit, ...(e ? { row_version: e.row_version } : {}) };
      const r = e
        ? await api<Entry>(`entries/${e.id}`, { method: "PATCH", body })
        : await api<Entry>(`entry-forms/${form.id}/entries`, { body });
      void refresh(keys.entries());
      say(submit ? `Submitted as ${r.entry_id}.` : draft ? "Draft saved. Only you can see it." : "Saved.");
      nav(submit || !draft ? `/entries/${r.id}` : `/entries/${r.id}/edit`, { replace: true });
    } catch (err) {
      const found = answerErrors(err);
      if (found) setErrors(found);
      fail(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader title={e?.entry_id || "New entry"} subtitle={`${form.name} · ${e ? (draft ? "draft" : "editing") : "not saved yet"}`} />
      <div className="card">
        <FormRenderer
          kind="entry"
          tree={tree}
          values={values}
          errors={errors}
          bookingId={e ? entryOwner(e.id) : undefined}
          readOnlyKeys={e ? [] : fileKeys}
          notes={e ? undefined : Object.fromEntries(fileKeys.map((k) => [k, "Save the draft first to add files."]))}
          onChange={(k, v) => {
            setValues((x) => ({ ...x, [k]: v }));
            setErrors((x) => ({ ...x, [k]: "" }));
          }}
        />
        <div className="bar entry-actions">
          <span className="muted small grow">
            {missing.length > 0 && `${missing.length} required question${missing.length === 1 ? "" : "s"} left: ${missing.join(", ")}`}
          </span>
          <button onClick={() => nav(-1)}>Cancel</button>
          {draft && (
            <button disabled={busy} onClick={() => void save(false)}>
              Save draft
            </button>
          )}
          <button className="primary" disabled={busy} onClick={() => void save(draft)}>
            {draft ? "Submit" : "Save"}
          </button>
        </div>
      </div>
    </>
  );
}

/** One entry, read the way a booking's inspection data reads: answers by page, its files, its log. */
export function EntryView() {
  const { id } = useParams();
  const entry = useEntry(id);
  const e = entry.data;
  const version = useQuery({
    queryKey: keys.formVersion(e?.version),
    enabled: !!e,
    queryFn: ({ signal }) => api<FormVersion>(`form-versions/${e!.version}`, { signal }),
  });
  const log = useQuery({
    queryKey: keys.entries("log", id),
    queryFn: ({ signal }) => api<EntryLogRow[]>(`entries/${id}/activity`, { signal }),
  });
  const live = useForm(e?.form); // Clone fills the newest version, as a new entry does
  const nav = useNavigate();
  const refresh = useRefresh();
  const { say, fail } = useToast();
  const [tab, setTab] = useState<"answers" | "media" | "changes">("answers");
  const [filter, setFilter] = useState<SheetFilter>("all");
  const [deleting, setDeleting] = useState(false);
  usePageTitle(e ? e.entry_id || "Draft" : undefined);
  const edited = useMemo(
    () => new Set((log.data ?? []).filter((r) => r.kind === "edited").flatMap((r) => Object.keys(r.changes))),
    [log.data],
  );
  if (entry.isError) return <LoadError error={entry.error} what="this entry" onRetry={entry.refetch} />;
  const tree = version.data;
  if (!e || !tree) return <p className="muted pad">Loading…</p>;
  const form = live.form;
  const rows = readableFields("entry", tree, e.answers);
  const answered = rows.filter((r) => !isEmpty(e.answers[r.f.key])).length;
  const files = rows
    .filter((r) => FILES.includes(r.f.type))
    .flatMap((r) => ids(e.answers[r.f.key]).map((x) => ({ id: x, f: r.f, section: r.section.title })));
  const act = async (path: string, done: string) => {
    try {
      await api(`entries/${e.id}/${path}`, { body: { row_version: e.row_version } });
      say(done);
      void refresh(keys.entries());
    } catch (err) {
      fail(err);
    }
  };
  return (
    <>
      <PageHeader
        title={
          <>
            <span className="mono">{e.entry_id || "Draft"}</span>{" "}
            {e.status !== "submitted" && <Pill>{e.status === "draft" ? "Draft" : "Archived"}</Pill>}
          </>
        }
        subtitle={`${form?.name ?? ""} · v${e.version_number} · ${e.submitted_at ? `submitted by ${e.created_by.name}, ${fmtStamp(e.submitted_at)}` : `started ${fmtStamp(e.created_at)}`}`}
      >
        {form?.has_pdf && e.status !== "draft" && (
          // made fresh on the server each time (nothing stored)
          <a className="btn" href={`/api/v1/entries/${e.id}/pdf`} download>
            <Download size={14} aria-hidden /> Download PDF
          </a>
        )}
        {form?.allow_clone && form.can.fill && e.status === "submitted" && live.tree && (
          <button onClick={() => nav(`/entry-forms/${e.form}/new`, { state: { answers: cloneAnswers(live.tree!, e.answers) } })}>
            Clone
          </button>
        )}
        {(e.status === "draft" ? e.can.fill : e.status === "submitted" && e.can.edit) && (
          <button className="primary" onClick={() => nav(`/entries/${e.id}/edit`)}>
            Edit
          </button>
        )}
        <MoreMenu
          label="More entry actions"
          items={[
            { label: "Archive", onClick: () => void act("archive", "Archived."), hidden: !(e.status === "submitted" && e.can.archive) },
            { label: "Restore", onClick: () => void act("restore", "Restored."), hidden: !(e.status === "archived" && e.can.archive) },
            { label: "Delete…", danger: true, onClick: () => setDeleting(true), hidden: !e.can.delete },
          ]}
        />
      </PageHeader>
      <Tabs
        tabs={[
          { id: "answers", label: "Answers" },
          { id: "media", label: `Media ${files.length}` },
          { id: "changes", label: `Changes ${log.data?.length ?? ""}` },
        ]}
        value={tab}
        onChange={setTab}
      />
      {tab === "answers" && (
        <>
          <section className="card summary-strip" aria-label="Entry summary">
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
              <div className="muted small">Photos, videos, files</div>
              <div className="big">{files.length}</div>
            </div>
            <div>
              <div className="muted small">Last changed</div>
              <div>{e.last_change.by ?? e.created_by.name}</div>
              <div className="muted small">{fmtStamp(e.last_change.at ?? e.created_at)}</div>
            </div>
          </section>
          <div className="bar">
            <div className="seg" role="group" aria-label="Show">
              {(
                [
                  ["all", `All ${rows.length}`],
                  ["edited", `Edited ${rows.filter((r) => edited.has(r.f.key)).length}`],
                  ["empty", `Not answered ${rows.length - answered}`],
                ] as const
              ).map(([k, l]) => (
                <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
                  {l}
                </button>
              ))}
            </div>
          </div>
          <div className="review">
            <nav className="card review-index" aria-label="Pages">
              {tree.pages.map((p) => {
                const mine = rows.filter((r) => r.page.id === p.id);
                const done = mine.filter((r) => !isEmpty(e.answers[r.f.key])).length;
                return mine.length === 0 ? null : (
                  <a
                    key={p.id}
                    href={`#entry-p${p.id}`}
                    onClick={(ev) => {
                      ev.preventDefault();
                      document.getElementById(`entry-p${p.id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
                    }}
                  >
                    <span className="grow ellipsis">{p.title}</span>
                    <span className={`small ${done === mine.length ? "ok" : "muted"}`}>
                      {done === mine.length ? "✓" : `${done}/${mine.length}`}
                    </span>
                  </a>
                );
              })}
            </nav>
            <div className="review-main">
              <AnswerSheet
                part={{ kind: "entry", tree, values: e.answers }}
                filter={filter}
                edited={edited}
                anchor={(p) => `entry-p${p.id}`}
                onEdit={e.status === "submitted" && e.can.edit ? () => nav(`/entries/${e.id}/edit`) : undefined}
              />
            </div>
          </div>
        </>
      )}
      {tab === "media" && <EntryMedia files={files} />}
      {tab === "changes" && <EntryLog rows={log.data ?? []} fields={rows.map((r) => r.f)} />}
      {deleting && (
        <Confirm
          title={`Delete ${e.entry_id || "this draft"}?`}
          confirmLabel="Delete for good"
          danger
          onCancel={() => setDeleting(false)}
          onConfirm={async () => {
            try {
              await api(`entries/${e.id}`, { method: "DELETE" });
              say("Deleted.");
              void refresh(keys.entries());
              nav(`/entry-forms/${e.form}`, { replace: true });
            } catch (err) {
              setDeleting(false);
              fail(err);
            }
          }}
        >
          <p>The entry, its files and its change log are deleted. This can't be undone.</p>
        </Confirm>
      )}
    </>
  );
}

/** Every file of the entry, by section or by type, with a large preview (like a booking's Media). */
function EntryMedia({ files }: { files: { id: string; f: FormField; section: string }[] }) {
  const [view, setView] = useState<"section" | "type">("section");
  const [sel, setSel] = useState<string | null>(null);
  const [large, setLarge] = useState(false);
  if (files.length === 0) return <Empty title="No photos or files">They show here once added.</Empty>;
  const groups = (
    view === "type"
      ? TYPE_GROUPS.map(([t, title]) => ({ title, items: files.filter((x) => x.f.type === t) }))
      : [...new Set(files.map((x) => x.section))].map((title) => ({ title, items: files.filter((x) => x.section === title) }))
  ).filter((g) => g.items.length > 0);
  const items = groups.flatMap((g) => g.items);
  const current = items.find((x) => x.id === sel) ?? items[0]!;
  const at = items.indexOf(current);
  return (
    <>
      <div className="bar">
        <div className="seg" role="group" aria-label="Group files">
          {(
            [
              ["section", "By section"],
              ["type", "By type"],
            ] as const
          ).map(([k, l]) => (
            <button key={k} aria-pressed={view === k} onClick={() => setView(k)}>
              {l}
            </button>
          ))}
        </div>
        <span className="muted small">{files.length} files</span>
      </div>
      <div className="gallery-wrap">
        <div className="gallery">
          {groups.map((g) => (
            <section key={g.title} aria-label={g.title}>
              <h3 className="gallery-h">
                {g.title} <span className="muted small">{g.items.length}</span>
              </h3>
              <div className="tile-grid">
                {g.items.map((x) => (
                  <button
                    key={x.id}
                    className={`tile-btn${current.id === x.id ? " on" : ""}`}
                    onClick={() => setSel(x.id)}
                    aria-label={x.f.label}
                  >
                    <Thumb id={x.id} video={x.f.type === "video"} />
                    <span className="tile-label ellipsis">{view === "type" ? `${x.section} › ${x.f.label}` : x.f.label}</span>
                  </button>
                ))}
              </div>
            </section>
          ))}
        </div>
        <aside className="card preview-pane" aria-label="Selected file">
          <PreviewMedia id={current.id} video={current.f.type === "video"} onOpen={() => setLarge(true)} />
          {large && (
            <MediaViewer id={current.id} video={current.f.type === "video"} title={current.f.label} onClose={() => setLarge(false)} />
          )}
          <div className="bar" style={{ margin: "8px 0" }}>
            <button className="sm" aria-label="Previous file" disabled={at <= 0} onClick={() => setSel(items[at - 1]!.id)}>
              ‹
            </button>
            <span className="muted small grow" style={{ textAlign: "center" }}>
              {at + 1} of {items.length}
            </span>
            <button className="sm" aria-label="Next file" disabled={at >= items.length - 1} onClick={() => setSel(items[at + 1]!.id)}>
              ›
            </button>
          </div>
          <div style={{ fontWeight: 600 }}>{current.f.label}</div>
          <div className="muted small">{current.section}</div>
        </aside>
      </div>
    </>
  );
}

const KIND_WORDS: Record<string, string> = {
  created: "started it",
  submitted: "submitted it",
  edited: "changed",
  archived: "archived it",
  restored: "restored it",
  answer_archived: "kept the answer of a removed question",
};

function EntryLog({ rows, fields }: { rows: EntryLogRow[]; fields: FormField[] }) {
  if (rows.length === 0) return <Empty title="No changes yet" />;
  const label = (k: string) => fields.find((f) => f.key === k)?.label ?? k;
  const shown = (v: unknown) =>
    v === null || v === undefined || v === "" ? "(empty)" : typeof v === "object" ? JSON.stringify(v) : String(v);
  return (
    <section className="card">
      <ol className="timeline" aria-label="Changes">
        {rows.map((r, i) => (
          <li key={i} className={r.kind === "edited" ? "edit" : ""}>
            <div>
              <strong>{r.by}</strong> {KIND_WORDS[r.kind] ?? r.kind}
              {(r.kind === "edited" || r.kind === "answer_archived") &&
                Object.entries(r.changes).map(([k, [a, b]]) => (
                  <div key={k} className="small">
                    {label(k)}: {shown(a)} {r.kind === "edited" && <>→ {shown(b)}</>}
                  </div>
                ))}
            </div>
            <div className="muted small">{fmtStamp(r.at)}</div>
          </li>
        ))}
      </ol>
    </section>
  );
}
