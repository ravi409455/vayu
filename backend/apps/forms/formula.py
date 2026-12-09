"""The Calculation question's formula language (docs/plan-review-and-calculation.md).

parse() turns formula text into a small tree of plain JSON, which is stored beside the text
(config.ast); evaluate() works a tree out against answers. The TypeScript port has both; the phone
only evaluates trees. All three run the cases in /shared/formula-vectors.

Tree nodes: {"num": 1.5} {"text": "Yes"} {"bool": true} {"ref": "booking.city"}
{"op": "+", "args": [a, b]} (op is one of + - * / = <> < > <= >= neg) {"fn": "IF", "args": [...]}"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

MAX_LENGTH = 2000
MAX_DEPTH = 64
# name -> (fewest, most) arguments; None: no upper limit
FUNCTIONS: dict[str, tuple[int, int | None]] = {
    "IF": (3, 3), "AND": (1, None), "OR": (1, None), "NOT": (1, 1), "ROUND": (2, 2),
    "MIN": (1, None), "MAX": (1, None), "ABS": (1, 1)}
COMPARE = ("=", "<>", "<", ">", "<=", ">=")
REF_RE = re.compile(r"(booking|start|inspection|end|review|timing|expert)\.[a-z0-9_]{1,63}"
                    # a Lookup's copied answer: start.previous_booking.copied.booking.km
                    r"(?:\.copied\.(?:booking|start|inspection|end|entry)\.[a-z0-9_]{1,63})?")
_TOKEN = re.compile(r"""
    (?P<space>\s+)
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<text>"(?:[^"]|"")*")
  | (?P<ref>\{[^{}]*\})
  | (?P<op><=|>=|<>|[-+*/=<>(),])
  | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
""", re.VERBOSE)


class FormulaError(ValueError):
    """A formula that cannot be read. [code] is stable; [at] is the character it was found at."""

    def __init__(self, code: str, message: str, at: int = 0):
        super().__init__(message)
        self.code, self.at = code, at


# ------------------------------------------------------------------ reading

def _tokens(src: str) -> list[tuple[str, str, int]]:
    out, i = [], 0
    while i < len(src):
        m = _TOKEN.match(src, i)
        if m is None:
            ch = src[i]
            if ch == '"':
                raise FormulaError("UNCLOSED_TEXT", "A text in quotes is not closed.", i)
            if ch == "{":
                raise FormulaError("UNCLOSED_REF", "A { is not closed with }.", i)
            raise FormulaError("SYNTAX", f"'{ch}' can't be used here.", i)
        kind = m.lastgroup or ""
        if kind != "space":
            out.append((kind, m.group(), i))
        i = m.end()
    return out


class _Parser:
    """Recursive descent, one method per precedence level (lowest first)."""

    def __init__(self, src: str):
        self.src, self.toks, self.pos = src, _tokens(src), 0

    def peek(self) -> tuple[str, str, int] | None:
        return self.toks[self.pos] if self.pos < len(self.toks) else None

    def at(self) -> int:
        t = self.peek()
        return t[2] if t else len(self.src)

    def take_op(self, *ops: str) -> str | None:
        t = self.peek()
        if t is not None and t[0] == "op" and t[1] in ops:
            self.pos += 1
            return t[1]
        return None

    def expect(self, op: str, what: str) -> None:
        if self.take_op(op) is None:
            raise FormulaError("SYNTAX", f"Expected {what}.", self.at())

    def whole(self) -> dict:
        if not self.toks:
            raise FormulaError("EMPTY", "Write a formula.")
        tree = self.compare(0)
        if self.pos != len(self.toks):
            raise FormulaError("SYNTAX", f"'{self.toks[self.pos][1]}' can't be used here.",
                               self.at())
        return tree

    def binary(self, ops: tuple[str, ...], next_level, depth: int) -> dict:
        left = next_level(depth)
        while (op := self.take_op(*ops)) is not None:
            left = {"op": op, "args": [left, next_level(depth)]}
        return left

    def compare(self, depth: int) -> dict:
        return self.binary(COMPARE, self.additive, depth)

    def additive(self, depth: int) -> dict:
        return self.binary(("+", "-"), self.term, depth)

    def term(self, depth: int) -> dict:
        return self.binary(("*", "/"), self.unary, depth)

    def unary(self, depth: int) -> dict:
        if depth > MAX_DEPTH:
            raise FormulaError("TOO_DEEP", "Too many brackets inside each other.", self.at())
        if self.take_op("-"):
            return {"op": "neg", "args": [self.unary(depth + 1)]}
        if self.take_op("+"):
            return self.unary(depth + 1)
        return self.primary(depth)

    def primary(self, depth: int) -> dict:
        t = self.peek()
        if t is None:
            raise FormulaError("SYNTAX", "The formula ends too early.", len(self.src))
        kind, text, at = t
        if kind == "op" and text == "(":
            self.pos += 1
            inner = self.compare(depth + 1)
            self.expect(")", "a closing )")
            return inner
        if kind not in ("num", "text", "ref", "word"):
            raise FormulaError("SYNTAX", f"'{text}' can't be used here.", at)
        self.pos += 1
        if kind == "num":
            return {"num": float(text) if "." in text else int(text)}
        if kind == "text":
            return {"text": text[1:-1].replace('""', '"')}
        if kind == "ref":
            name = text[1:-1].strip()
            if not REF_RE.fullmatch(name):
                raise FormulaError("BAD_REF", f"{{{name}}} is not a question.", at)
            return {"ref": name}
        return self.word(text, at, depth)

    def word(self, text: str, at: int, depth: int) -> dict:
        word = text.upper()
        if word in ("TRUE", "FALSE"):
            return {"bool": word == "TRUE"}
        if word not in FUNCTIONS:
            raise FormulaError("UNKNOWN_FUNCTION", f"{text} is not a function.", at)
        self.expect("(", f"( after {word}")
        args: list[dict] = []
        if self.take_op(")") is None:
            args.append(self.compare(depth + 1))
            while self.take_op(","):
                args.append(self.compare(depth + 1))
            self.expect(")", f") to close {word}")
        low, high = FUNCTIONS[word]
        if len(args) < low or (high is not None and len(args) > high):
            need = str(low) if low == high else f"at least {low}"
            raise FormulaError("WRONG_ARG_COUNT",
                               f"{word} takes {need} {'value' if need == '1' else 'values'}.", at)
        return {"fn": word, "args": args}


def parse(src: str) -> dict:
    """Formula text -> tree. Raises FormulaError."""
    if len(src) > MAX_LENGTH:
        raise FormulaError("TOO_LONG", f"A formula is at most {MAX_LENGTH} characters.")
    return _Parser(src).whole()


def refs(tree: dict) -> list[str]:
    """The answers a tree names, in the order they first appear."""
    out: list[str] = []

    def walk(node: dict) -> None:
        if "ref" in node and node["ref"] not in out:
            out.append(node["ref"])
        for a in node.get("args", ()):
            walk(a)

    walk(tree)
    return out


# ------------------------------------------------------------------ working out

@dataclass(frozen=True)
class Choice:
    """A "choose one" answer: equal to its key and to its label."""
    key: str
    label: str


@dataclass(frozen=True)
class Outcome:
    value: int | float | None = None
    waiting: tuple[str, ...] = ()
    error: str | None = None

    def as_json(self) -> dict:
        if self.error:
            return {"error": self.error}
        if self.waiting:
            return {"waiting": list(self.waiting)}
        return {"value": self.value}


class _Fail(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def round_half_away(x: float, places: int) -> int | float:
    """Decimal rounding, the same on every platform: to 15 significant digits first (drops float
    noise: 1.005 is stored as 1.00499...), then half away from zero."""
    if not math.isfinite(x):
        raise _Fail("TOO_BIG")
    d15 = Decimal(format(x, ".15g"))
    if abs(d15) >= Decimal(10) ** 15:                 # already whole at 15 significant digits
        out = d15
    else:
        out = d15.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if places == 0 or out == out.to_integral_value():
        return int(out) or 0
    return float(out)


def _num(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise _Fail("NOT_A_NUMBER")
    try:
        return float(v)
    except OverflowError:                 # a whole number bigger than a float holds
        raise _Fail("TOO_BIG") from None


def _truth(v: Any) -> bool:
    if not isinstance(v, bool):
        raise _Fail("NOT_YES_NO")
    return v


def _equal(a: Any, b: Any) -> bool:
    if isinstance(a, Choice) or isinstance(b, Choice):
        if isinstance(a, Choice) and isinstance(b, Choice):
            return a.key == b.key
        c, other = (a, b) if isinstance(a, Choice) else (b, a)
        return isinstance(other, str) and other.lower() in (c.key.lower(), c.label.lower())
    if isinstance(a, bool) or isinstance(b, bool):
        if isinstance(a, bool) and isinstance(b, bool):
            return a == b
        flag, other = (a, b) if isinstance(a, bool) else (b, a)
        return isinstance(other, str) and other.lower() == ("yes" if flag else "no")
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() == b.lower()
    if isinstance(a, int | float) and isinstance(b, int | float):
        return a == b
    return False


def _order(op: str, a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        a, b = a.lower(), b.lower()
    elif not (isinstance(a, int | float) and isinstance(b, int | float)
              and not isinstance(a, bool) and not isinstance(b, bool)):
        raise _Fail("CANT_COMPARE")
    return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]


def _finite(x: float) -> float:
    if not math.isfinite(x):
        raise _Fail("TOO_BIG")
    return x


def _eval(node: dict, values: dict[str, Any]) -> Any:
    if "num" in node:
        return float(node["num"])     # always floats while working, as in JS and Kotlin
    if "text" in node:
        return node["text"]
    if "bool" in node:
        return node["bool"]
    if "ref" in node:
        return values[node["ref"]]
    return _operator(node, values) if "op" in node else _function(node, values)


def _operator(node: dict, values: dict[str, Any]) -> Any:
    op, args = node["op"], node["args"]
    if op == "neg":
        return -_num(_eval(args[0], values))
    a, b = _eval(args[0], values), _eval(args[1], values)
    if op in ("=", "<>"):
        return _equal(a, b) == (op == "=")
    if op in ("<", ">", "<=", ">="):
        return _order(op, a, b)
    x, y = _num(a), _num(b)
    if op == "/" and y == 0:
        raise _Fail("DIVIDE_BY_ZERO")
    return _finite({"+": x + y, "-": x - y, "*": x * y}[op] if op != "/" else x / y)


def _function(node: dict, values: dict[str, Any]) -> Any:
    fn, args = node["fn"], node["args"]
    if fn == "IF":
        return _eval(args[1] if _truth(_eval(args[0], values)) else args[2], values)
    if fn in ("AND", "OR", "NOT"):
        flags = [_truth(_eval(a, values)) for a in args]     # every one checked, as elsewhere
        return all(flags) if fn == "AND" else any(flags) if fn == "OR" else not flags[0]
    nums = [_num(_eval(a, values)) for a in args]
    if fn == "ABS":
        return abs(nums[0])
    if fn in ("MIN", "MAX"):
        return min(nums) if fn == "MIN" else max(nums)
    x, places = nums                                        # ROUND
    if places != int(places) or not 0 <= places <= 10:
        raise _Fail("BAD_ROUND_PLACES")
    return round_half_away(x, int(places))


def _needed(tree: dict, values: dict[str, Any]) -> set[str]:
    """The empty answers [tree] needs: an IF waits only for its taken branch once its condition
    can be worked out (owner, 2026-12-08). An empty or failing condition: both branches count."""
    out: set[str] = set()

    def walk(node: dict) -> None:
        if "ref" in node:
            if values.get(node["ref"]) is None:
                out.add(node["ref"])
            return
        args = node.get("args", ())
        if node.get("fn") != "IF":
            for a in args:
                walk(a)
            return
        before = len(out)
        walk(args[0])
        if len(out) == before:
            try:
                walk(args[1] if _truth(_eval(args[0], values)) else args[2])
                return
            except _Fail:
                pass
        walk(args[1])
        walk(args[2])

    walk(tree)
    return out


def evaluate(tree: dict, values: dict[str, Any], decimals: int = 0) -> Outcome:
    """Work [tree] out to a number. [values]: ref -> number, text, bool, Choice, or None for an
    empty answer. An empty answer it needs makes it wait; one only in an IF branch not taken
    doesn't. Waiting answers are listed in the order they first appear."""
    needed = _needed(tree, values)
    empty = tuple(n for n in refs(tree) if n in needed)
    if empty:
        return Outcome(waiting=empty)
    try:
        v = _eval(tree, values)
        if isinstance(v, bool) or not isinstance(v, int | float):
            return Outcome(error="NOT_A_NUMBER_RESULT")
        return Outcome(value=round_half_away(v, decimals))
    except _Fail as e:
        return Outcome(error=e.code)

