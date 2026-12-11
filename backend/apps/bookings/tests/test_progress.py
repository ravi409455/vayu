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


def test_ops_take_it_over_fill_the_gaps_then_complete_it_for_the_expert(started):
    ienv, booking, _ = started
    progress(ienv.expert, booking, {"odometer": 12})
    insp = Inspection.objects.get(status="draft")
    url = f"/api/v1/inspections/{insp.id}"
    done = f"/api/v1/bookings/{booking['id']}/complete"
    take = f"/api/v1/bookings/{booking['id']}/take-over"
    # the expert may still be on it: nothing changes before a take-over
    r = ienv.ops.patch(url, {"answers": {"inspection": {"door": "ok"}}, "row_version": 1},
                       format="json")
    assert r.status_code == 409 and r.json()["code"] == "NOT_TAKEN_OVER"
    assert ienv.ops.post(done).json()["code"] == "NOT_TAKEN_OVER"
    assert ienv.expert.post(take).status_code == 403
    assert ienv.ops.post(take).status_code == 200
    assert ienv.ops.post(take).status_code == 200                # twice: nothing more
    insp.refresh_from_db()
    assert insp.taken_over_by == ienv.ops_user and insp.row_version == 2
    assert BookingActivity.objects.filter(kind="taken_over").count() == 1
    # the phone is cut off: its copies are no longer kept and its submit is refused
    assert progress(ienv.expert, booking, {"odometer": 99}).json() == {"kept": False}
    r = submit(ienv.expert, booking)
    assert r.status_code == 409 and r.json()["code"] == "TAKEN_OVER"
    sync = ienv.expert.get("/api/v1/sync/jobs").json()
    assert next(j for j in sync["jobs"] if j["id"] == booking["id"])["taken_over"] is True
    r = ienv.ops.post(done)                                     # the door is still missing
    assert r.status_code == 400 and r.json()["errors"] == {"chassis_no": "required", "door": "required"}
    r = ienv.ops.patch(url, {"answers": {"inspection": {"door": "ok"}}, "row_version": 2},
                       format="json")                           # a gap left: still saved
    assert r.status_code == 200, r.json()
    ienv.ops.patch(url, {"answers": {"inspection": {"chassis_no": GOOD["inspection"]["chassis_no"]}},
                         "row_version": 3}, format="json")
    assert ienv.expert.post(done).status_code == 403
    r = ienv.ops.post(done)
    assert r.status_code == 200, r.json()
    assert r.json()["stage"] == "completed"
    insp.refresh_from_db()
    assert insp.status == "submitted" and insp.expert == ienv.expert_user and insp.progress_at is None
    assert BookingActivity.objects.filter(kind="completed_by_ops", actor=ienv.ops_user).exists()
    assert ienv.ops.post(done).status_code == 409               # nothing in progress any more
    assert ienv.ops.post(take).status_code == 409


def test_a_submitted_inspection_is_still_fully_checked_on_edit(started):
    ienv, booking, _ = started
    submit(ienv.expert, booking)
    insp = Inspection.objects.get(status="submitted")
    r = ienv.ops.patch(f"/api/v1/inspections/{insp.id}",
                       {"answers": {"inspection": {"door": None}}, "row_version": 0}, format="json")
    assert r.status_code == 400 and r.json()["errors"] == {"door": "required"}


def test_a_take_over_by_mistake_is_given_back_or_ends_with_a_force_release(started):
    ienv, booking, _ = started
    progress(ienv.expert, booking, {"odometer": 12})
    take = f"/api/v1/bookings/{booking['id']}/take-over"
    back = f"/api/v1/bookings/{booking['id']}/give-back"
    ienv.ops.post(take)
    assert ienv.ops.post(back).status_code == 200
    assert ienv.ops.post(back).status_code == 200                # twice: nothing more
    assert BookingActivity.objects.filter(kind="given_back").count() == 1
    assert progress(ienv.expert, booking, {"odometer": 30}).json() == {"kept": True}   # the phone again
    sync = ienv.expert.get("/api/v1/sync/jobs").json()
    assert next(j for j in sync["jobs"] if j["id"] == booking["id"])["taken_over"] is False
    ienv.ops.post(take)
    assert ienv.ops.post(f"/api/v1/bookings/{booking['id']}/force-release").status_code == 200
    insp = Inspection.objects.get(status="released")
    assert insp.taken_over_at is None and insp.taken_over_by is None
    assert ienv.ops.post(back).status_code == 409                 # nothing in progress


def test_a_submit_refused_while_taken_over_goes_through_once_given_back(started):
    """Android review High 3 (2026-12-11): a submit sent while Ops have taken over is refused as
    TAKEN_OVER (not ALREADY_SUBMITTED, which the phone reads as "the server has it"), so the phone
    keeps it; after Give back the same request goes through."""
    ienv, booking, _ = started
    ienv.ops.post(f"/api/v1/bookings/{booking['id']}/take-over")
    body = {"client_submission_uuid": "6f1c0b1e-3c2a-4b6e-9a51-1d2e3f4a5b6c", "answers": GOOD}
    url = f"/api/v1/bookings/{booking['id']}/submit"
    r = ienv.expert.post(url, body, format="json")
    assert r.status_code == 409 and r.json()["code"] == "TAKEN_OVER"
    assert ienv.ops.post(f"/api/v1/bookings/{booking['id']}/give-back").status_code == 200
    r = ienv.expert.post(url, body, format="json")
    assert r.status_code == 200, r.json()
    assert Inspection.objects.get(booking_id=booking["id"], status="submitted")


def test_taking_over_needs_edit_rights_on_every_inspection(started):
    from unittest import mock
    ienv, booking, _ = started
    with mock.patch("apps.accounts.permissions.scope_for", return_value="own"):
        for act in ("take-over", "give-back", "complete"):
            assert ienv.ops.post(f"/api/v1/bookings/{booking['id']}/{act}").status_code == 403
