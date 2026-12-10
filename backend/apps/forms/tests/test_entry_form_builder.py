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
    r = admin.patch(url, {"entry_access": {"ops": ["see", "fill"]}, "ops_see": "own"},
                    format="json")
    assert r.status_code == 200, r.json()
    assert (r.json()["entry_access"], r.json()["ops_see"]) == ({"ops": ["fill", "see"]}, "own")
    assert AuditLog.objects.filter(action="form.update", summary__contains="entry_access").exists()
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
    Field.objects.create(version=v, section=Section.objects.get(version=v), key="kind",
                         label="Kind",
                         type="form_choice")
    codes = {i.code for i in validate_version(v)}
    assert "NOT_FOR_ENTRY_FORMS" in codes


def test_ratings_and_key_checks_are_not_for_an_entry_form(admin):
    form = _create(admin).json()
    v = FormVersion.objects.get(form_id=form["id"])
    FormVersion.objects.filter(pk=v.pk).update(key_checks=[{"key": "fuel", "label": "Fuel"}])
    v.refresh_from_db()
    assert any(i.code == "NOT_FOR_ENTRY_FORMS" and i.path == "version"
               for i in validate_version(v))



def test_clone_is_on_for_the_booking_form_only(admin):
    from apps.forms.services import ensure_system_forms
    ensure_system_forms()
    assert Form.objects.get(type="booking").allow_clone
    assert _create(admin).json()["allow_clone"] is False


def test_clone_is_switched_audited_and_refused_on_other_forms(admin):
    form = _create(admin).json()
    r = admin.patch(f"/api/v1/forms/{form['id']}", {"allow_clone": True}, format="json")
    assert r.status_code == 200 and r.json()["allow_clone"] is True, r.json()
    assert AuditLog.objects.filter(action="form.update", summary__contains="allow_clone").exists()
    custom = admin.post("/api/v1/forms", {"key": "pdi", "name": "PDI"}, format="json").json()
    assert admin.patch(f"/api/v1/forms/{custom['id']}", {"allow_clone": True},
                       format="json").status_code == 400


def test_clone_set_on_create_and_kept_by_duplicate(admin):
    r = admin.post("/api/v1/forms", {"key": "sh", "name": "Service history", "type": "entry",
                                     "entry_prefix": "SH", "allow_clone": True}, format="json")
    assert r.status_code == 201 and r.json()["allow_clone"] is True, r.json()
    r = admin.post(f"/api/v1/forms/{r.json()['id']}/duplicate",
                   {"key": "sh2", "name": "Copy", "entry_prefix": "SV"}, format="json")
    assert r.status_code == 201, r.json()
    assert Form.objects.get(key="sh2").allow_clone
