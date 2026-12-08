"""Answer colours (owner, 2026-12-08): plain (light blue when chosen) by default, amber for a minor
problem, red for a worse one, green only when Admin marks it; what printed green before because
of the old automatic rule is marked green once, so reports look the same."""
import importlib

import pytest
from django.apps import apps as django_apps

from apps.forms.fieldtypes import is_check, mark_fine_green, option_tone

pytestmark = pytest.mark.django_db
DOOR = [{"key": "ok", "label": "OK"}, {"key": "dent", "label": "Dent", "is_defect": True,
                                       "severity": "minor"},
        {"key": "not_able_to_check", "label": "Not able to check"}]
FUEL = [{"key": "petrol", "label": "Petrol"}, {"key": "diesel", "label": "Diesel"}]


def test_green_only_when_marked():
    assert option_tone({"key": "petrol"}) is None
    assert option_tone({"key": "ok", "tone": "ok"}) == "ok"
    assert option_tone({"key": "s", "is_defect": True, "severity": "minor"}) == "warn"
    assert option_tone({"key": "s", "is_defect": True}) == "warn"
    assert option_tone({"key": "b", "is_defect": True, "severity": "critical"}) == "bad"
    assert is_check(DOOR) and not is_check(FUEL)


def test_what_printed_green_is_marked_green_once_and_plain_facts_stay_plain():
    marked = mark_fine_green(DOOR)
    assert [o.get("tone") for o in marked] == ["ok", None, None]      # "not able to check": plain
    assert mark_fine_green(FUEL) == FUEL


def test_the_data_step_marks_every_version_and_the_library():
    from apps.forms.models import (
        Field,
        Form,
        FormVersion,
        LibraryItem,
        LibraryRevision,
        Page,
        Section,
    )

    form = Form.objects.create(key="pdi", name="PDI")
    v = FormVersion.objects.create(form=form, number=1)
    sec = Section.objects.create(version=v, page=Page.objects.create(version=v, title="P"),
                                 title="S")
    door = Field.objects.create(version=v, section=sec, key="door", label="Door",
                                type="single_choice", config={"options": DOOR})
    fuel = Field.objects.create(version=v, section=sec, key="fuel", label="Fuel",
                                type="single_choice", config={"options": FUEL})
    item = LibraryItem.objects.create(kind="section", key="body", name="Body", definition={
        "title": "Body", "fields": [{"key": "door", "label": "Door", "type": "single_choice",
                                     "config": {"options": DOOR}}]})
    LibraryRevision.objects.create(item=item, revision=1, name="Body", definition=item.definition)
    step = importlib.import_module("apps.forms.migrations.0032_mark_fine_green")
    step.forward(django_apps, None)
    door.refresh_from_db()
    fuel.refresh_from_db()
    item.refresh_from_db()
    assert door.config["options"][0]["tone"] == "ok" and fuel.config["options"] == FUEL
    assert item.definition["fields"][0]["config"]["options"][0]["tone"] == "ok"
    assert LibraryRevision.objects.get().definition == item.definition
