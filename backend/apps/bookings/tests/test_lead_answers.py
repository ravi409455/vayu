"""The expert's Accept or Deny of a lead (docs/plan-booking-acknowledgement.md)."""
import uuid
from datetime import timedelta
from unittest import mock

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import Role
from apps.bookings.models import Booking, BookingActivity, LeadAnswer
from apps.bookings.tests.test_query_counts import _queries
from apps.bookings.tests.test_submissions import assign, ienv, start  # noqa: F401
from apps.core import events
from apps.media.models import MediaAsset
from apps.media.tests.conftest import initiate_body, put_parts, s3  # noqa: F401
from apps.notify import tasks
from apps.notify.models import Notification

from .conftest import create

pytestmark = [pytest.mark.django_db, pytest.mark.asks]

SLOT = {"slot_date": "2026-10-14", "slot_time": "15:30"}           # conftest.BASE's
M4A = b"\x00\x00\x00\x18ftypM4A \x00\x00\x02\x00M4A isommp42" + b"\x00" * 400


def answer(client, b, kind, **body):
    return client.post(f"/api/v1/bookings/{b['id']}/answer",
                       {"client_uuid": str(uuid.uuid4()), "answer": kind,
                        "answered_at": "2026-10-13T09:00:00+05:30", **SLOT, **body},
                       format="json")


def state(client, b):
    return client.get(f"/api/v1/bookings/{b['id']}").json()


@pytest.fixture
def lead(ienv, booking):
    assign(ienv, booking)
    return ienv, booking


def voice(env, b, settings, data=M4A):
    """The phone's voice note for a deny, uploaded first (as the outbox does)."""
    r = env.expert.post("/api/v1/media/initiate", initiate_body(
        b["id"], data, field_key="_deny_voice", kind="audio", content_type="audio/mp4"),
        format="json")
    assert r.status_code == 201, r.json()
    done = env.expert.post(f"/api/v1/media/{r.json()['id']}/complete",
                           {"parts": put_parts(r.json(), data, settings)}, format="json")
    assert done.status_code == 200, done.json()
    return r.json()["id"]


# ---------------------------------------------------------------- asking

def test_assigning_asks_the_expert_and_check_in_waits_for_his_accept(lead):
    env, b = lead
    assert state(env.ops, b)["answer"]["state"] == "needed"
    assert state(env.expert, b)["answer"]["why"] == "new"
    r = start(env.expert, b)
    assert r.status_code == 409 and r.json()["code"] == "NOT_ACCEPTED"
    r = answer(env.expert, b, "accept")
    assert r.status_code == 200, r.json()
    assert r.json()["answer"]["state"] == "accepted"
    assert start(env.expert, b).status_code == 200
    assert BookingActivity.objects.filter(booking_id=b["id"], kind="accepted").exists()


def test_a_booking_made_with_an_expert_asks_him_too(ienv):
    b = create(ienv.ops, booking_id="MADE1", assigned_expert=ienv.expert_user.id).json()
    assert b["stage"] == "assigned" and b["answer"]["state"] == "needed"


def test_a_lead_assigned_before_asking_existed_counts_as_accepted(lead):
    env, b = lead
    Booking.objects.filter(pk=b["id"]).update(asked_at=None)
    assert state(env.ops, b)["answer"] is None
    assert start(env.expert, b).status_code == 200


def test_a_new_time_asks_again_even_after_accept_other_edits_do_not(lead):
    env, b = lead
    answer(env.expert, b, "accept")
    row = Booking.objects.get(pk=b["id"]).row_version
    assert env.ops.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"address": "Aundh"},
                         "row_version": row}, format="json").status_code == 200
    assert state(env.ops, b)["answer"]["state"] == "accepted"
    row = Booking.objects.get(pk=b["id"]).row_version
    assert env.ops.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"inspection_time": "17:00"},
                         "row_version": row}, format="json").status_code == 200
    got = state(env.expert, b)["answer"]
    assert (got["state"], got["why"]) == ("needed", "time_changed")
    assert Notification.objects.filter(user=env.expert_user, kind="ask_again").exists()


def test_reschedule_asks_again(lead):
    env, b = lead
    answer(env.expert, b, "accept")
    with mock.patch("apps.bookings.services.active_item", return_value=True):
        assert env.ops.post(f"/api/v1/bookings/{b['id']}/reschedule",
                            {"date": "2026-10-16", "time": "10:00", "reason": "x"},
                            format="json").status_code == 200
    assert state(env.ops, b)["answer"]["why"] == "time_changed"


# ---------------------------------------------------------------- accept

def test_an_accept_for_an_old_time_is_refused(lead):
    env, b = lead
    r = answer(env.expert, b, "accept", slot_time="11:00")
    assert r.status_code == 409 and r.json()["code"] == "TIME_CHANGED"


def test_the_same_accept_twice_is_one_answer(lead):
    env, b = lead
    body = {"client_uuid": str(uuid.uuid4()), "answer": "accept", **SLOT}
    for _ in range(2):
        assert env.expert.post(f"/api/v1/bookings/{b['id']}/answer", body,
                               format="json").status_code == 200
    assert answer(env.expert, b, "accept").status_code == 200        # a double tap
    assert LeadAnswer.objects.filter(booking_id=b["id"]).count() == 1


def test_only_the_assigned_expert_answers(lead, api_as):
    env, b = lead
    other, _ = api_as(Role.EXPERT)
    assert answer(other, b, "accept").status_code == 404           # not his lead at all
    assert answer(env.expert, b, "maybe").json()["code"] == "INVALID"


def test_a_lead_moved_to_another_expert_says_so(ienv):
    env, day = ienv, timezone.localdate().isoformat()
    b = create(env.ops, booking_id="MOVE1", inspection_date=day).json()
    assign(env, b)
    assign(env, b, env.make_user(Role.EXPERT))
    r = answer(env.expert, b, "accept", slot_date=day)
    assert r.status_code == 409 and r.json()["code"] == "NOT_ASSIGNED"


def test_a_checked_in_lead_takes_no_answer_and_ids_are_not_reused(lead):
    env, b = lead
    first = str(uuid.uuid4())
    assert answer(env.expert, b, "accept", client_uuid=first).status_code == 200
    other = create(env.ops, booking_id="OTHER2").json()
    assign(env, other)
    r = answer(env.expert, other, "accept", client_uuid=first)
    assert r.status_code == 409 and r.json()["code"] == "UUID_CONFLICT"
    start(env.expert, b)
    r = answer(env.expert, b, "accept")
    assert r.status_code == 409 and r.json()["code"] == "INVALID_STAGE"


# ---------------------------------------------------------------- deny

def test_a_deny_sends_the_booking_back_to_unassigned_and_tells_ops(lead):
    env, b = lead
    with events.capture() as seen:
        r = answer(env.expert, b, "deny", reason="  Car is in Noida, too far for 11 am. ")
    assert r.status_code == 204
    got = state(env.ops, b)
    assert (got["stage"], got["assigned_expert"], got["answer"]) == ("draft", None, None)
    assert got["last_deny"]["reason"] == "Car is in Noida, too far for 11 am."
    assert got["last_deny"]["by"]["id"] == env.expert_user.id and got["last_deny"]["voice"] is None
    assert got["denials"][0]["expert"] == env.expert_user.id
    n = Notification.objects.get(user=env.ops_user, kind="problem")
    assert n.title.endswith("denied · SA37926") and n.body.startswith("Car is in Noida")
    # the reason stays on the timeline, never in an event an integration could send out
    updated = [p for name, p in seen if name == "booking.updated"]
    assert updated and all("reason" not in p["changes"] for p in updated)
    row = BookingActivity.objects.get(booking_id=b["id"], kind="denied")
    assert row.changes["reason"] == "Car is in Noida, too far for 11 am."
    # he isn't told his own lead moved away
    assert not Notification.objects.filter(user=env.expert_user, kind="unassigned").exists()


def test_a_deny_needs_a_reason_and_none_after_accept(lead):
    env, b = lead
    assert answer(env.expert, b, "deny", reason="  ").json()["code"] == "REASON_REQUIRED"
    assert answer(env.expert, b, "deny", reason="x" * 501).json()["code"] == "INVALID"
    answer(env.expert, b, "accept")
    r = answer(env.expert, b, "deny", reason="bike broke")
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_ACCEPTED"


def test_a_deny_for_an_old_time_is_still_taken_and_a_retry_changes_nothing(ienv):
    env, day = ienv, timezone.localdate().isoformat()
    b = create(env.ops, booking_id="RETRY1", inspection_date=day).json()
    assign(env, b)
    again = str(uuid.uuid4())
    for _ in range(2):          # the first answer got lost on the way back
        assert answer(env.expert, b, "deny", reason="no", slot_date=day, slot_time="09:00",
                      client_uuid=again).status_code == 204
    assert LeadAnswer.objects.filter(booking_id=b["id"]).count() == 1


def test_reassigning_asks_again_and_clears_the_deny_ops_saw(lead):
    env, b = lead
    answer(env.expert, b, "deny", reason="too far")
    assign(env, b)
    got = state(env.ops, b)
    assert got["last_deny"] is None and got["answer"]["state"] == "needed"
    assert start(env.expert, b).json()["code"] == "NOT_ACCEPTED"


def test_experts_never_see_who_denied(lead):
    env, b = lead
    assert "last_deny" not in state(env.expert, b) and "denials" not in state(env.expert, b)


# ---------------------------------------------------------------- voice note

def test_a_voice_note_deny_reaches_ops_with_its_length(lead, settings):
    env, b = lead
    vid = voice(env, b, settings)
    assert answer(env.expert, b, "deny", voice=vid, voice_seconds=14).status_code == 204
    got = state(env.ops, b)["last_deny"]
    assert got["voice"] == {"id": vid, "seconds": 14} and got["reason"] == ""
    assert Notification.objects.get(user=env.ops_user, kind="problem").body.startswith(
        "Voice note · 0:14")
    assert MediaAsset.objects.get(pk=vid).status == "verified"


@pytest.mark.parametrize("seconds", [0, 61, "14", None])
def test_a_voice_note_must_be_1_to_60_seconds(lead, settings, seconds):
    env, b = lead
    vid = voice(env, b, settings)
    r = answer(env.expert, b, "deny", voice=vid, voice_seconds=seconds)
    assert r.json()["code"] == "INVALID_VOICE"


def test_a_voice_note_must_be_this_experts_on_this_lead(lead, settings):
    env, b = lead
    other = create(env.ops, booking_id="OTHER1").json()
    assign(env, other)
    vid = voice(env, other, settings)
    r = answer(env.expert, b, "deny", voice=vid, voice_seconds=5)
    assert r.json()["code"] == "INVALID_VOICE"
    assert answer(env.expert, b, "deny", voice="nope", voice_seconds=5).json()["code"] == \
        "INVALID_VOICE"


def test_voice_notes_only_on_a_lead_still_waiting_and_only_audio(lead, settings):
    env, b = lead
    body = initiate_body(b["id"], M4A, field_key="_deny_voice", kind="photo",
                         content_type="image/jpeg")
    assert env.expert.post("/api/v1/media/initiate", body,
                           format="json").json()["code"] == "WRONG_KIND"
    answer(env.expert, b, "accept")
    start(env.expert, b)
    body = initiate_body(b["id"], M4A, field_key="_deny_voice", kind="audio",
                         content_type="audio/mp4")
    assert env.expert.post("/api/v1/media/initiate", body,
                           format="json").json()["code"] == "NOT_ASSIGNED"


def test_at_most_five_voice_notes_on_a_lead(lead, settings):
    env, b = lead
    for _ in range(5):
        voice(env, b, settings)
    body = initiate_body(b["id"], M4A, field_key="_deny_voice", kind="audio",
                         content_type="audio/mp4")
    assert env.expert.post("/api/v1/media/initiate", body,
                           format="json").json()["code"] == "TOO_MANY"


def test_a_voice_note_that_is_not_mp4_fails_its_check(lead, settings):
    env, b = lead
    vid = voice(env, b, settings, data=b"RIFF0000WAVEfmt " + b"\x00" * 400)
    assert MediaAsset.objects.get(pk=vid).status == "failed"


def test_voice_notes_go_after_90_days_and_the_deny_line_stays(lead, settings):
    from apps.media.tasks import purge_expired

    env, b = lead
    vid = voice(env, b, settings)
    answer(env.expert, b, "deny", voice=vid, voice_seconds=3)
    MediaAsset.objects.filter(pk=vid).update(created_at=timezone.now() - timedelta(days=91))
    purge_expired()
    assert MediaAsset.objects.get(pk=vid).status == "purged"
    assert BookingActivity.objects.filter(booking_id=b["id"], kind="denied").exists()


# ---------------------------------------------------------------- reminder and rollout

def _due_in(b, minutes):
    at = timezone.localtime() + timedelta(minutes=minutes)
    bk = Booking.objects.get(pk=b["id"])
    bk.inspection_date = at.date()
    bk.answers = {**bk.answers, "inspection_date": at.date().isoformat(),
                  "inspection_time": at.strftime("%H:%M")}
    bk.save()


def test_one_reminder_an_hour_before_the_slot_only_while_waiting(lead):
    env, b = lead
    _due_in(b, 90)
    assert tasks.answer_reminders() == 0                 # too early
    _due_in(b, 30)
    assert tasks.answer_reminders() == 1
    assert tasks.answer_reminders() == 0                 # once
    n = Notification.objects.get(user=env.expert_user, kind="answer_remind")
    assert n.title.startswith("Lead needs your answer · ")


def test_no_reminder_for_an_accepted_lead(lead):
    env, b = lead
    answer(env.expert, b, "accept")
    _due_in(b, 30)
    assert tasks.answer_reminders() == 0


def test_launch_asks_every_assigned_lead_not_started_once(lead):
    env, b = lead
    Booking.objects.filter(pk=b["id"]).update(asked_at=None, accepted_at=None)
    Notification.objects.all().delete()
    call_command("ask_open_leads")
    call_command("ask_open_leads")
    assert state(env.ops, b)["answer"]["state"] == "needed"
    assert Notification.objects.filter(user=env.expert_user, kind="assigned").count() == 1


def test_the_bookings_list_costs_the_same_queries_with_more_denies(ienv):
    def denied(n, prefix):
        for i in range(n):
            b = create(ienv.ops, booking_id=f"{prefix}{i}").json()
            assign(ienv, b)
            answer(ienv.expert, b, "deny", reason="too far")

    denied(2, "DA")
    few = _queries(ienv.ops, "/api/v1/bookings")
    denied(6, "DB")
    assert _queries(ienv.ops, "/api/v1/bookings") <= few
