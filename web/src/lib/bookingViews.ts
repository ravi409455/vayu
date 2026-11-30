// The Bookings tabs (Unassigned, Upcoming...), the Date filter, and their counts: the Bookings page
// and the Ops home ask the same questions, so a number and its list always agree.
import { useQuery } from "@tanstack/react-query";
import { api, type Page } from "../api/client";
import { keys } from "../api/keys";
import type { Booking } from "../api/types";
import { addDays, isoDay, today } from "./format";

export type View =
  "today" | "unassigned" | "checked_in" | "in_progress" | "uploading" | "upcoming" | "completed" | "late" | "quick" | "all";

/** The Date filter's choices. It is separate from the tabs and applies to every one of them. */
export const DATES = [
  ["any", "Any time"],
  ["today", "Today"],
  ["tomorrow", "Tomorrow"],
  ["next7", "Next 7 days"],
  ["yesterday", "Yesterday"],
  ["last7", "Last 7 days"],
  ["month", "This month"],
  ["custom", "Custom range…"],
] as const;
export type When = (typeof DATES)[number][0];

/** The days a Date choice covers, as the server's date_from / date_to (India's today). */
export function dateRange(when: When, custom: { from: string; to: string }, now = new Date()): Record<string, string> {
  const t = today(now);
  const range = (date_from: string, date_to: string) => ({ date_from, date_to });
  switch (when) {
    case "today":
      return range(t, t);
    case "tomorrow":
      return range(addDays(t, 1), addDays(t, 1));
    case "next7":
      return range(t, addDays(t, 6));
    case "yesterday":
      return range(addDays(t, -1), addDays(t, -1));
    case "last7":
      return range(addDays(t, -6), t);
    case "month": {
      const [y, m] = t.split("-").map(Number);
      return range(`${t.slice(0, 8)}01`, isoDay(new Date(y!, m!, 0))); // day 0 of next month = last day
    }
    case "custom":
      return Object.fromEntries(Object.entries({ date_from: custom.from, date_to: custom.to }).filter(([, v]) => v));
    default:
      return {};
  }
}

/** What each tab asks the server for (on top of the person's own filters, the Date one included).
 *  "today" is not a tab any more: the Ops home's numbers still ask it. */
export function viewQuery(view: View, now = new Date()): Record<string, string> {
  const t = today(now);
  switch (view) {
    case "today":
      return { date_from: t, date_to: t, order: "schedule" };
    case "unassigned":
      return { stage: "draft", order: "schedule" };
    case "checked_in": // in progress on the server, "Start inspection" not tapped yet
      return { stage: "checked_in", order: "schedule" };
    case "in_progress":
      return { stage: "in_progress", order: "schedule" };
    case "uploading":
      return { stage: "submitted" };
    case "upcoming": // not started yet, booked for later than now
      return { upcoming: "1", order: "schedule" };
    case "completed":
      return { stage: "completed" };
    case "late":
      return { timing: "late" }; // Admin / Ops only (the limits are on the Settings page)
    case "quick":
      return { timing: "quick" };
    default:
      return {};
  }
}

/** How many bookings a query matches: the same question the list asks, so a number and its list agree. */
export function useCount(query: Record<string, string>, enabled = true) {
  return useQuery({
    queryKey: keys.bookings("count", query),
    enabled,
    staleTime: 30_000,
    queryFn: ({ signal }) => api<Page<Booking>>("bookings", { query, signal }),
  }).data?.count;
}
