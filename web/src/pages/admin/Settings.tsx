import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useRefresh } from "../../api/hooks";
import { useInspectionTypes } from "../../api/labels";
import { useAuth } from "../../auth";
import { DEFAULT_TIMING, useTimingQuery, type TimingSettings } from "../../lib/timing";
import { Confirm, Field, LoadError, PageHeader, useToast } from "../../ui/kit";
import { keys } from "../../api/keys";

/** Settings Admin changes (Ops may look): today the time limits for late arrivals and too-quick jobs. */
export function Settings() {
  const { can } = useAuth();
  const edit = can("settings.edit");
  const timing = useTimingQuery();
  // a failed load never shows (and saves) the defaults as if they were the Admin's numbers
  const saved = timing.data ?? DEFAULT_TIMING;
  const types = useInspectionTypes();
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const [v, setV] = useState<TimingSettings>(saved);
  useEffect(() => setV(saved), [saved]);
  const save = useMutation({
    mutationFn: () => api("settings/timing", { method: "PUT", body: v }),
    onSuccess: () => {
      say("Saved. Flags use the new limits now.");
      void refresh(keys.settings());
      void refresh(keys.bookings());
    },
    onError: fail,
  });
  const num = (value: number, set: (n: number) => void, label: string) => (
    <input
      type="number"
      min={0}
      max={1440}
      step={1}
      aria-label={label}
      disabled={!edit}
      value={value}
      onChange={(e) => set(Math.max(0, Math.round(Number(e.target.value) || 0)))}
      style={{ width: 90 }}
    />
  );
  const byType = (key: string, n: number | undefined) => {
    const next = { ...v.min_minutes_by_type };
    if (n === undefined) delete next[key];
    else next[key] = n;
    setV({ ...v, min_minutes_by_type: next });
  };
  return (
    <>
      <PageHeader title="Settings" subtitle={edit ? undefined : "Only Admin can change these."}>
        {edit && (
          <button
            className="primary"
            disabled={!timing.data || save.isPending || JSON.stringify(v) === JSON.stringify(saved)}
            onClick={() => save.mutate()}
          >
            Save
          </button>
        )}
      </PageHeader>
      {timing.isError && <LoadError error={timing.error} what="settings" onRetry={timing.refetch} />}
      {timing.data && (
        <section className="card stack" aria-label="Time limits">
          <h2 className="sub">Time limits</h2>
          <Field
            label="Late-arrival grace (minutes)"
            help="A booking whose check-in is more than this after its booked time shows as “Arrived late”. Example: booked 10:00, grace 15 → a check-in after 10:15 is late."
          >
            {num(v.late_grace_minutes, (n) => setV({ ...v, late_grace_minutes: n }), "Late-arrival grace (minutes)")}
          </Field>
          <Field
            label="Minimum inspection time (minutes)"
            help="An inspection faster than this, from Start inspection to sending the wrap-up, shows as “Too quick”. Used for any type without its own number below."
          >
            {num(v.min_minutes_default, (n) => setV({ ...v, min_minutes_default: n }), "Minimum inspection time (minutes)")}
          </Field>
          <table className="rows">
            <thead>
              <tr>
                <th>Inspection type</th>
                <th>Minimum minutes</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {types.map((t) => {
                const own = v.min_minutes_by_type[t.key];
                return (
                  <tr key={t.key}>
                    <td>{t.label}</td>
                    <td>
                      {own === undefined ? (
                        <span className="muted">{v.min_minutes_default} (default)</span>
                      ) : (
                        num(own, (n) => byType(t.key, n), `Minimum minutes for ${t.label}`)
                      )}
                    </td>
                    <td>
                      {edit &&
                        (own === undefined ? (
                          <button className="link" onClick={() => byType(t.key, v.min_minutes_default)}>
                            Set own number
                          </button>
                        ) : (
                          <button className="link" onClick={() => byType(t.key, undefined)}>
                            Use default
                          </button>
                        ))}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="muted small">
            Times are the server's: when it got Start and when it got Submit. A booking whose Start never reached the server is never
            flagged.
          </p>
        </section>
      )}
      <MediaRetention edit={edit} />
      <LinkExpiry edit={edit} />
    </>
  );
}

type MediaSettings = { photo_days: number; video_days: number };

/** How long original photos and videos stay on the server (0: for ever). */
function MediaRetention({ edit }: { edit: boolean }) {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const q = useQuery({ queryKey: keys.settings("media"), queryFn: ({ signal }) => api<MediaSettings>("settings/media", { signal }) });
  const [v, setV] = useState<MediaSettings | null>(null);
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    if (q.data) setV(q.data);
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api("settings/media", { method: "PUT", body: v }),
    onSuccess: () => {
      say("Saved. Older files are removed within the hour.");
      void refresh(keys.settings());
    },
    onError: fail,
  });
  if (q.isError) return <LoadError error={q.error} what="storage settings" onRetry={q.refetch} />;
  if (!v) return null;
  const row = (key: keyof MediaSettings, label: string) => (
    <Field label={label} help="0 keeps them for ever. Otherwise 30 to 3650 days, counted from when the file was uploaded.">
      <input
        type="number"
        min={0}
        max={3650}
        step={1}
        aria-label={label}
        disabled={!edit}
        value={v[key]}
        style={{ width: 90 }}
        onChange={(e) => setV({ ...v, [key]: Math.max(0, Math.round(Number(e.target.value) || 0)) })}
      />
      <span className="muted small"> {v[key] ? `days` : "kept for ever"}</span>
    </Field>
  );
  const bad = (n: number) => n !== 0 && (n < 30 || n > 3650);
  // keeping files for less time deletes originals for good within the hour: asked first (web review SE-C-9)
  const shorter = (now: number, before: number | undefined) => now !== 0 && (before === 0 || before === undefined || now < before);
  const deletes = shorter(v.photo_days, q.data?.photo_days) || shorter(v.video_days, q.data?.video_days);
  return (
    <section className="card stack" aria-label="Photo and video storage">
      {asking && (
        <Confirm
          title="Delete older photos and videos for good?"
          confirmLabel="Save and delete"
          danger
          onConfirm={() => {
            setAsking(false);
            save.mutate();
          }}
          onCancel={() => setAsking(false)}
        >
          <p>
            Original photos and videos of completed bookings older than the new limit are deleted from the server within the hour. This
            can&apos;t be undone.
          </p>
        </Confirm>
      )}
      <div className="bar">
        <h2 className="sub grow">Photo and video storage</h2>
        {edit && (
          <button
            className="primary"
            disabled={save.isPending || bad(v.photo_days) || bad(v.video_days) || JSON.stringify(v) === JSON.stringify(q.data)}
            onClick={() => (deletes ? setAsking(true) : save.mutate())}
          >
            Save
          </button>
        )}
      </div>
      {row("photo_days", "Keep photos for (days)")}
      {row("video_days", "Keep videos for (days)")}
      <p className="muted small">
        After that, the original photos and videos of completed bookings are deleted from the server for good. Reports already made keep
        their pictures, but the report's Download photos and Download videos buttons then tell the customer the files are no longer
        available. Bookings not yet completed are never touched.
      </p>
    </section>
  );
}

/** How long links that leave Vayu keep working (webhook PDF links, photo / video / file links,
 *  the links printed in a PDF). Checked when a link is opened, so a change reaches links already
 *  sent. The report's verify link and QR never expire. */
function LinkExpiry({ edit }: { edit: boolean }) {
  const { say, fail } = useToast();
  const refresh = useRefresh();
  const q = useQuery({ queryKey: keys.settings("links"), queryFn: ({ signal }) => api<{ days: number }>("settings/links", { signal }) });
  const [days, setDays] = useState<number | null>(null);
  useEffect(() => {
    if (q.data) setDays(q.data.days);
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api("settings/links", { method: "PUT", body: { days } }),
    onSuccess: () => {
      say("Saved. Links already sent follow it too.");
      void refresh(keys.settings());
    },
    onError: fail,
  });
  if (q.isError) return <LoadError error={q.error} what="link settings" onRetry={q.refetch} />;
  if (days === null) return null;
  const bad = days < 1 || days > 3650;
  return (
    <section className="card stack" aria-label="Download links">
      <div className="bar">
        <h2 className="sub grow">Download links</h2>
        {edit && (
          <button className="primary" disabled={save.isPending || bad || days === q.data?.days} onClick={() => save.mutate()}>
            Save
          </button>
        )}
      </div>
      <Field label="Links work for (days)" help="1 to 3650 days.">
        <input
          type="number"
          min={1}
          max={3650}
          step={1}
          aria-label="Links work for (days)"
          disabled={!edit}
          value={days}
          style={{ width: 90 }}
          onChange={(e) => setDays(Math.round(Number(e.target.value) || 0))}
        />
      </Field>
      <p className="muted small">
        Covers the PDF link in webhooks and every photo, video and file download link (in webhooks, the API, Excel files and PDFs). It
        counts from when the link was made, and a change applies to links already sent. The verify link and QR on inspection reports never
        expire.
      </p>
    </section>
  );
}
