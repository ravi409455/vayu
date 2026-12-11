import type { LeadAnswer } from "../api/types";
import { fmtClock } from "./format";

/** How long, in Ops' words: "just now", "25 min", "2 h", "1 h 5 min". */
export function waited(since: string, now = new Date()): string {
  const m = Math.max(0, Math.floor((now.getTime() - new Date(since).getTime()) / 60_000));
  if (m < 1) return "just now";
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} h ${m % 60} min` : `${h} h`;
}

/** The chip an assigned booking shows for its expert's answer; none when nobody is asked. */
export function answerChip(a: LeadAnswer | null | undefined, now = new Date()): { text: string; tone: "warn" | "ok" } | null {
  if (!a) return null;
  if (a.state === "accepted") return { text: `Accepted ${fmtClock(a.at)}`, tone: "ok" };
  return {
    text: `${a.why === "time_changed" ? "New time · w" : "W"}aiting for answer · ${waited(a.since, now)}`,
    tone: "warn",
  };
}

/** "0:14", "1:02" */
export const voiceLength = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
