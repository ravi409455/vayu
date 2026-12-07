// Which booking actions the server allows in which stage (backend bookings/services.py and stages.py).
// One rule for the booking page and the Bookings list, so neither offers what the server refuses.
import type { Booking, Inspection } from "../api/types";

export type BookingAction = "assign" | "reschedule" | "cancel" | "release" | "type";

export function allowedActions(b: Pick<Booking, "stage">, can: (perm: string) => boolean): Set<BookingAction> {
  const s = b.stage;
  const out = new Set<BookingAction>();
  if (can("bookings.assign") && (s === "draft" || s === "assigned")) out.add("assign");
  if (can("bookings.reschedule") && (s === "draft" || s === "assigned")) out.add("reschedule");
  if (can("bookings.cancel") && (s === "draft" || s === "assigned" || s === "in_progress")) out.add("cancel");
  if (can("bookings.force_release") && s === "in_progress") out.add("release");
  if (can("bookings.edit") && (s === "draft" || s === "assigned")) out.add("type");
  return out;
}

/** Ops change an expert's files and Key Checks only once the expert has submitted (uploading or done),
 *  or their files once Ops took a half-done inspection over (beta #19). */
export const opsMayEdit = (b: Pick<Booking, "stage">, insp?: Pick<Inspection, "status" | "taken_over_at">) =>
  b.stage === "submitted" || b.stage === "completed" || (insp?.status === "draft" && !!insp.taken_over_at);

/** Ops' Review is open from the check-in on, also after a cancel (server review.is_open); a
 *  conflict still waits, which the server's reply says. */
export const checkedIn = (b: Pick<Booking, "stage" | "started_at">) =>
  !!b.started_at && ["in_progress", "submitted", "completed", "cancelled"].includes(b.stage);
