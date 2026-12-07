"""A check-in question shown only when the phone saw a late arrival (beta #13): rules read
timing.late_minutes (what the phone sent) against settings.late_grace_minutes (Settings)."""
import pytest

from apps.bookings.models import Inspection
from apps.forms.models import Form
from apps.media.tests.conftest import s3  # noqa: F401  (in-memory S3 for the selfie)

from .test_review_fixes import _checkin
from .test_submissions import GOOD, assign, ienv, start, submit  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
LATE = {">": [{"var": "timing.late_minutes"}, {"var": "settings.late_grace_minutes"}]}


def _publish_start_with(admin, rule) -> int:
    form = Form.objects.get(type="start")
    v = form.versions.get(status="draft").id
    sec = admin.get(f"/api/v1/form-versions/{v}").json()["pages"][0]["sections"][0]["id"]
    assert admin.post(f"/api/v1/sections/{sec}/fields", {
        "key": "late_reason", "label": "Why late?", "type": "short_text",
        "show_if": rule, "required": True}, format="json").status_code == 201
    rv = admin.get(f"/api/v1/form-versions/{v}").json()["row_version"]
    return admin.post(f"/api/v1/form-versions/{v}/publish", {"row_version": rv}, format="json")


def test_late_by_the_phone_needs_the_reason_on_time_does_not(ienv, booking, settings):
    assert _publish_start_with(ienv.admin, LATE).status_code == 200
    assign(ienv, booking)
    body = _checkin(ienv, booking, settings)
    r = start(ienv.expert, booking, **body, late_minutes=40)            # Settings: 15
    assert r.status_code == 400 and r.json()["errors"] == {"late_reason": "required"}
    body["start_answers"]["late_reason"] = "Time changed"
    r = start(ienv.expert, booking, **body, late_minutes=40)
    assert r.status_code == 200, r.json()
    insp = Inspection.objects.get(status="draft")
    assert insp.checkin_late_minutes == 40 and insp.answers["start"]["late_reason"] == "Time changed"
    assert submit(ienv.expert, booking).status_code == 200              # checked again the same way


def test_no_late_minutes_from_the_phone_never_asks(ienv, booking, settings):
    _publish_start_with(ienv.admin, LATE)
    assign(ienv, booking)
    r = start(ienv.expert, booking, **_checkin(ienv, booking, settings), late_minutes=True)
    assert r.status_code == 200, r.json()
    assert Inspection.objects.get(status="draft").checkin_late_minutes is None


def test_timing_is_known_on_the_check_in_only_and_settings_everywhere(ienv):
    bad = _publish_start_with(ienv.admin, {">": [{"var": "timing.duration_minutes"}, 1]})
    assert bad.status_code == 400                 # the check-in knows only late_minutes
    v = Form.objects.get(type="custom").versions.order_by("-number").first()
    from apps.forms.rules import _known_fields

    assert "settings" in _known_fields(v) and "timing" not in _known_fields(v)
