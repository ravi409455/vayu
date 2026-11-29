import { describe, expect, it } from "vitest";
import { homeText, parseHome, phoneWords } from "./Users";

const p = (over: Partial<Parameters<typeof phoneWords>[0] & object>) => ({
  devices: 1,
  drafts: 0,
  files: 0,
  unknown: false,
  signed_out_holding: 0,
  last_seen_at: null,
  ...over,
});

describe("deactivate and sign-out warnings say what the phone holds (F-243)", () => {
  it("names what would be lost", () => {
    expect(phoneWords(p({ drafts: 1, files: 3 }))).toBe(
      "Their phone still holds 1 unfinished booking and 3 files not yet on the server. These are lost.",
    );
    expect(phoneWords(p({ files: 1 }))).toMatch(/^Their phone still holds 1 file not/);
  });
  it("says when nothing is at risk, and when it cannot know", () => {
    expect(phoneWords(p({}))).toBe("Their phone has sent everything. Nothing is lost.");
    expect(phoneWords(p({ devices: 0 }))).toMatch(/no phone signed in/);
    expect(phoneWords(p({ unknown: true }))).toMatch(/has not said what it holds/);
    expect(phoneWords(undefined)).toBe("Checking their phone…");
  });
  it("counts a phone that signed out still holding work", () => {
    expect(phoneWords(p({ devices: 0, signed_out_holding: 1, drafts: 2, files: 5 }))).toBe(
      "Their phone signed out but still holds 2 unfinished bookings and 5 files not yet on the server. These are lost.",
    );
  });
});

describe("an expert's home is typed as Google Maps copies it", () => {
  it("reads latitude, longitude", () => {
    expect(parseHome("12.9716, 77.5946")).toEqual({ lat: "12.971600", lng: "77.594600" });
    expect(parseHome(" -33.86,151.2 ")).toEqual({ lat: "-33.860000", lng: "151.200000" });
    expect(parseHome("")).toBeNull();
  });
  it("refuses anything else", () => {
    for (const bad of ["12.97", "abc, def", "91, 10", "10, 181", "12.9 77.5"]) expect(parseHome(bad)).toBe("bad");
  });
  it("shows the stored home back the same way", () => {
    expect(homeText({ home_lat: "12.971600", home_lng: "77.594600" })).toBe("12.9716, 77.5946");
    expect(homeText({ home_lat: null, home_lng: null })).toBe("");
  });
});
