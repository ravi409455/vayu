import { AlertCircle, AlertTriangle, Info, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { useRefresh } from "../api/hooks";

export type NoticeLevel = "info" | "important" | "urgent";
export type MyNotice = {
  id: number;
  level: NoticeLevel;
  title: string;
  body: string;
  starts_at: string;
  ends_at: string;
  live: boolean;
  done: boolean;
};

const ICON = { info: Info, important: AlertTriangle, urgent: AlertCircle };
const untilText = (iso: string) => "Until " + new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/** One notice as everyone sees it: Info has a ×; important and urgent stay until Got it. */
export function NoticeCard({
  n,
  onDone,
  more,
  onMore,
}: {
  n: Pick<MyNotice, "level" | "title" | "body" | "ends_at">;
  onDone?: () => void;
  more?: number;
  onMore?: () => void;
}) {
  const Icon = ICON[n.level];
  const info = n.level === "info";
  return (
    <section className={`notice ${n.level}`} aria-label={`Notice: ${n.title}`}>
      <div className="notice-head">
        <Icon size={18} aria-hidden />
        <strong>{n.title}</strong>
        {info && onDone && (
          <button className="icon-btn" aria-label="Close notice" onClick={onDone}>
            <X size={16} aria-hidden />
          </button>
        )}
      </div>
      <p>{n.body}</p>
      <div className="notice-foot">
        <span>{untilText(n.ends_at)}</span>
        <span className="grow" />
        {!!more && (
          <button className="link" onClick={onMore}>
            +{more} more
          </button>
        )}
        {!info && onDone && (
          <button className="primary small" onClick={onDone}>
            Got it
          </button>
        )}
      </div>
    </section>
  );
}

/** The signed-in person's live notices, most important first; the one on top is told it was seen. */
export function TopNotices() {
  const refresh = useRefresh();
  const [all, setAll] = useState(false);
  const q = useQuery({
    queryKey: ["notices"],
    refetchInterval: 60_000, // an ended notice goes within a minute
    queryFn: ({ signal }) => api<{ results: MyNotice[] }>("notices", { signal }),
  });
  const open = (q.data?.results ?? []).filter((n) => n.live && !n.done);
  const first = open[0]?.id;
  useEffect(() => {
    if (first) void api(`notices/${first}/seen`, { method: "POST" }).catch(() => undefined);
  }, [first]);
  if (!open.length) return null;
  const done = (id: number) => void api(`notices/${id}/done`, { method: "POST" }).then(() => refresh(["notices"]));
  const shown = all ? open : open.slice(0, 1);
  return (
    <div className="notices">
      {shown.map((n, i) => (
        <NoticeCard key={n.id} n={n} onDone={() => done(n.id)} more={!all && i === 0 ? open.length - 1 : 0} onMore={() => setAll(true)} />
      ))}
    </div>
  );
}
