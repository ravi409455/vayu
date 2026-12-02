// @vitest-environment node
// Runs the shared cases in /shared/formula-vectors (the Python and Kotlin suites run the same files).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { Choice, FormulaError, evaluate, parse, refs, roundHalfAway, type Tree, type Value } from "./formula";

const load = (name: string) => JSON.parse(readFileSync(new URL(`../../../shared/formula-vectors/${name}`, import.meta.url), "utf8"));
type ParseCase = { name: string; text: string; ast?: Tree; error?: string };
type EvalCase = { name: string; text: string; ast: Tree; values: Record<string, unknown>; decimals: number; expected: object };
const PARSE: ParseCase[] = load("parse_vectors.json");
const EVAL: EvalCase[] = load("eval_vectors.json");

const value = (v: unknown): Value =>
  v !== null && typeof v === "object" ? new Choice(...((v as { choice: [string, string] }).choice)) : (v as Value);

describe("shared parse cases", () => {
  it.each(PARSE.map((c) => [c.name, c] as const))("%s", (_, c) => {
    if (c.error) {
      expect(() => parse(c.text)).toThrow(FormulaError);
      try {
        parse(c.text);
      } catch (e) {
        expect((e as FormulaError).code).toBe(c.error);
      }
    } else {
      expect(parse(c.text)).toEqual(c.ast);
    }
  });
});

describe("shared evaluation cases", () => {
  it.each(EVAL.map((c) => [c.name, c] as const))("%s", (_, c) => {
    const values = Object.fromEntries(Object.entries(c.values).map(([k, v]) => [k, value(v)]));
    expect(evaluate(c.ast, values, c.decimals)).toEqual(c.expected);
  });
});

describe("formula", () => {
  it("says where an error is", () => {
    expect(() => parse("1 + SUM(2)")).toThrow(expect.objectContaining({ code: "UNKNOWN_FUNCTION", at: 4 }));
    expect(() => parse("(1 + 2")).toThrow(expect.objectContaining({ code: "SYNTAX", at: 6 }));
  });
  it("lists refs in first-use order", () => {
    expect(refs(parse("{review.b} + IF({review.a} = 1, {review.b}, 0)"))).toEqual(["review.b", "review.a"]);
  });
  it.each([
    [2.675, 2, 2.68],
    [1.005, 2, 1.01],
    [-0.5, 0, -1],
    [0, 2, 0],
    [1e16, 0, 1e16],
    [123.456, 4, 123.456],
    [0.1 + 0.2, 10, 0.3],
    [0.0004, 2, 0],
    [-0.004, 2, 0],
    [999.995, 2, 1000],
  ])("rounds %f to %i places as %f", (x, places, out) => {
    expect(roundHalfAway(x, places)).toBe(out);
  });
  it("refuses infinity", () => {
    expect(() => roundHalfAway(Infinity, 0)).toThrow();
  });
  it("treats a missing value as empty", () => {
    expect(evaluate(parse("{review.a} + 1"), {})).toEqual({ waiting: ["review.a"] });
  });
});
