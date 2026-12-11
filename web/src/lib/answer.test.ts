import { describe, expect, it } from "vitest";
import { answerChip, voiceLength, waited } from "./answer";

describe("answer chip", () => {
  const now = new Date("2026-12-11T05:00:00Z"); // 10:30 am IST
  it("says how long Ops have waited", () => {
    expect(waited("2026-12-11T04:35:00Z", now)).toBe("25 min");
    expect(waited("2026-12-11T03:00:00Z", now)).toBe("2 h");
    expect(waited("2026-12-11T03:55:00Z", now)).toBe("1 h 5 min");
    expect(waited("2026-12-11T05:01:00Z", now)).toBe("just now"); // a phone clock ahead
  });
  it("is amber while waiting, green once accepted, none when nobody is asked", () => {
    expect(answerChip({ state: "needed", since: "2026-12-11T04:35:00Z", why: "new" }, now)).toEqual({
      text: "Waiting for answer · 25 min",
      tone: "warn",
    });
    expect(answerChip({ state: "needed", since: "2026-12-11T04:35:00Z", why: "time_changed" }, now)?.text).toBe(
      "New time · waiting for answer · 25 min",
    );
    expect(answerChip({ state: "accepted", at: "2026-12-11T04:35:00Z" }, now)).toEqual({ text: "Accepted 10:05 am", tone: "ok" });
    expect(answerChip(null, now)).toBeNull();
  });
  it("writes a voice note's length as a clock", () => {
    expect(voiceLength(14)).toBe("0:14");
    expect(voiceLength(62)).toBe("1:02");
  });
});
