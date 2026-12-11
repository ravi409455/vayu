import type { LeadAnswer } from "../api/types";
import { fmtClock, fmtStamp } from "./format";
import { fmtMinutes } from "./timing";

/** How long, in Ops' words: "just now", "25 min", "2 h 5 min", "1 day 2 h" (as the Ops phone says it). */
export function waited(since: string, now = new Date()): string {
  const m = Math.max(0, Math.floor((now.getTime() - new Date(since).getTime()) / 60_000));
  return m < 1 ? "just now" : fmtMinutes(m);
}

/** The chip an assigned booking shows for its expert's answer (the prototype's words); none when
 *  nobody is asked. A time change adds a line under it: "Time changed 9:15 am". */
export function answerChip(a: LeadAnswer | null | undefined, now = new Date()): { text: string; tone: "warn" | "ok"; sub?: string } | null {
  if (!a) return null;
  if (a.state === "accepted") return { text: `Accepted ${fmtClock(a.at)}`, tone: "ok" };
  return {
    text: `Waiting for answer · ${waited(a.since, now)}`,
    tone: "warn",
    ...(a.why === "time_changed" ? { sub: `Time changed ${fmtClock(a.since)}` } : {}),
  };
}

/** The Assign list's note on an expert who denied: "Denied this at 10:42 am", or "on Tue 24 Nov, 9:15 am". */
export function deniedAt(iso: string, now = new Date()): string {
  const stamp = fmtStamp(iso, now);
  return stamp.startsWith("Today, ") ? `Denied this at ${stamp.slice(7)}` : `Denied this on ${stamp}`;
}

/** "0:14", "1:02" */
export const voiceLength = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** How long before the visit a deny came: "2 h 22 min before the visit", "after the visit time";
 *  none without a slot. The slot is India time. */
export function beforeVisit(at: string, day: unknown, time: unknown): string | null {
  if (typeof day !== "string" || typeof time !== "string" || !day || !time) return null;
  const m = Math.floor((new Date(`${day}T${time.slice(0, 5)}:00+05:30`).getTime() - new Date(at).getTime()) / 60_000);
  if (Number.isNaN(m)) return null;
  return m > 0 ? `${fmtMinutes(m)} before the visit` : "after the visit time";
}
