"""A rule is given only the answers it reads (rules._read_by); it must say the same as with all."""
import jsonlogic_rs
import pytest

from apps.forms.rules import _read_by

DATA = {"booking": {"city": "pune"}, "inspection": {"a": "x", "n": 3, "gps": {"lat": 1.5}, "none": None,
        "many": ["p", "q"]}, "start": {}, "_today": "2026-12-03", "_defects": ["inspection.a"]}


@pytest.mark.parametrize("rule, reads", [
    ({"==": [{"var": "inspection.a"}, "x"]}, {"inspection": {"a": "x"}}),
    ({"and": [{"var": ["inspection.zz", "d"]}, {"!": [{"var": "start.k"}]}]}, {"inspection": {}, "start": {}}),
    ({"==": [{"var": "inspection.gps.lat"}, 1.5]}, {"inspection": {"gps": {"lat": 1.5}}}),
    ({"and": [{"var": "inspection"}, {"var": "inspection.n"}]}, {"inspection": DATA["inspection"]}),
    ({"and": [{"var": "inspection.n"}, {"var": "inspection"}]}, {"inspection": DATA["inspection"]}),
    ({"in": ["inspection.a", {"var": "_defects"}]}, {"_defects": ["inspection.a"]}),
    ({"some": [{"var": "inspection.many"}, {"==": [{"var": ""}, "q"]}]}, {"inspection": {"many": ["p", "q"]}}),
    ({"all": [{"var": "inspection.many"}, {"!=": [{"var": ""}, "q"]}]}, {"inspection": {"many": ["p", "q"]}}),
    ({"some": [{"var": "inspection.many"}, {"==": [{"var": "inspection.a"}, "x"]}]},
     {"inspection": {"many": ["p", "q"]}}),
    ({"filter": [{"var": "inspection.many"}, {"==": [{"var": ""}, {"var": "inspection.a"}]}]},
     {"inspection": {"many": ["p", "q"]}}),
    ({"reduce": [{"var": "_defects"}, {"+": [{"var": "accumulator"}, 1]}, {"var": "inspection.n"}]},
     {"_defects": ["inspection.a"], "inspection": {"n": 3}}),
    ({"!": {"var": ""}}, DATA),
    ({"var": {"if": [True, "booking.city"]}}, DATA),
    ({"==": [{"var": "nowhere.at.all"}, None]}, {}),
    (True, {}),
])
def test_only_what_it_reads_and_the_same_answer(rule, reads):
    given = _read_by(rule, DATA)
    assert given == reads
    assert jsonlogic_rs.apply(rule, given) == jsonlogic_rs.apply(rule, DATA)
