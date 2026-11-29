"""Started late / finished too quickly, the timing settings, and who may see them."""
from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import AuditLog
from apps.bookings import timing
from apps.bookings.models import Booking

from .test_submissions import GOOD, assign, ienv, start, submit  # noqa: F401

pytestmark = pytest.mark.django_db
URL = "/api/v1/settings/timing"


def test_defaults_ops_reads_only_admin_changes_and_it_is_audited(env):
    r = env.ops.get(URL)
    assert r.status_code == 200
    assert r.json() == {"late_grace_minutes": 15, "min_minutes_default": 30,
                        "min_minutes_by_type": {"pdi": 30, "used_car": 45, "ev": 40}}
    new = {"late_grace_minutes": 10, "min_minutes_default": 20, "min_minutes_by_type": {"pdi": 25}}
    assert env.ops.put(URL, new, format="json").status_code == 403
    assert env.expert.get(URL).status_code == 403
    r = env.admin.put(URL, new, format="json")
    assert r.status_code == 200 and env.ops.get(URL).json() == new
    log = AuditLog.objects.get(action="settings.timing")
    assert '"late_grace_minutes": 15' in log.summary and '"late_grace_minutes": 10' in log.summary


def test_bad_values_are_refused(env):
    for bad in ({"late_grace_minutes": -1, "min_minutes_default": 30},
                {"late_grace_minutes": "15", "min_minutes_default": 30},
                {"late_grace_minutes": 15, "min_minutes_default": 30,
                 "min_minutes_by_type": {"pdi": 99999}}):
        assert env.admin.put(URL, bad, format="json").status_code == 400
    assert env.admin.get("/api/v1/settings/nope").status_code == 404


def _booking(env, **cols):
    b = Booking.objects.get(booking_id="SA37926")           # booked 2026-10-14 15:30, PDI
    for k, v in cols.items():
        setattr(b, k, v)
    b.save()
    return b


def test_late_is_from_the_check_in_and_quick_from_the_start_tap(booking):
    b = Booking.objects.get(pk=booking["id"])
    b.arrived_at = timezone.make_aware(datetime(2026, 10, 14, 15, 40))   # booked 15:30
    b.began_at = b.arrived_at + timedelta(minutes=30)                    # waited for the car
    b.ended_at = b.began_at + timedelta(minutes=25)
    timing.stamp_late(b)
    timing.stamp_duration(b)
    assert (b.late_minutes, b.duration_minutes) == (10, 25)
    assert timing.flags(b, timing.config())["wait_minutes"] == 30
    b.arrived_at = b.began_at = None                         # nothing reached the server
    timing.stamp_late(b)
    timing.stamp_duration(b)
    assert (b.late_minutes, b.duration_minutes) == (None, None)


def test_moment_trusts_the_phone_only_when_its_clock_was_checked():
    server = timezone.make_aware(datetime(2026, 10, 14, 16, 0))
    phone = server - timedelta(minutes=20)                   # sent later, when signal came back
    assert timing.moment(phone, server, False) == phone
    assert timing.moment(phone, server, True) == server      # unchecked clock: the server's
    assert timing.moment(None, server, False) == server      # older app: no time sent
    assert timing.moment(server + timedelta(hours=1), server, False) == server   # never future
    assert timing.moment(phone, server, False, after=server) == server  # never before the step



def test_flags_follow_the_limits_per_type(env, booking):
    b = _booking(env, late_minutes=16, duration_minutes=29)
    cfg = timing.config()
    f = timing.flags(b, cfg)
    assert f["late"] and f["quick"] and f["min_minutes"] == 30
    cfg["min_minutes_by_type"]["pdi"] = 20                  # a new limit re-flags at once
    cfg["late_grace_minutes"] = 20
    f = timing.flags(b, cfg)
    assert not f["late"] and not f["quick"]
    b.inspection_type = "tour"                               # no own number: the default
    assert timing.flags(b, cfg)["min_minutes"] == 30


def test_list_filters_and_the_flag_are_for_admin_and_ops_only(env, booking):
    _booking(env, late_minutes=40, duration_minutes=50)
    q = "/api/v1/bookings?timing="
    assert [b["booking_id"] for b in env.ops.get(q + "late").json()["results"]] == ["SA37926"]
    assert env.ops.get(q + "quick").json()["count"] == 0
    assert env.admin.get(q + "late&reviewed=0").json()["count"] == 1
    assert env.ops.get(q + "any").status_code == 400          # two different things: pick one
    row = env.ops.get(f"/api/v1/bookings/{booking['id']}").json()["timing"]
    assert row["late"] and row["late_minutes"] == 40 and not row["quick"]
    assign(env, booking)
    assert env.expert.get(q + "late").status_code == 403
    assert "timing" not in env.expert.get(f"/api/v1/bookings/{booking['id']}").json()


def test_late_and_quick_are_reviewed_apart(env, booking):
    _booking(env, late_minutes=40, duration_minutes=5)       # both: late start AND too quick
    env.ops_user.name = "Asha Agarwal"                       # people see the name, not the login
    env.ops_user.save(update_fields=["name"])
    url = f"/api/v1/bookings/{booking['id']}/timing-review"
    r = env.ops.post(url, {"flag": "late"}, format="json")
    t = r.json()["timing"]
    assert r.status_code == 200 and t["late_reviewed_by"] == "Asha Agarwal"
    assert t["quick_reviewed_at"] is None                    # the quick finish is still open
    assert env.ops.get("/api/v1/bookings?timing=late&reviewed=0").json()["count"] == 0
    assert env.ops.get("/api/v1/bookings?timing=quick&reviewed=0").json()["count"] == 1
    assert env.ops.post(url, {"flag": "quick"}, format="json").status_code == 200
    assert env.ops.get("/api/v1/bookings?timing=quick&reviewed=1").json()["count"] == 1
    assert env.ops.get("/api/v1/bookings?timing=quick&reviewed=2").status_code == 400
    kinds = [a["kind"] for a in env.ops.get(f"/api/v1/bookings/{booking['id']}/activity").json()]
    assert "late_reviewed" in kinds and "quick_reviewed" in kinds
    assert env.ops.post(url, {"flag": "both"}, format="json").status_code == 400
    assert env.expert.post(url, {"flag": "late"}, format="json").status_code == 403
    assign(env, booking)                                     # the expert's own timeline: no trace
    kinds = [a["kind"] for a in env.expert.get(f"/api/v1/bookings/{booking['id']}/activity").json()]
    assert "late_reviewed" not in kinds and "quick_reviewed" not in kinds


def test_start_and_submit_stamp_the_minutes(ienv, booking):
    assign(ienv, booking)
    assert start(ienv.expert, booking, client_started_at=timezone.now().isoformat()).status_code == 200
    b = Booking.objects.get(pk=booking["id"])
    assert b.late_minutes is not None and b.late_minutes > 15   # booked weeks ago
    assert submit(ienv.expert, booking, GOOD).status_code == 200
    b.refresh_from_db()
    assert b.duration_minutes == 0                           # submitted at once: too quick
    assert ienv.ops.get("/api/v1/bookings?timing=quick").json()["count"] == 1


def test_force_release_clears_the_late_flag_and_its_review(ienv, booking):
    assign(ienv, booking)
    assert start(ienv.expert, booking).status_code == 200
    url = f"/api/v1/bookings/{booking['id']}"
    assert ienv.ops.post(url + "/timing-review", {"flag": "late"}, format="json").status_code == 200
    assert ienv.ops.post(url + "/force-release").status_code == 200
    t = ienv.ops.get(url).json()["timing"]
    assert t["late_minutes"] is None and t["late_reviewed_at"] is None   # the next start is judged afresh


# ---------------------------------------------------------------- the "Start inspection" tap

def _made_yesterday(b):
    """Times before the booking existed are not believed: make it older than the test times."""
    Booking.objects.filter(pk=b["id"]).update(created_at=timezone.now() - timedelta(days=1))


def begin(client, b, **extra):
    return client.post(f"/api/v1/bookings/{b['id']}/begin", extra, format="json")


def _ids(env, stage):
    return [b["booking_id"] for b in env.ops.get(f"/api/v1/bookings?stage={stage}").json()["results"]]


def test_check_in_then_start_tap_then_wrap_up(ienv, booking, monkeypatch):
    from apps.core import events

    _made_yesterday(booking)
    sent: list[str] = []
    real = events.emit

    def emit(name, **kw):
        sent.append(name)
        real(name, **kw)

    monkeypatch.setattr(events, "emit", emit)
    assign(ienv, booking)
    now = timezone.now().replace(microsecond=0)
    arrived = now - timedelta(minutes=50)
    assert start(ienv.expert, booking, client_started_at=arrived.isoformat()).status_code == 200
    b = Booking.objects.get(pk=booking["id"])
    assert b.arrived_at == arrived and b.began_at is None    # checked in, not started
    assert "inspection.started" not in sent
    assert _ids(ienv, "checked_in") == ["SA37926"] and _ids(ienv, "in_progress") == []
    assert ienv.ops.get(f"/api/v1/bookings/{booking['id']}").json()["began_at"] is None
    began = now - timedelta(minutes=40)                      # waited 10 minutes for the car
    r = begin(ienv.expert, booking, client_began_at=began.isoformat())
    assert r.status_code == 200 and r.json()["booking"]["began_at"] is not None
    assert "inspection.started" in sent
    assert _ids(ienv, "checked_in") == [] and _ids(ienv, "in_progress") == ["SA37926"]
    # a repeat (the phone retried) changes nothing
    assert begin(ienv.expert, booking, client_began_at=now.isoformat()).status_code == 200
    b.refresh_from_db()
    assert b.began_at == began
    ended = now - timedelta(minutes=5)
    assert submit(ienv.expert, booking, GOOD, client_submitted_at=ended.isoformat()).status_code == 200
    b.refresh_from_db()
    assert (b.ended_at, b.duration_minutes) == (ended, 35)
    row = ienv.ops.get(f"/api/v1/bookings/{booking['id']}").json()
    assert row["began_at"] and row["arrived_at"]            # on the booking, once
    assert row["timing"]["wait_minutes"] == 10 and row["timing"]["ended_at"]
    assert "began_at" not in row["timing"]


def test_start_tap_is_refused_before_check_in_and_for_another_expert(ienv, booking):
    assign(ienv, booking)
    r = begin(ienv.expert, booking)
    assert r.status_code == 409 and r.json()["code"] == "NOT_CHECKED_IN"
    assert begin(ienv.ops, booking).status_code == 403       # experts only


def test_an_unchecked_phone_clock_uses_the_servers_time(ienv, booking):
    assign(ienv, booking)
    assert start(ienv.expert, booking, client_started_at=timezone.now().isoformat()).status_code == 200
    long_ago = (timezone.now() - timedelta(hours=3)).isoformat()
    assert begin(ienv.expert, booking, client_began_at=long_ago, unverified_time=True).status_code == 200
    b = Booking.objects.get(pk=booking["id"])
    assert b.began_at and timezone.now() - b.began_at < timedelta(minutes=1) and b.unverified_time


def test_no_start_tap_counts_from_the_check_in(ienv, booking):
    """An older app (or a tap that never arrived) still gets a duration: from the check-in."""
    assign(ienv, booking)
    assert start(ienv.expert, booking, client_started_at=timezone.now().isoformat()).status_code == 200
    assert submit(ienv.expert, booking, GOOD).status_code == 200
    b = Booking.objects.get(pk=booking["id"])
    assert b.began_at == b.arrived_at and b.duration_minutes == 0


def test_ops_correct_the_start_time_with_a_reason(ienv, booking):
    _made_yesterday(booking)
    assign(ienv, booking)
    now = timezone.now().replace(microsecond=0)
    start(ienv.expert, booking, client_started_at=(now - timedelta(minutes=60)).isoformat())
    begin(ienv.expert, booking, client_began_at=(now - timedelta(minutes=55)).isoformat())
    submit(ienv.expert, booking, GOOD, client_submitted_at=(now - timedelta(minutes=5)).isoformat())
    url = f"/api/v1/bookings/{booking['id']}/start-time"
    fixed = (now - timedelta(minutes=30)).isoformat()
    assert ienv.ops.post(url, {"began_at": fixed}, format="json").json()["code"] == "REASON_REQUIRED"
    early = (now - timedelta(minutes=90)).isoformat()                       # before check-in
    r = ienv.ops.post(url, {"began_at": early, "reason": "x"}, format="json")
    assert r.json()["code"] == "OUT_OF_RANGE"
    assert ienv.expert.post(url, {"began_at": fixed, "reason": "x"}, format="json").status_code == 403
    r = ienv.ops.post(url, {"began_at": fixed, "reason": "Tapped before the customer came"},
                      format="json")
    assert r.status_code == 200 and r.json()["timing"]["duration_minutes"] == 25
    row = next(a for a in ienv.ops.get(f"/api/v1/bookings/{booking['id']}/activity").json()
               if a["kind"] == "start_corrected")
    assert row["changes"]["reason"] == "Tapped before the customer came"
    assert row["by"]["id"] == ienv.ops_user.pk and row["by"]["role"] == "ops"   # who corrected it
    log = AuditLog.objects.get(action="booking.start_corrected")
    assert log.actor == ienv.ops_user and "Tapped before the customer came" in log.summary
    kinds = [a["kind"] for a in ienv.expert.get(f"/api/v1/bookings/{booking['id']}/activity").json()]
    assert "start_corrected" not in kinds                    # Ops' business, like the reviews


def test_old_bookings_get_their_three_times(booking):
    """Migration 0016: a booking finished before the Start tap gets arrival = start = the old Start,
    and a finish its minutes later (never "not yet" next to "took 1 h 15 min")."""
    from importlib import import_module

    from django.apps import apps

    started = timezone.make_aware(datetime(2026, 10, 14, 9, 0))
    Booking.objects.filter(pk=booking["id"]).update(started_at=started, duration_minutes=75)
    import_module("apps.bookings.migrations.0016_start_tap").backfill(apps, None)
    b = Booking.objects.get(pk=booking["id"])
    assert (b.arrived_at, b.began_at, b.ended_at) == (started, started, started + timedelta(minutes=75))


def test_dashboard_by_stage_counts_checked_in_apart(ienv, booking):
    from apps.bookings.dashboards import STAGE_LABELS, volume_rows

    assign(ienv, booking)
    start(ienv.expert, booking, client_started_at=timezone.now().isoformat())
    assert [r["key"] for r in volume_rows("day", "stage", None, None)] == ["checked_in"]
    assert STAGE_LABELS["checked_in"] == "Checked in"
    begin(ienv.expert, booking)
    assert [r["key"] for r in volume_rows("day", "stage", None, None)] == ["in_progress"]


def test_a_cancelled_or_unstarted_lead_cannot_take_the_start_tap(ienv, booking):
    assign(ienv, booking)
    assert begin(ienv.expert, booking).json()["code"] == "NOT_CHECKED_IN"
    r = ienv.ops.post(f"/api/v1/bookings/{booking['id']}/start-time", {"began_at": "x", "reason": "y"},
                      format="json")
    assert r.json()["code"] == "INVALID"                    # not a date-time: refused, never a 500


def test_a_start_time_cannot_be_corrected_before_the_inspection_began(ienv, booking):
    _made_yesterday(booking)
    assign(ienv, booking)
    assert start(ienv.expert, booking).status_code == 200            # checked in, no tap yet
    r = ienv.ops.post(f"/api/v1/bookings/{booking['id']}/start-time",
                      {"began_at": timezone.now().isoformat(), "reason": "x"}, format="json")
    assert r.status_code == 409 and r.json()["code"] == "NOT_STARTED"


def test_the_start_tap_needs_the_experts_open_inspection(ienv, booking):
    from apps.bookings.models import Inspection

    _made_yesterday(booking)
    assign(ienv, booking)
    assert start(ienv.expert, booking).status_code == 200
    Inspection.objects.filter(booking_id=booking["id"]).update(status="released")  # taken away
    r = begin(ienv.expert, booking)
    assert r.status_code == 409 and r.json()["code"] == "NOT_ASSIGNED"
