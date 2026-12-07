"""A half-done inspection reaches Ops (beta #19): the phone's progress copies, Ops filling the gaps
on the draft, and Ops completing it for the expert."""
import pytest

from apps.bookings.models import BookingActivity, Inspection
from apps.media.tests.conftest import s3  # noqa: F401  (in-memory S3 for the selfie)

from .test_submissions import GOOD, ienv, started, submit  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def progress(client, b, inspection):
    return client.post(f"/api/v1/bookings/{b['id']}/progress", {"answers": {"inspection": inspection}},
                       format="json")


def test_a_copy_is_kept_replaced_by_the_next_and_cleared_by_the_submit(started):
    ienv, booking, _ = started
    r = progress(ienv.expert, booking, {"door": "ok", "odometer": 12})
    assert r.status_code == 200 and r.json() == {"kept": True}
    insp = Inspection.objects.get(status="draft")
    assert insp.answers["inspection"] == {"door": "ok", "odometer": 12} and insp.progress_at
    assert "start" in insp.answers                              # the check-in is kept
    progress(ienv.expert, booking, {"odometer": 30})           # replaces, never merges
    insp.refresh_from_db()
    assert insp.answers["inspection"] == {"odometer": 30} and insp.row_version == 2
    assert submit(ienv.expert, booking).status_code == 200
    insp.refresh_from_db()
    assert insp.progress_at is None and insp.answers["inspection"]["odometer"] == 45
    assert progress(ienv.expert, booking, {"odometer": 1}).json() == {"kept": False}


def test_a_copy_checks_values_but_allows_gaps(started):
    ienv, booking, _ = started
    r = progress(ienv.expert, booking, {"odometer": -3})
    assert r.status_code == 400 and r.json()["errors"] == {"odometer": "OUT_OF_RANGE"}
    r = progress(ienv.expert, booking, {"grade": 5})
    assert r.status_code == 403 and r.json()["keys"] == ["grade"]


def test_only_the_experts_own_draft_takes_a_copy(started, make_user, api_as):
    ienv, booking, _ = started
    from apps.accounts.models import Role
    other, _ = api_as(Role.EXPERT)
    assert progress(other, booking, {"odometer": 1}).status_code in (200, 404)
    assert Inspection.objects.get(status="draft").progress_at is None


def test_ops_fill_the_gaps_then_complete_it_for_the_expert(started):
    ienv, booking, _ = started
    progress(ienv.expert, booking, {"odometer": 12})
    insp = Inspection.objects.get(status="draft")
    url = f"/api/v1/inspections/{insp.id}"
    done = f"/api/v1/bookings/{booking['id']}/complete"
    r = ienv.ops.post(done)                                     # the door is still missing
    assert r.status_code == 400 and r.json()["errors"] == {"chassis_no": "required", "door": "required"}
    r = ienv.ops.patch(url, {"answers": {"inspection": {"door": "ok"}}, "row_version": 1},
                       format="json")                           # a gap left: still saved
    assert r.status_code == 200, r.json()
    ienv.ops.patch(url, {"answers": {"inspection": {"chassis_no": GOOD["inspection"]["chassis_no"]}},
                         "row_version": 2}, format="json")
    assert ienv.expert.post(done).status_code == 403
    r = ienv.ops.post(done)
    assert r.status_code == 200, r.json()
    assert r.json()["stage"] == "completed"
    insp.refresh_from_db()
    assert insp.status == "submitted" and insp.expert == ienv.expert_user and insp.progress_at is None
    assert BookingActivity.objects.filter(kind="completed_by_ops", actor=ienv.ops_user).exists()
    late = submit(ienv.expert, booking)                         # the phone that kept working
    assert late.status_code == 409 and late.json()["code"] == "ALREADY_SUBMITTED"
    assert ienv.ops.post(done).status_code == 409               # nothing in progress any more


def test_a_submitted_inspection_is_still_fully_checked_on_edit(started):
    ienv, booking, _ = started
    submit(ienv.expert, booking)
    insp = Inspection.objects.get(status="submitted")
    r = ienv.ops.patch(f"/api/v1/inspections/{insp.id}",
                       {"answers": {"inspection": {"door": None}}, "row_version": 0}, format="json")
    assert r.status_code == 400 and r.json()["errors"] == {"door": "required"}


def test_completing_needs_edit_rights_on_every_inspection(started):
    from unittest import mock
    ienv, booking, _ = started
    with mock.patch("apps.accounts.permissions.scope_for", return_value="own"):
        assert ienv.ops.post(f"/api/v1/bookings/{booking['id']}/complete").status_code == 403
