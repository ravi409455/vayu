import { describe, expect, it } from "vitest";
import { openBrace, questions, toShown, toStored } from "./formulaText";

const CHOICES = [
  { value: "review.conveyance", label: "review: Conveyance", type: "currency" },
  { value: "review.tshirt", label: "review: Wore the T-shirt?", type: "yes_no" },
  { value: "review.photo", label: "review: T-shirt photo", type: "photo" }, // a formula can't use it
  { value: "review.fee", label: "review: Total fee", type: "calc" },
  { value: "booking.city", label: "booking: City", type: "master_list" },
  { value: "start.note", label: "start: Note", type: "short_text" },
  { value: "start.note_2", label: "start: Note", type: "short_text" }, // two questions, one name
  { value: "check.x", label: "Key Check: X", type: "text" }, // not a form question
];
const QS = questions(CHOICES, "review", "fee");

describe("formula text", () => {
  it("names this form's questions by label and others' with their form", () => {
    expect(QS.map((q) => q.name)).toEqual([
      "Conveyance",
      "Wore the T-shirt?",
      "Booking · City",
      "Check-in · Note (note)",
      "Check-in · Note (note_2)",
    ]);
  });
  it("round-trips between what is shown and what is stored", () => {
    const stored = 'IF({review.tshirt} = "Yes", 50, 0) + {review.conveyance} + IF({booking.city} = "{x}", 1, 0)';
    const shown = toShown(stored, QS);
    expect(shown).toBe('IF({Wore the T-shirt?} = "Yes", 50, 0) + {Conveyance} + IF({Booking · City} = "{x}", 1, 0)');
    expect(toStored(shown, QS)).toEqual({ text: stored });
  });
  it("matches names whatever their case and spacing, and leaves references as they are", () => {
    expect(toStored("{ conveyance } + {review.tshirt}", QS)).toEqual({ text: "{review.conveyance} + {review.tshirt}" });
    expect(toShown("{review.gone}", QS)).toBe("{review.gone}");
  });
  it("says when a name is no question", () => {
    expect(toStored("{Conveyence} + 1", QS)).toEqual({ error: "No question is called “Conveyence”. Type { to pick one." });
  });
  it("finds the open brace the caret is in", () => {
    expect(openBrace("400 + {con", 10)).toEqual({ start: 6, typed: "con" });
    expect(openBrace("{a} + 1", 7)).toBeNull();
    expect(openBrace('"say {', 6)).toBeNull();
    expect(openBrace("400", 3)).toBeNull();
  });
});
