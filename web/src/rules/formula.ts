// The Calculation question's formula language: docs/plan-review-and-calculation.md.
// Mirrors backend/apps/forms/formula.py (parser + evaluator) and the phone's evaluator; all three
// run the cases in /shared/formula-vectors.

export type Tree =
  { num: number } | { text: string } | { bool: boolean } | { ref: string } | { op: string; args: Tree[] } | { fn: string; args: Tree[] };

export const MAX_LENGTH = 2000;
export const MAX_DEPTH = 64;
/** name -> [fewest, most] arguments (null: no limit). */
export const FUNCTIONS: Record<string, [number, number | null]> = {
  IF: [3, 3],
  AND: [1, null],
  OR: [1, null],
  NOT: [1, 1],
  ROUND: [2, 2],
  MIN: [1, null],
  MAX: [1, null],
  ABS: [1, 1],
};
const COMPARE = ["=", "<>", "<", ">", "<=", ">="];
/** form.key, or a Lookup's copied answer: start.previous_booking.copied.booking.km */
export const REF_RE =
  /^(booking|start|inspection|end|review|timing|expert)\.[a-z0-9_]{1,63}(?:\.copied\.(?:booking|start|inspection|end|entry)\.[a-z0-9_]{1,63})?$/;
const TOKEN = /(\s+)|(\d+(?:\.\d+)?)|("(?:[^"]|"")*")|(\{[^{}]*\})|(<=|>=|<>|[-+*/=<>(),])|([A-Za-z_][A-Za-z0-9_]*)/y;
const KINDS = ["space", "num", "text", "ref", "op", "word"] as const;
type Token = { kind: (typeof KINDS)[number]; text: string; at: number };

/** A formula that cannot be read. [code] is stable; [at] is the character it was found at. */
export class FormulaError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly at = 0,
  ) {
    super(message);
  }
}

function tokens(src: string): Token[] {
  const out: Token[] = [];
  let i = 0;
  while (i < src.length) {
    TOKEN.lastIndex = i;
    const m = TOKEN.exec(src);
    if (!m) {
      const ch = src[i];
      if (ch === '"') throw new FormulaError("UNCLOSED_TEXT", "A text in quotes is not closed.", i);
      if (ch === "{") throw new FormulaError("UNCLOSED_REF", "A { is not closed with }.", i);
      throw new FormulaError("SYNTAX", `'${ch}' can't be used here.`, i);
    }
    const g = m.slice(1).findIndex((x) => x !== undefined);
    if (KINDS[g] !== "space") out.push({ kind: KINDS[g]!, text: m[0], at: i });
    i = TOKEN.lastIndex;
  }
  return out;
}

class Parser {
  private pos = 0;
  private readonly toks: Token[];
  constructor(private readonly src: string) {
    this.toks = tokens(src);
  }

  private peek(): Token | undefined {
    return this.toks[this.pos];
  }
  private at(): number {
    return this.peek()?.at ?? this.src.length;
  }
  private takeOp(...ops: string[]): string | null {
    const t = this.peek();
    if (t && t.kind === "op" && ops.includes(t.text)) {
      this.pos++;
      return t.text;
    }
    return null;
  }
  private expect(op: string, what: string): void {
    if (this.takeOp(op) === null) throw new FormulaError("SYNTAX", `Expected ${what}.`, this.at());
  }

  whole(): Tree {
    if (this.toks.length === 0) throw new FormulaError("EMPTY", "Write a formula.");
    const tree = this.compare(0);
    if (this.pos !== this.toks.length) throw new FormulaError("SYNTAX", `'${this.toks[this.pos]!.text}' can't be used here.`, this.at());
    return tree;
  }
  private binary(ops: string[], next: (d: number) => Tree, depth: number): Tree {
    let left = next(depth);
    for (let op = this.takeOp(...ops); op !== null; op = this.takeOp(...ops)) left = { op, args: [left, next(depth)] };
    return left;
  }
  private compare(depth: number): Tree {
    return this.binary(COMPARE, (d) => this.additive(d), depth);
  }
  private additive(depth: number): Tree {
    return this.binary(["+", "-"], (d) => this.term(d), depth);
  }
  private term(depth: number): Tree {
    return this.binary(["*", "/"], (d) => this.unary(d), depth);
  }
  private unary(depth: number): Tree {
    if (depth > MAX_DEPTH) throw new FormulaError("TOO_DEEP", "Too many brackets inside each other.", this.at());
    if (this.takeOp("-")) return { op: "neg", args: [this.unary(depth + 1)] };
    if (this.takeOp("+")) return this.unary(depth + 1);
    return this.primary(depth);
  }
  private primary(depth: number): Tree {
    const t = this.peek();
    if (!t) throw new FormulaError("SYNTAX", "The formula ends too early.", this.src.length);
    if (t.kind === "op" && t.text === "(") {
      this.pos++;
      const inner = this.compare(depth + 1);
      this.expect(")", "a closing )");
      return inner;
    }
    if (t.kind === "op") throw new FormulaError("SYNTAX", `'${t.text}' can't be used here.`, t.at);
    this.pos++;
    if (t.kind === "num") return { num: Number(t.text) };
    if (t.kind === "text") return { text: t.text.slice(1, -1).replaceAll('""', '"') };
    if (t.kind === "ref") {
      const name = t.text.slice(1, -1).trim();
      if (!REF_RE.test(name)) throw new FormulaError("BAD_REF", `{${name}} is not a question.`, t.at);
      return { ref: name };
    }
    return this.word(t.text, t.at, depth);
  }
  private word(text: string, at: number, depth: number): Tree {
    const word = text.toUpperCase();
    if (word === "TRUE" || word === "FALSE") return { bool: word === "TRUE" };
    const arity = FUNCTIONS[word];
    if (!arity) throw new FormulaError("UNKNOWN_FUNCTION", `${text} is not a function.`, at);
    this.expect("(", `( after ${word}`);
    const args: Tree[] = [];
    if (this.takeOp(")") === null) {
      args.push(this.compare(depth + 1));
      while (this.takeOp(",")) args.push(this.compare(depth + 1));
      this.expect(")", `) to close ${word}`);
    }
    const [low, high] = arity;
    if (args.length < low || (high !== null && args.length > high)) {
      const need = low === high ? String(low) : `at least ${low}`;
      throw new FormulaError("WRONG_ARG_COUNT", `${word} takes ${need} ${need === "1" ? "value" : "values"}.`, at);
    }
    return { fn: word, args };
  }
}

/** Formula text -> tree. Throws FormulaError. */
export function parse(src: string): Tree {
  if (src.length > MAX_LENGTH) throw new FormulaError("TOO_LONG", `A formula is at most ${MAX_LENGTH} characters.`);
  return new Parser(src).whole();
}

/** The answers a tree names, in the order they first appear. */
export function refs(tree: Tree): string[] {
  const out: string[] = [];
  const walk = (n: Tree) => {
    if ("ref" in n && !out.includes(n.ref)) out.push(n.ref);
    if ("args" in n) n.args.forEach(walk);
  };
  walk(tree);
  return out;
}

// ------------------------------------------------------------------ working out

/** A "choose one" answer: equal to its key and to its label. */
export class Choice {
  constructor(
    readonly key: string,
    readonly label: string,
  ) {}
}
export type Value = number | string | boolean | Choice | null;
export type Outcome = { value: number } | { waiting: string[] } | { error: string };

class Fail extends Error {
  constructor(readonly code: string) {
    super(code);
  }
}

/**
 * Decimal rounding, the same on every platform: to 15 significant digits first (drops float
 * noise: 1.005 is stored as 1.00499...), then half away from zero to [places].
 */
export function roundHalfAway(x: number, places: number): number {
  if (!Number.isFinite(x)) throw new Fail("TOO_BIG");
  const p15 = x.toPrecision(15);
  const neg = p15.startsWith("-");
  const [mant, exp] = (neg ? p15.slice(1) : p15).split("e");
  const dot = mant!.indexOf(".");
  const digits = mant!.replace(".", "");
  const point = (dot < 0 ? mant!.length : dot) + Number(exp ?? 0); // digits before the decimal point
  if (point > 15) return Number(p15) || 0; // 1e15 and over: already whole at 15 digits
  const keep = point + places;
  if (keep < 0) return 0;
  const padded = digits.padEnd(keep + 1, "0");
  let kept = BigInt(padded.slice(0, keep) || "0");
  if (padded[keep]! >= "5") kept += 1n;
  const s = kept.toString().padStart(places + 1, "0");
  const out = Number(`${neg ? "-" : ""}${s.slice(0, s.length - places)}.${s.slice(s.length - places) || "0"}`);
  return out || 0;
}

function num(v: Value): number {
  if (typeof v !== "number") throw new Fail("NOT_A_NUMBER");
  return v;
}
function truth(v: Value): boolean {
  if (typeof v !== "boolean") throw new Fail("NOT_YES_NO");
  return v;
}
function equal(a: Value, b: Value): boolean {
  if (a instanceof Choice || b instanceof Choice) {
    if (a instanceof Choice && b instanceof Choice) return a.key === b.key;
    const [c, other] = (a instanceof Choice ? [a, b] : [b, a]) as [Choice, Value];
    return typeof other === "string" && [c.key.toLowerCase(), c.label.toLowerCase()].includes(other.toLowerCase());
  }
  if (typeof a === "boolean" || typeof b === "boolean") {
    if (typeof a === "boolean" && typeof b === "boolean") return a === b;
    const [flag, other] = (typeof a === "boolean" ? [a, b] : [b, a]) as [boolean, Value];
    return typeof other === "string" && other.toLowerCase() === (flag ? "yes" : "no");
  }
  if (typeof a === "string" && typeof b === "string") return a.toLowerCase() === b.toLowerCase();
  return typeof a === "number" && typeof b === "number" && a === b;
}
function order(op: string, a: Value, b: Value): boolean {
  let x: number | string, y: number | string;
  if (typeof a === "string" && typeof b === "string") [x, y] = [a.toLowerCase(), b.toLowerCase()];
  else if (typeof a === "number" && typeof b === "number") [x, y] = [a, b];
  else throw new Fail("CANT_COMPARE");
  return op === "<" ? x < y : op === ">" ? x > y : op === "<=" ? x <= y : x >= y;
}
function finite(x: number): number {
  if (!Number.isFinite(x)) throw new Fail("TOO_BIG");
  return x;
}

function run(n: Tree, values: Record<string, Value>): Value {
  if ("num" in n) return n.num;
  if ("text" in n) return n.text;
  if ("bool" in n) return n.bool;
  if ("ref" in n) return values[n.ref] ?? null;
  return "op" in n ? operator(n, values) : fn(n as { fn: string; args: Tree[] }, values);
}
function operator(n: { op: string; args: Tree[] }, values: Record<string, Value>): Value {
  const { op, args } = n;
  if (op === "neg") return -num(run(args[0]!, values)) || 0;
  const a = run(args[0]!, values),
    b = run(args[1]!, values);
  if (op === "=" || op === "<>") return equal(a, b) === (op === "=");
  if (["<", ">", "<=", ">="].includes(op)) return order(op, a, b);
  const x = num(a),
    y = num(b);
  if (op === "/" && y === 0) throw new Fail("DIVIDE_BY_ZERO");
  return finite(op === "+" ? x + y : op === "-" ? x - y : op === "*" ? x * y : x / y);
}
function fn(n: { fn: string; args: Tree[] }, values: Record<string, Value>): Value {
  const { args } = n;
  if (n.fn === "IF") return run(truth(run(args[0]!, values)) ? args[1]! : args[2]!, values);
  if (n.fn === "AND" || n.fn === "OR" || n.fn === "NOT") {
    const flags = args.map((a) => truth(run(a, values))); // every one checked, as elsewhere
    return n.fn === "AND" ? flags.every(Boolean) : n.fn === "OR" ? flags.some(Boolean) : !flags[0];
  }
  const nums = args.map((a) => num(run(a, values)));
  if (n.fn === "ABS") return Math.abs(nums[0]!);
  if (n.fn === "MIN") return Math.min(...nums);
  if (n.fn === "MAX") return Math.max(...nums);
  const [x, places] = nums as [number, number]; // ROUND
  if (!Number.isInteger(places) || places < 0 || places > 10) throw new Fail("BAD_ROUND_PLACES");
  return roundHalfAway(x, places);
}

/**
 * The empty answers [tree] needs: an IF waits only for its taken branch once its condition can be
 * worked out (owner, 2026-12-08). An empty or failing condition: both branches count.
 */
function needed(tree: Tree, values: Record<string, Value>): Set<string> {
  const out = new Set<string>();
  const walk = (n: Tree): void => {
    if ("ref" in n) {
      if (values[n.ref] === null || values[n.ref] === undefined) out.add(n.ref);
      return;
    }
    const args = "args" in n ? n.args : [];
    if (!("fn" in n) || n.fn !== "IF") return args.forEach(walk);
    const before = out.size;
    walk(args[0]!);
    if (out.size === before) {
      try {
        return walk(truth(run(args[0]!, values)) ? args[1]! : args[2]!);
      } catch (e) {
        if (!(e instanceof Fail)) throw e;
      }
    }
    walk(args[1]!);
    walk(args[2]!);
  };
  walk(tree);
  return out;
}

/**
 * Work [tree] out. [values]: ref -> number, text, true/false, Choice, or null for an empty answer.
 * An empty answer it needs makes it wait; one only in an IF branch not taken doesn't.
 */
export function evaluate(tree: Tree, values: Record<string, Value>, decimals = 0): Outcome {
  const need = needed(tree, values);
  const waiting = refs(tree).filter((r) => need.has(r));
  if (waiting.length) return { waiting };
  try {
    const v = run(tree, values);
    if (typeof v !== "number") return { error: "NOT_A_NUMBER_RESULT" };
    return { value: roundHalfAway(v, decimals) };
  } catch (e) {
    if (e instanceof Fail) return { error: e.code };
    throw e;
  }
}
