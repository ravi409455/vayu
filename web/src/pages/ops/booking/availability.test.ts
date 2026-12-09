import { describe, expect, it } from "vitest";
import type { Booking } from "../../../api/types";
import { availability } from "./Actions";

// as the phone's AssignSheet: busy when another booking of theirs is within 90 minutes that day
const b = (id: string, expert: number | null, time: string, stage = "assigned") =>
  ({ id, assigned_expert: expert, stage, answers: { booking_id: id, inspection_time: time } }) as unknown as Booking;

describe("availability", () => {
  const me = b("ME", null, "10:30");
  const day = [me, b("A", 7, "11:45"), b("B", 7, "09:00"), b("C", 8, "08:00"), b("D", 8, "10:00", "cancelled")];
  it("counts their other bookings and says who is busy and with what", () => {
    expect(availability(me, day, 7)).toMatchObject({ count: 2, clash: { id: "A" } }); // 75 minutes after
    const free = availability(me, day, 8); // 08:00 is 150 minutes before; the cancelled one does not count
    expect(free.count).toBe(1);
    expect(free.clash).toBeUndefined();
    expect(availability(me, day, 9)).toMatchObject({ count: 0, clash: undefined });
  });
});
