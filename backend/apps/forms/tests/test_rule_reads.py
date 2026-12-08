"""A rule is given only the answers it reads (rules._read_by); it must say the same as with all."""
import jsonlogic_rs
import pytest

from apps.forms.models import Field, FormVersion
from apps.forms.rules import _read_by, spec_from_version
from apps.forms.tests.conftest import publish
from apps.forms.tests.test_calculation import form_v  # noqa: F401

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


@pytest.mark.django_db
def test_a_published_forms_rules_are_read_once_a_drafts_each_time(form_v, add_field):  # noqa: F811
    v, section = form_v
    add_field(section, "km", type="number")

    def keys():
        return {f.key for f in spec_from_version(FormVersion.objects.get(pk=v)).fields}
    assert "km" in keys()
    Field.objects.filter(version=v, key="km").update(key="kms")
    assert "kms" in keys()                                   # a draft: as it is now
    publish(v)
    assert "kms" in keys()
    Field.objects.filter(version=v, key="kms").update(key="changed")
    assert "kms" in keys()                                   # published: kept in memory
    FormVersion.objects.filter(pk=v).update(row_version=99)
    assert "changed" in keys()                               # other content: read again


def test_settings_values_rules_may_read(db):
    """settings.<key> in any form's rules (owner, 2026-12-07): today's Settings, defaults when unset."""
    from apps.forms.rules import SETTINGS_FACTS, settings_facts

    assert settings_facts() == {"late_grace_minutes": 15, "min_minutes_default": 30}
    assert set(settings_facts()) == set(SETTINGS_FACTS)
