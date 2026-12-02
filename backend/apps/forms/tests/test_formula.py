"""The Calculation formula language: the shared cases in /shared/formula-vectors (the TypeScript and
Kotlin suites run the same files) plus what only the server does."""
import json
from pathlib import Path

import pytest

from apps.forms.formula import Choice, FormulaError, evaluate, parse, refs, round_half_away

VECTORS = Path(__file__).resolve().parents[4] / "shared" / "formula-vectors"
PARSE = json.loads((VECTORS / "parse_vectors.json").read_text())
EVAL = json.loads((VECTORS / "eval_vectors.json").read_text())


def _value(v):
    return Choice(*v["choice"]) if isinstance(v, dict) else v


@pytest.mark.parametrize("case", PARSE, ids=[c["name"] for c in PARSE])
def test_parse_vector(case):
    if "error" in case:
        with pytest.raises(FormulaError) as e:
            parse(case["text"])
        assert e.value.code == case["error"]
    else:
        assert parse(case["text"]) == case["ast"]


@pytest.mark.parametrize("case", EVAL, ids=[c["name"] for c in EVAL])
def test_eval_vector(case):
    values = {k: _value(v) for k, v in case["values"].items()}
    assert evaluate(case["ast"], values, case["decimals"]).as_json() == case["expected"]


def test_every_eval_tree_is_what_its_text_reads_as():
    for case in EVAL:
        assert parse(case["text"]) == case["ast"], case["name"]


def test_errors_say_where():
    with pytest.raises(FormulaError) as e:
        parse("1 + SUM(2)")
    assert (e.value.code, e.value.at) == ("UNKNOWN_FUNCTION", 4)
    with pytest.raises(FormulaError) as e:
        parse("(1 + 2")
    assert (e.value.code, e.value.at) == ("SYNTAX", 6)


def test_refs_in_first_use_order():
    assert refs(parse("{review.b} + IF({review.a} = 1, {review.b}, 0)")) == ["review.b", "review.a"]


@pytest.mark.parametrize(("x", "places", "out"), [
    (2.675, 2, 2.68), (1.005, 2, 1.01), (-0.5, 0, -1), (0.0, 2, 0), (1e16, 0, 10**16),
    (123.456, 4, 123.456), (0.1 + 0.2, 10, 0.3), (0.0004, 2, 0), (-0.004, 2, 0),
    (999.995, 2, 1000)])
def test_round_half_away(x, places, out):
    assert round_half_away(x, places) == out


def test_a_whole_number_too_big_for_a_float_is_too_big():
    assert evaluate(parse("{review.km} + 1"), {"review.km": 10**400}).as_json() == \
        {"error": "TOO_BIG"}


def test_round_refuses_infinity():
    from apps.forms.formula import _Fail
    with pytest.raises(_Fail):
        round_half_away(float("inf"), 0)


def test_a_default_may_be_any_kind_of_answer():
    from apps.forms.formula import evaluate_any

    assert evaluate_any(parse("NOT({timing.late})"), {"timing.late": False}) is True
    assert evaluate_any(parse('"Fine"'), {}) == "Fine"
    assert evaluate_any(parse("{review.grade}"), {"review.grade": Choice("ok", "OK")}) == "ok"
    assert evaluate_any(parse("{review.km} + 1"), {"review.km": None}) is None   # waits
    assert evaluate_any(parse("1 / 0"), {}) is None                               # can't
