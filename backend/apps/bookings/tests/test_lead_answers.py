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

pytestmark = pytest.mark.django_db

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
    """A lead waiting for an expert on the new app: he has answered a lead before."""
    earlier = create(ienv.ops, booking_id="EARLIER").json()
    assign(ienv, earlier)
    assert answer(ienv.expert, earlier, "accept").status_code == 200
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


def test_an_expert_on_an_app_without_accept_checks_in_as_before(ienv, booking):
    """Until the forced update: he has never answered a lead, so his app has no button."""
    assign(ienv, booking)
    assert start(ienv.expert, booking).status_code == 200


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
    n = Notification.objects.get(user=env.expert_user, kind="ask_again")
    assert n.body == "SA37926 · Wed 14 Oct, 3:30 pm → Wed 14 Oct, 5:00 pm\nPDI · Maruti Victoris"
    # the timeline keeps the slot he accepted and that the new time asked him again
    assert BookingActivity.objects.get(booking_id=b["id"], kind="accepted").changes == {
        "slot": "2026-10-14 15:30"}
    assert BookingActivity.objects.filter(booking_id=b["id"], kind="edited")[0].changes[
        "asked_again"] is True


def test_reschedule_asks_again(lead):
    env, b = lead
    answer(env.expert, b, "accept")
    with mock.patch("apps.bookings.services.active_item", return_value=True):
        assert env.ops.post(f"/api/v1/bookings/{b['id']}/reschedule",
                            {"date": "2026-10-16", "time": "10:00", "reason": "x"},
                            format="json").status_code == 200
    assert state(env.ops, b)["answer"]["why"] == "time_changed"
    row = BookingActivity.objects.filter(booking_id=b["id"], kind="changed")[0]
    assert row.changes["asked_again"] is True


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
    assert r.status_code == 409 and r.json() == {
        "code": "NOT_ANSWERABLE", "detail": "You have checked in to this lead already."}


def test_a_cancelled_lead_takes_no_answer(lead):
    env, b = lead
    Booking.objects.filter(pk=b["id"]).update(stage="cancelled")
    assert answer(env.expert, b, "accept").json()["detail"] == "This lead was cancelled."


@pytest.mark.parametrize("slot", [{"slot_date": "14/10/2026"}, {"slot_time": "3:30 pm"},
                                  {"slot_date": ""}])
def test_the_slot_must_be_sent_as_the_phone_shows_it(lead, slot):
    env, b = lead
    assert answer(env.expert, b, "accept", **slot).json()["code"] == "INVALID"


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
    assert got["denials"] == [{"expert": env.expert_user.id, "at": got["last_deny"]["at"]}]
    n = Notification.objects.get(user=env.ops_user, kind="problem")
    assert n.title.endswith("denied · SA37926")
    assert n.body == "“Car is in Noida, too far for 11 am.”\nPDI · Maruti Victoris"
    # the reason stays on the timeline, never in an event an integration could send out
    updated = [p for name, p in seen if name == "booking.updated"]
    assert updated and all("reason" not in p["changes"] for p in updated)
    row = BookingActivity.objects.get(booking_id=b["id"], kind="denied")
    assert row.changes["reason"] == "Car is in Noida, too far for 11 am."
    # he isn't told his own lead moved away
    assert not Notification.objects.filter(user=env.expert_user, kind="unassigned").exists()


def test_a_deny_needs_a_reason_and_none_after_accept(lead):
    env, b = lead
    assert answer(env.expert, b, "deny", reason="  ").json()["code"] == "DENY_REASON_REQUIRED"
    assert answer(env.expert, b, "deny", reason="x" * 501).json()["code"] == "INVALID"
    answer(env.expert, b, "accept")
    r = answer(env.expert, b, "deny", reason="bike broke")
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_ACCEPTED"


def test_a_reason_must_be_text(lead):
    env, b = lead
    assert answer(env.expert, b, "deny", reason=["too", "far"]).json()["code"] == "INVALID"


def test_a_lead_given_before_answers_existed_cannot_be_denied_and_says_why(lead):
    env, b = lead
    Booking.objects.filter(pk=b["id"]).update(asked_at=None)
    r = answer(env.expert, b, "deny", reason="no")
    assert r.json()["detail"].startswith("This lead was given to you before answers")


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
    got = state(env.expert, b)
    assert got["last_deny"] is None and got["denials"] == []


def test_the_next_expert_never_reads_or_hears_the_last_ones_deny(lead, settings, api_as):
    env, b = lead
    day = timezone.localdate().isoformat()
    Booking.objects.filter(pk=b["id"]).update(inspection_date=day)    # his phone still lists it
    vid = voice(env, b, settings)
    answer(env.expert, b, "deny", reason="the customer was rude", voice=vid, voice_seconds=4)
    other, other_user = api_as(Role.EXPERT)
    assign(env, b, other_user)
    rows = other.get(f"/api/v1/bookings/{b['id']}/activity").json()
    assert not [r for r in rows if r["kind"] in ("denied", "accepted")]
    links = other.get(f"/api/v1/bookings/{b['id']}/media-links").json()["links"]
    assert vid not in links
    assert other.get(f"/api/v1/media/{vid}/url").status_code == 404
    assert env.ops.get(f"/api/v1/media/{vid}/url").status_code == 200          # Ops may play it
    # nor through the phone's "what changed" list
    since = (timezone.now() - timedelta(days=1)).isoformat()
    changes = other.get("/api/v1/sync/jobs", {"since": since}).json()["changes"]
    assert "rude" not in str(changes)


def test_a_booking_denied_by_voice_only_can_be_deleted(lead, settings):
    env, b = lead
    answer(env.expert, b, "deny", voice=voice(env, b, settings), voice_seconds=4)
    assert env.admin.delete(f"/api/v1/bookings/{b['id']}").status_code == 204
    assert not LeadAnswer.objects.filter(booking_id=b["id"]).exists()


def test_ops_hear_every_deny_even_a_second_one_soon_after(lead):
    env, b = lead
    answer(env.expert, b, "deny", reason="too far")
    assign(env, b)
    answer(env.expert, b, "deny", reason="still too far")
    assert Notification.objects.filter(user=env.ops_user, kind="problem").count() == 2


def test_a_deleted_bookings_timeline_forgets_the_deny_reason(lead):
    from apps.bookings import activity

    env, b = lead
    answer(env.expert, b, "deny", reason="Asha shouts")
    activity.forget_values(Booking.objects.get(pk=b["id"]))
    row = BookingActivity.objects.get(booking_id=b["id"], kind="denied")
    assert "reason" not in row.changes and row.changes["stage"] == ["assigned", "draft"]


# ---------------------------------------------------------------- voice note

def test_a_voice_note_deny_reaches_ops_with_its_length(lead, settings):
    env, b = lead
    vid = voice(env, b, settings)
    assert answer(env.expert, b, "deny", voice=vid, voice_seconds=14).status_code == 204
    got = state(env.ops, b)["last_deny"]
    assert got["voice"] == {"id": vid, "seconds": 14} and got["reason"] == ""
    assert Notification.objects.get(user=env.ops_user, kind="problem").body == \
        "Voice note · 0:14\nPDI · Maruti Victoris"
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
    r = env.ops.get(f"/api/v1/media/{vid}/url")
    assert r.status_code == 410 and r.json()["code"] == "VOICE_REMOVED"


# ---------------------------------------------------------------- reminder and rollout

def _due_in(b, minutes, asked_hours_ago=3):
    at = timezone.localtime() + timedelta(minutes=minutes)
    bk = Booking.objects.get(pk=b["id"])
    bk.inspection_date = at.date()
    bk.answers = {**bk.answers, "inspection_date": at.date().isoformat(),
                  "inspection_time": at.strftime("%H:%M")}
    if bk.asked_at is not None:
        bk.asked_at = timezone.now() - timedelta(hours=asked_hours_ago)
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
    assert n.body == "SA37926 · PDI · Maruti Victoris\nAccept or deny to check in."
    # the answer after it remembers he was reminded, and when he was asked
    assert answer(env.expert, b, "accept", slot_date=Booking.objects.get(pk=b["id"]).answers[
        "inspection_date"], slot_time=Booking.objects.get(pk=b["id"]).answers[
        "inspection_time"]).status_code == 200
    got = LeadAnswer.objects.filter(booking_id=b["id"])[0]
    assert got.reminded and got.asked_at is not None


def test_no_reminder_when_he_was_asked_inside_the_last_hour(lead):
    env, b = lead
    _due_in(b, 30, asked_hours_ago=0)
    assert tasks.answer_reminders() == 0


def test_no_reminder_for_an_accepted_lead(lead):
    env, b = lead
    answer(env.expert, b, "accept")
    _due_in(b, 30)
    assert tasks.answer_reminders() == 0


def test_launch_asks_every_assigned_lead_from_today_not_started_once(lead):
    from apps.accounts.models import AuditLog

    env, b = lead
    old = create(env.ops, booking_id="GONE1", inspection_date="2026-10-01").json()
    assign(env, old)
    Booking.objects.filter(pk=b["id"]).update(asked_at=None, accepted_at=None,
                                              inspection_date=timezone.localdate())
    Booking.objects.filter(pk=old["id"]).update(asked_at=None, accepted_at=None)
    Notification.objects.all().delete()
    call_command("ask_open_leads")
    call_command("ask_open_leads")
    assert state(env.ops, b)["answer"]["state"] == "needed"
    assert state(env.ops, old)["answer"] is None             # a day gone by: left alone
    assert Notification.objects.filter(user=env.expert_user, kind="assigned").count() == 1
    assert AuditLog.objects.filter(action="leads.ask_open").count() == 2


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


def test_code_playing_the_expert_accepts_only_a_lead_that_waits(lead):
    from apps.bookings import lead_answers

    env, b = lead
    bk = Booking.objects.get(pk=b["id"])
    lead_answers.accept_if_asked(env.expert_user, bk)
    lead_answers.accept_if_asked(env.expert_user, bk)        # already accepted: nothing more
    assert LeadAnswer.objects.filter(booking_id=b["id"]).count() == 1
    assert state(env.ops, b)["answer"]["state"] == "accepted"


# ---------------------------------------------------------------- review fixes

def test_a_check_in_made_before_ops_moved_the_time_is_taken(lead):
    """He accepted, checked in with no signal, then Ops moved the time: he is there."""
    env, b = lead
    answer(env.expert, b, "accept")
    row = Booking.objects.get(pk=b["id"]).row_version
    env.ops.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"inspection_time": "17:00"},
                  "row_version": row}, format="json")
    asked = Booking.objects.get(pk=b["id"]).asked_at
    assert asked is not None
    before = (asked - timedelta(minutes=5)).isoformat()
    assert start(env.expert, b, client_started_at=before).status_code == 200


def test_a_check_in_after_the_new_time_still_waits_for_the_accept(lead):
    env, b = lead
    answer(env.expert, b, "accept")
    row = Booking.objects.get(pk=b["id"]).row_version
    env.ops.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"inspection_time": "17:00"},
                  "row_version": row}, format="json")
    after = (timezone.now() + timedelta(minutes=1)).isoformat()
    assert start(env.expert, b, client_started_at=after).json()["code"] == "NOT_ACCEPTED"


def test_a_lead_never_accepted_is_not_taken_by_an_early_check_in(lead):
    env, b = lead
    asked = Booking.objects.get(pk=b["id"]).asked_at
    assert asked is not None
    before = (asked - timedelta(minutes=5)).isoformat()
    assert start(env.expert, b, client_started_at=before).json()["code"] == "NOT_ACCEPTED"


def test_rescheduling_to_the_same_time_does_not_ask_again(lead):
    env, b = lead
    answer(env.expert, b, "accept")
    with mock.patch("apps.bookings.services.active_item", return_value=True):
        assert env.ops.post(f"/api/v1/bookings/{b['id']}/reschedule",
                            {"date": SLOT["slot_date"], "time": SLOT["slot_time"], "reason": "x"},
                            format="json").status_code == 200
    assert state(env.ops, b)["answer"]["state"] == "accepted"
    assert not Notification.objects.filter(user=env.expert_user, kind="ask_again").exists()


def test_a_denys_request_id_sent_again_as_an_accept_is_refused(lead):
    env, b = lead
    again = str(uuid.uuid4())
    assert answer(env.expert, b, "deny", reason="no", client_uuid=again).status_code == 204
    assign(env, b)
    r = answer(env.expert, b, "accept", client_uuid=again)
    assert r.status_code == 409 and r.json()["code"] == "UUID_CONFLICT"


def test_a_deny_for_an_earlier_ask_is_refused_the_current_one_taken(lead):
    """He denied with no signal; meanwhile Ops gave it to him again."""
    env, b = lead
    earlier = Booking.objects.get(pk=b["id"]).asked_at
    assert earlier is not None
    assign(env, b, env.make_user(Role.EXPERT))
    assign(env, b)
    r = answer(env.expert, b, "deny", reason="no", asked_at=earlier.isoformat())
    assert r.status_code == 409 and r.json()["code"] == "ASKED_AGAIN"
    now = Booking.objects.get(pk=b["id"]).asked_at
    assert now is not None
    assert answer(env.expert, b, "deny", reason="no", asked_at=now.isoformat()).status_code == 204


def test_an_answer_time_is_never_before_he_was_asked(lead):
    env, b = lead
    answer(env.expert, b, "accept")             # the phone's clock says the day before
    row = LeadAnswer.objects.filter(booking_id=b["id"]).get()
    assert row.answered_at == row.asked_at


def test_ops_are_told_when_a_voice_note_is_still_arriving_or_arrived_damaged(lead, settings):
    env, b = lead
    vid = voice(env, b, settings)
    answer(env.expert, b, "deny", voice=vid, voice_seconds=5)
    MediaAsset.objects.filter(pk=vid).update(status="verifying")
    r = env.ops.get(f"/api/v1/media/{vid}/url")
    assert r.status_code == 409 and r.json()["code"] == "VOICE_NOT_READY"
    MediaAsset.objects.filter(pk=vid).update(status="failed")
    assert env.ops.get(f"/api/v1/media/{vid}/url").json()["code"] == "VOICE_FAILED"


def test_a_deny_follows_the_stage_table(lead):
    env, b = lead
    with mock.patch("apps.bookings.lead_answers.can_transition", return_value=False):
        r = answer(env.expert, b, "deny", reason="no")
    assert r.status_code == 409 and r.json()["code"] == "NOT_ANSWERABLE"
