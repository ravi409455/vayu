"""Building a form filled on its own: created with its entry ID prefix, settings audited, and
nothing that reads a booking (or comes from the Library) can be published on it."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.forms.models import Field, Form, FormVersion, Section
from apps.forms.rules import validate_version


@pytest.fixture
def admin(make_user):
    c = APIClient()
    c.force_authenticate(make_user("admin"))
    return c


def _create(admin, prefix="SH", key="service_history"):
    return admin.post("/api/v1/forms", {"key": key, "name": "Service history", "type": "entry",
                                        "entry_prefix": prefix}, format="json")


def test_an_entry_form_is_created_with_its_prefix_and_no_inspection_type(admin):
    r = _create(admin)
    assert r.status_code == 201, r.json()
    assert (r.json()["type"], r.json()["entry_prefix"], r.json()["inspection_type"]) == \
        ("entry", "SH", "")
    assert _create(admin, prefix="sh1", key="x").json()["code"] == "INVALID_PREFIX"
    assert _create(admin, prefix="SH", key="y").status_code == 409


def test_entry_settings_are_checked_and_audited(admin):
    form = _create(admin).json()
    url = f"/api/v1/forms/{form['id']}/entry-settings"
    v = FormVersion.objects.get(form_id=form["id"])
    Field.objects.create(version=v, section=Section.objects.filter(version=v).first(), key="amount", label="Amount",
                         type="currency")
    r = admin.patch(url, {"entry_columns": ["amount"], "entry_access": {"ops": ["see", "fill"]},
                          "ops_see": "own"}, format="json")
    assert r.status_code == 200, r.json()
    assert (r.json()["entry_columns"], r.json()["entry_access"], r.json()["ops_see"]) == \
        (["amount"], {"ops": ["fill", "see"]}, "own")
    assert AuditLog.objects.filter(action="form.update", summary__contains="entry_access").exists()
    assert admin.patch(url, {"entry_columns": ["nope"]}, format="json").json()["code"] == \
        "INVALID_COLUMNS"
    assert admin.patch(url, {"entry_access": {"ops": ["fly"]}},
                       format="json").json()["code"] == "INVALID_ACCESS"
    Form.objects.filter(pk=form["id"]).update(entry_last=3)
    assert admin.patch(url, {"entry_prefix": "SV"}, format="json").json()["code"] == \
        "PREFIX_LOCKED"


def test_ops_may_not_change_entry_settings(admin, make_user):
    form = _create(admin).json()
    ops = APIClient()
    ops.force_authenticate(make_user("ops"))
    r = ops.patch(f"/api/v1/forms/{form['id']}/entry-settings", {"ops_see": "own"},
                  format="json")
    assert r.status_code == 403


def test_questions_that_read_a_booking_cannot_be_published_on_an_entry_form(admin):
    form = _create(admin).json()
    v = FormVersion.objects.get(form_id=form["id"])
    Field.objects.create(version=v, section=Section.objects.filter(version=v).first(), key="kind", label="Kind",
                         type="form_choice")
    codes = {i.code for i in validate_version(v)}
    assert "NOT_FOR_ENTRY_FORMS" in codes
