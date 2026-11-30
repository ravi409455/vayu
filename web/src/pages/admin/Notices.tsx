import { Plus } from "lucide-react";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import { keys } from "../../api/keys";
import type { User } from "../../api/types";
import { useListItems, useLabels } from "../../api/labels";
import { Confirm, Empty, Field, LoadError, Modal, PageHeader, Pill, useToast } from "../../ui/kit";
import { MultiPick } from "../../ui/MultiPick";
import { NoticeCard, type NoticeLevel } from "../../ui/Notices";

type Audience = "all" | "expert" | "ops";
type Row = {
  id: number;
  level: NoticeLevel;
  title: string;
  body: string;
  audience: Audience;
  cities: string[];
  starts_at: string;
  ends_at: string;
  push: boolean;
  status: "scheduled" | "live" | "ended";
  people: number;
  seen: number;
  done: number;
  created_by: string | null;
  pushed_at?: string | null;
  withdrawn_at?: string | null;
  excluded: number[];
};
type Draft = {
  level: NoticeLevel;
  title: string;
  body: string;
  audience: Audience;
  cities: string[];
  excluded: number[];
  from: string;
  until: string;
  len: number; // 1 / 3 / 7 days, 0 = custom
  push: boolean;
};

const LEVELS: { key: NoticeLevel; label: string; help: string }[] = [
  { key: "info", label: "Info", help: "Can be closed with ×" },
  { key: "important", label: "Important", help: "Stays until Got it · read count" },
  { key: "urgent", label: "Urgent", help: "Important + a push now" },
];
const WHO: Record<Audience, string> = { all: "Everyone", expert: "Experts", ops: "Ops" };
const LENGTHS = [
  { days: 1, label: "Today" },
  { days: 3, label: "3 days" },
  { days: 7, label: "1 week" },
  { days: 0, label: "Custom" },
];
const LONG = 240;

/** A local date-time-input value ("2026-12-01T08:00"). */
const local = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
/** The end of a 1 / 3 / 7-day notice: 9 pm on its last day (a day later when that is under 3 hours away). */
export function untilFor(from: string, days: number): string {
  const u = new Date(from);
  u.setDate(u.getDate() + days - 1);
  u.setHours(21, 0, 0, 0);
  // written late in the evening: "Today" would be over in minutes, so it runs to 9 pm the next day
  if (u.getTime() - new Date(from).getTime() < 3 * 36e5) u.setDate(u.getDate() + 1);
  return local(u);
}
const stamp = (v: string) => new Date(v).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
/** "Shows 1 Dec, 8:00 am to 7 Dec, 9:00 pm (7 days), …": days counted as calendar days, as people say them. */
export function spanText(from: string, until: string): string | null {
  const a = new Date(from),
    b = new Date(until);
  const h = (b.getTime() - a.getTime()) / 36e5;
  if (!(h > 0)) return null;
  const day = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 864e5;
  const days = day(b) - day(a) + 1;
  const n = (k: number, word: string) => `${k} ${word}${k === 1 ? "" : "s"}`;
  const length = days > 1 ? n(days, "day") : h >= 1 ? n(Math.round(h), "hour") : n(Math.round(h * 60), "minute");
  return `Shows ${stamp(from)} to ${stamp(until)} (${length}), then goes away by itself.`;
}

function fresh(): Draft {
  const from = local(new Date());
  return {
    level: "important",
    title: "",
    body: "",
    audience: "expert",
    cities: [],
    excluded: [],
    from,
    until: untilFor(from, 7),
    len: 7,
    push: false,
  };
}

/** Admin: notices that show at the top of everyone's app (and Ops' Today page), with read counts. */
export function Notices() {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const city = useLabels("city");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [names, setNames] = useState<Record<number, string[]>>({});
  const [viewing, setViewing] = useState<number | null>(null);
  const [ending, setEnding] = useState<Row | null>(null);
  const q = useQuery({ queryKey: ["admin-notices"], queryFn: ({ signal }) => api<{ results: Row[] }>("admin/notices", { signal }) });
  const end = useMutation({
    mutationFn: (id: number) => api(`admin/notices/${id}/end`, { method: "POST" }),
    onSuccess: () => {
      setEnding(null);
      say("Ended. It has gone from everyone's app.");
      void refresh(["admin-notices"]);
    },
    onError: fail,
  });
  const who = (r: Pick<Row, "audience" | "cities">) => WHO[r.audience] + (r.cities.length ? ` · ${r.cities.map(city).join(", ")}` : "");
  const showNames = (id: number) =>
    void api<{ waiting: string[] }>(`admin/notices/${id}`).then((r) => setNames((n) => ({ ...n, [id]: r.waiting })), fail);
  const rows = q.data?.results ?? [];
  return (
    <>
      <PageHeader title="Notices" subtitle="Advice and important news at the top of everyone's app, for as long as you choose.">
        <button className="primary" onClick={() => setDraft(fresh())}>
          <Plus size={15} aria-hidden /> New notice
        </button>
      </PageHeader>
      {q.isError ? (
        <LoadError error={q.error} what="the notices" onRetry={() => q.refetch()} />
      ) : !q.isLoading && rows.length === 0 ? (
        <Empty title="No notices yet">A notice shows at the top of the app home for the people you choose, until its end time.</Empty>
      ) : (
        <div className="scroll-x">
          <table>
            <thead>
              <tr>
                <th>Notice</th>
                <th>Who</th>
                <th>When</th>
                <th>Status</th>
                <th>Read</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    <div className="notice-row-title">
                      <i className={`dot ${r.level}`} aria-hidden />
                      <button className="link" onClick={() => setViewing(r.id)} aria-label={`View notice ${r.title}`}>
                        <strong>{r.title}</strong>
                      </button>
                    </div>
                    <div className="muted small">
                      {LEVELS.find((l) => l.key === r.level)?.label}
                      {r.push ? " · push sent" : ""}
                      {r.created_by ? ` · by ${r.created_by}` : ""}
                    </div>
                  </td>
                  <td>{who(r)}</td>
                  <td className="nowrap">
                    {stamp(r.starts_at)} – {stamp(r.ends_at)}
                  </td>
                  <td>
                    <Pill tone={r.status === "live" ? "ok" : r.status === "scheduled" ? "info" : undefined}>
                      {r.status === "live" ? "Live" : r.status === "scheduled" ? "Starts later" : r.withdrawn_at ? "Ended early" : "Ended"}
                    </Pill>
                  </td>
                  <td>
                    {r.level === "info" ? (
                      <div>
                        {r.seen} of {r.people} saw it
                      </div>
                    ) : (
                      <>
                        <div>
                          <strong>
                            {r.done} of {r.people}
                          </strong>{" "}
                          read
                        </div>
                        <div className="read-bar" aria-hidden>
                          <i style={{ width: `${r.people ? Math.round((100 * r.done) / r.people) : 0}%` }} />
                        </div>
                        {r.done < r.people &&
                          (names[r.id] ? (
                            <div className="muted small">Not yet: {names[r.id]!.join(", ") || "nobody"}</div>
                          ) : (
                            <button className="link small" onClick={() => showNames(r.id)}>
                              Who hasn't read it
                            </button>
                          ))}
                      </>
                    )}
                  </td>
                  <td>
                    {r.status !== "ended" && (
                      <button onClick={() => setEnding(r)} disabled={end.isPending}>
                        End now
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {ending && (
        <Confirm
          title="End this notice?"
          confirmLabel="End notice"
          danger
          busy={end.isPending}
          onConfirm={() => end.mutate(ending.id)}
          onCancel={() => setEnding(null)}
        >
          “{ending.title}” disappears from everyone's app now, also from their list of notices. This can't be undone.
        </Confirm>
      )}
      {viewing !== null && <NoticeView id={viewing} who={who} onClose={() => setViewing(null)} />}
      {draft && (
        <NoticeForm
          draft={draft}
          setDraft={setDraft}
          onSaved={() => {
            setDraft(null);
            void refresh(["admin-notices"]);
          }}
        />
      )}
    </>
  );
}

function NoticeForm({ draft: d, setDraft, onSaved }: { draft: Draft; setDraft: (d: Draft | null) => void; onSaved: () => void }) {
  const { say, fail } = useToast();
  const cities = (useListItems("city").data ?? []).filter((c) => !c.archived);
  const set = (p: Partial<Draft>) => setDraft({ ...d, ...p });
  const roles = d.audience === "all" ? ["expert", "ops"] : [d.audience];
  const usersQ = useList<User>(keys.users(), "users");
  const users = (usersQ.data ?? []).filter(
    (u) => u.is_active && roles.includes(u.role) && (!d.cities.length || (u.cities ?? []).some((c) => d.cities.includes(c))),
  );
  // a left-out person who no longer matches is simply not counted (they wouldn't get it anyway)
  const left = d.excluded.filter((id) => users.some((u) => u.id === id));
  const loaded = usersQ.isSuccess;
  // the same rule as the server (notices.people): active, in the roles, sharing a city, not left out
  const people = users.length - left.length;
  const span = spanText(d.from, d.until);
  const push = d.level === "urgent" ? true : d.level === "info" ? false : d.push;
  const save = useMutation({
    mutationFn: () =>
      api("admin/notices", {
        body: {
          level: d.level,
          title: d.title.trim(),
          body: d.body.trim(),
          audience: d.audience,
          cities: d.cities,
          excluded: left,
          starts_at: new Date(d.from).toISOString(),
          ends_at: new Date(d.until).toISOString(),
          push,
        },
      }),
    onSuccess: () => {
      say(`Published. ${people} people see it from ${stamp(d.from)}.` + (push ? " Push sent when it starts." : ""));
      onSaved();
    },
    onError: fail,
  });
  const n = loaded ? people : undefined;
  return (
    <Modal
      title="New notice"
      wide
      onClose={() => setDraft(null)}
      actions={
        <>
          <button onClick={() => setDraft(null)}>Cancel</button>
          <button className="primary" disabled={!d.title.trim() || !d.body.trim() || !span || save.isPending} onClick={() => save.mutate()}>
            Publish notice
          </button>
        </>
      }
    >
      <div className="notice-form">
        <div className="notice-fields">
          <div role="group" aria-label="How important" className="levels">
            {LEVELS.map((l) => (
              <button key={l.key} type="button" className="level" aria-pressed={d.level === l.key} onClick={() => set({ level: l.key })}>
                <b>
                  <i className={`dot ${l.key}`} aria-hidden />
                  {l.label}
                </b>
                <span>{l.help}</span>
              </button>
            ))}
          </div>
          <Field label="Title" help={`${d.title.length} / 60`}>
            <input maxLength={60} value={d.title} onChange={(e) => set({ title: e.target.value })} />
          </Field>
          <Field
            label="Message"
            help={`${d.body.length} / 400` + (d.body.length > LONG ? " · long for a phone: say it in fewer words" : "")}
          >
            <textarea maxLength={400} rows={3} value={d.body} onChange={(e) => set({ body: e.target.value })} />
          </Field>
          <fieldset className="box">
            <legend>Who sees it</legend>
            <div className="kv">
              <span className="k">People</span>
              <div className="seg" role="group" aria-label="People">
                {(Object.keys(WHO) as Audience[]).map((a) => (
                  <button key={a} type="button" aria-pressed={d.audience === a} onClick={() => set({ audience: a })}>
                    {WHO[a]}
                  </button>
                ))}
              </div>
            </div>
            <div className="kv">
              <span className="k">Cities</span>
              <div className="chips" role="group" aria-label="Cities">
                <button type="button" className="chip" aria-pressed={!d.cities.length} onClick={() => set({ cities: [] })}>
                  All cities
                </button>
                {cities.map((c) => (
                  <button
                    key={c.key}
                    type="button"
                    className="chip"
                    aria-pressed={d.cities.includes(c.key)}
                    onClick={() => set({ cities: d.cities.includes(c.key) ? d.cities.filter((x) => x !== c.key) : [...d.cities, c.key] })}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="kv">
              <span className="k">Leave out</span>
              <MultiPick
                label="Leave out"
                all="Nobody"
                options={users.map((u) => ({ value: String(u.id), label: u.name || u.username }))}
                value={left.map(String)}
                onChange={(v) => set({ excluded: v.map(Number) })}
              />
            </div>
            <div className="sum" role="status">
              {n === undefined ? (
                "Counting…"
              ) : (
                <>
                  <b>{n}</b> {n === 1 ? "person" : "people"} will see it
                  {left.length ? `, ${left.length} left out` : ""}
                  {n === 0 && d.cities.length ? ". Nobody has these cities: set cities on the Users page." : "."}
                </>
              )}
            </div>
          </fieldset>
          <fieldset className="box">
            <legend>When it shows</legend>
            <div className="kv">
              <span className="k">Length</span>
              <div className="seg" role="group" aria-label="Length">
                {LENGTHS.map((l) => (
                  <button
                    key={l.days}
                    type="button"
                    aria-pressed={d.len === l.days}
                    onClick={() => set({ len: l.days, ...(l.days ? { until: untilFor(d.from, l.days) } : {}) })}
                  >
                    {l.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="kv">
              <label className="k" htmlFor="notice-from">
                From
              </label>
              <input
                id="notice-from"
                type="datetime-local"
                value={d.from}
                onChange={(e) => set({ from: e.target.value, ...(d.len ? { until: untilFor(e.target.value, d.len) } : {}) })}
              />
            </div>
            <div className="kv">
              <label className="k" htmlFor="notice-until">
                Until
              </label>
              <input id="notice-until" type="datetime-local" value={d.until} onChange={(e) => set({ until: e.target.value, len: 0 })} />
            </div>
            <div className={`sum${span ? "" : " bad"}`}>{span ?? "Until must be after From."}</div>
          </fieldset>
          <label className="switch-row">
            <span>
              <b>Also send a push</b>
              <span className="muted small">
                {d.level === "urgent"
                  ? "Always on for urgent notices."
                  : d.level === "info"
                    ? "Info notices never send a push."
                    : "Use it rarely, or people stop opening pushes."}
              </span>
            </span>
            <input
              type="checkbox"
              role="switch"
              aria-label="Also send a push"
              checked={push}
              disabled={d.level !== "important"}
              onChange={(e) => set({ push: e.target.checked })}
            />
          </label>
        </div>
        <div className="notice-preview" aria-label="How it looks">
          <div className="eyebrow">How it looks in the app</div>
          <NoticeCard
            n={{
              level: d.level,
              title: d.title || "Title",
              body: d.body || "Your message",
              ends_at: new Date(d.until || d.from).toISOString(),
            }}
            onDone={() => undefined}
          />
        </div>
      </div>
    </Modal>
  );
}

/** One notice as it was sent, read only: the words, who it was for and who was left out, when, and who has read it. */
function NoticeView({ id, who, onClose }: { id: number; who: (r: Pick<Row, "audience" | "cities">) => string; onClose: () => void }) {
  const q = useQuery({
    queryKey: ["admin-notices", id],
    queryFn: ({ signal }) => api<Row & { waiting: string[]; left_out: string[] }>(`admin/notices/${id}`, { signal }),
  });
  const n = q.data;
  return (
    <Modal title="Notice" wide onClose={onClose} actions={<button onClick={onClose}>Close</button>}>
      {q.isError ? (
        <LoadError error={q.error} what="the notice" onRetry={() => q.refetch()} />
      ) : !n ? (
        <p className="muted">Loading…</p>
      ) : (
        <div className="notice-form">
          <dl className="facts">
            <dt>How important</dt>
            <dd>{LEVELS.find((l) => l.key === n.level)?.label}</dd>
            <dt>Who</dt>
            <dd>{who(n) + (n.cities.length ? "" : " · all cities")}</dd>
            <dt>Left out</dt>
            <dd>{n.left_out.length ? n.left_out.join(", ") : "Nobody"}</dd>
            <dt>When</dt>
            <dd>
              {stamp(n.starts_at)} – {stamp(n.ends_at)}
              {n.status === "ended"
                ? n.withdrawn_at
                  ? " · ended early"
                  : " · ended"
                : n.status === "scheduled"
                  ? " · starts later"
                  : " · live"}
            </dd>
            <dt>Push</dt>
            <dd>{n.push ? (n.pushed_at ? `Sent ${stamp(n.pushed_at)}` : "Sent when it starts") : "No push"}</dd>
            <dt>Written by</dt>
            <dd>{n.created_by ?? "—"}</dd>
            <dt>{n.level === "info" ? "Saw it" : "Read"}</dt>
            <dd>
              {n.level === "info" ? n.seen : n.done} of {n.people}
              {n.level !== "info" && n.waiting.length > 0 && <div className="muted small">Not yet: {n.waiting.join(", ")}</div>}
            </dd>
          </dl>
          <div className="notice-preview" aria-label="The notice">
            <div className="eyebrow">As people see it</div>
            <NoticeCard n={n} />
          </div>
        </div>
      )}
    </Modal>
  );
}
