"""The outside API's read-only part (docs/plan-expert-day-api.md): a form's submissions by date,
the last check-in of an expert's day after 9 PM, and the user list with home and travel rate."""
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from freezegun import freeze_time
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.bookings.models import Inspection
from apps.bookings.tests.conftest import create
from apps.bookings.tests.test_checkin_event import check_in, register, upload
from apps.bookings.tests.test_submissions import GOOD, _publish_with, assign, submit
from apps.forms.models import Form
from apps.media.tests.conftest import s3  # noqa: F401  (autouse: in-memory S3)

from .test_apikeys import OPS, client, new_key

pytestmark = pytest.mark.django_db
IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def renv(ienv):
    _publish_with(ienv.admin, "start")
    ienv.start = Form.objects.get(type="start")
    return ienv


def key_for(env, *forms, users=False):
    scope = {"forms": {f: ["read"] for f in forms}, **({"users": ["read"]} if users else {})}
    return client(new_key(env, scope))


def checked_in(env, b, settings, expert=None):
    """b checked in (selfie uploaded and verified) by env's expert, or by [expert]."""
    who = env
    if expert is not None:
        c = APIClient()
        c.force_authenticate(expert)
        who = SimpleNamespace(expert=c, ops=env.ops)
    assign(env, b, expert)
    init, data = register(who, b)
    upload(who, init, data, settings)
    return check_in(who, b, init["id"]), init["id"]


def at(insp, day, hour, minute=0):
    t = datetime(2026, 11, day, hour, minute, tzinfo=IST)
    Inspection.objects.filter(pk=insp.pk).update(checked_in_at=t)
    return t


def rows(c, form, day_from="2026-11-01", day_to="2026-11-30", **extra):
    r = c.get(f"/api/v1/ext/forms/{form.id}/submissions",
              {"from": day_from, "to": day_to, **extra})
    assert r.status_code == 200, r.json()
    return r.json()["results"]


# ---------------------------------------------------------------- the key's scope

def test_a_key_may_hold_the_check_in_form_and_the_user_list(renv):
    k = new_key(renv, {"forms": {renv.start.key: ["read"]}, "users": ["read"]})
    assert k["scope"] == {"forms": {renv.start.key: ["read"]}, "users": ["read"]}
    assert new_key(renv, {"forms": {}, "users": ["read"]})["scope"]["forms"] == {}      # users only
    for bad in ({"forms": {}, "users": False}, {"forms": {"booking": OPS}, "users": "yes"}):
        r = renv.admin.post("/api/v1/api-keys", {"name": "x", "scope": bad}, format="json")
        assert r.status_code == 400 and r.json()["code"] == "INVALID_SCOPE", bad


def test_forms_lists_only_what_the_key_may_read(renv):
    got = key_for(renv, renv.start.key).get("/api/v1/ext/forms").json()
    assert [f["type"] for f in got] == ["start"] and got[0]["id"] == renv.start.id


def test_out_of_scope_and_people(renv, booking):
    c = key_for(renv, "booking")
    assert c.get(f"/api/v1/ext/forms/{renv.start.id}/submissions",
                 {"from": "2026-11-01", "to": "2026-11-02"}).json()["code"] == "OUT_OF_SCOPE"
    assert c.get("/api/v1/ext/forms/999999/submissions").json()["code"] == "OUT_OF_SCOPE"
    assert c.get("/api/v1/ext/users").json()["code"] == "OUT_OF_SCOPE"
    for person in (renv.admin, renv.ops):        # a person's login never opens ext/
        assert person.get("/api/v1/ext/users").status_code in (401, 403)


@pytest.mark.parametrize("params", [{}, {"from": "2026-11-01"}, {"from": "x", "to": "y"},
                                    {"from": "2026-11-10", "to": "2026-11-09"},
                                    {"from": "2026-11-01", "to": "2026-12-02"}])
def test_the_date_range_is_checked(renv, params):
    r = key_for(renv, renv.start.key).get(f"/api/v1/ext/forms/{renv.start.id}/submissions",
                                          params)
    assert r.status_code == 400 and r.json()["code"] == "INVALID_RANGE"


def test_expert_must_be_an_id(renv):
    r = key_for(renv, renv.start.key).get(f"/api/v1/ext/forms/{renv.start.id}/submissions",
                                          {"from": "2026-11-01", "to": "2026-11-02",
                                           "expert": "bob"})
    assert r.json()["code"] == "INVALID_EXPERT"


# ---------------------------------------------------------------- check-in rows

def test_a_check_in_row(renv, booking, settings):
    insp, sid = checked_in(renv, booking, settings)
    t = at(insp, 20, 9, 30)
    [row] = rows(key_for(renv, renv.start.key), renv.start)
    assert row["booking"]["booking_id"] == "SA37926" and row["inspection"]["id"] == str(insp.id)
    assert row["expert"] == {"id": renv.expert_user.id, "name": renv.expert_user.shown_name}
    assert row["day"] == "2026-11-20"
    assert datetime.fromisoformat(row["checked_in_at"].replace("Z", "+00:00")) == t
    assert row["data"]["selfie"] == [sid]
    [link] = row["files"]["selfie"]
    assert sid in link
    assert row["unverified_time"] is False and row["client_time"] and row["server_time"]


def test_read_gives_every_field(renv, booking, settings):
    insp, _ = checked_in(renv, booking, settings)
    at(insp, 20, 9)
    c = client(new_key(renv, {"forms": {renv.start.key: ["read"]}}))
    [row] = rows(c, renv.start)
    assert "checkin_gps" in row["data"]                            # every field: no field lists


def test_the_date_filter_is_india_time(renv, booking, settings):
    insp, _ = checked_in(renv, booking, settings)
    at(insp, 21, 0, 15)                           # 00:15 IST on the 21st = 18:45 UTC on the 20th
    c = key_for(renv, renv.start.key)
    assert rows(c, renv.start, "2026-11-20", "2026-11-20") == []
    assert len(rows(c, renv.start, "2026-11-21", "2026-11-21")) == 1


def test_a_released_check_in_still_counts(renv, booking, settings):
    insp, _ = checked_in(renv, booking, settings)
    at(insp, 20, 9)
    assert renv.ops.post(f"/api/v1/bookings/{booking['id']}/force-release").status_code == 200
    [row] = rows(key_for(renv, renv.start.key), renv.start)
    assert row["inspection"]["status"] == "released"


def test_last_of_the_day_after_9_pm(renv, booking, settings):
    other = create(renv.ops, booking_id="SA2").json()
    first, _ = checked_in(renv, booking, settings)
    second, _ = checked_in(renv, other, settings)
    at(first, 20, 10)
    at(second, 20, 14)
    c = key_for(renv, renv.start.key)
    with freeze_time(datetime(2026, 11, 20, 20, 59, tzinfo=IST)):
        assert [r["last_of_day"] for r in rows(c, renv.start)] == [None, None]
    with freeze_time(datetime(2026, 11, 20, 21, 0, tzinfo=IST)):
        assert [r["last_of_day"] for r in rows(c, renv.start)] == [False, True]
        third = create(renv.ops, booking_id="SA3").json()
    late, _ = checked_in(renv, third, settings)
    at(late, 20, 21, 40)                          # a late job, or a phone that synced late
    with freeze_time(datetime(2026, 11, 22, 9, 0, tzinfo=IST)):
        assert [r["last_of_day"] for r in rows(c, renv.start)] == [False, False, True]
        # one expert's day is not another's, and a page holds only part of the day
        assert [r["last_of_day"] for r in rows(c, renv.start, page_size=1)] == [False]


def test_query_count_does_not_grow_with_rows(renv, booking, settings):
    c = key_for(renv, renv.start.key)
    insp, _ = checked_in(renv, booking, settings)
    at(insp, 20, 10)

    def count():
        with CaptureQueriesContext(connection) as q:
            rows(c, renv.start)
        return len(q)

    count()                                     # once: the key's service user is made
    one = count()
    for n in (2, 3):
        b = create(renv.ops, booking_id=f"SA{n}").json()
        more, _ = checked_in(renv, b, settings)
        at(more, 20, 10 + n)
    assert count() == one


# ---------------------------------------------------------------- other form types

def test_booking_inspection_and_wrap_up_rows(renv, booking, settings):
    _publish_with(renv.admin, "end")
    checked_in(renv, booking, settings)
    r = submit(renv.expert, booking, {**GOOD, "end": {"taking_payment": False}})
    assert r.status_code == 200, r.json()
    pdi, end = Form.objects.get(key="pdi"), Form.objects.get(type="end")
    c = key_for(renv, "booking", "pdi", end.key)
    today = datetime.now(IST).date().isoformat()
    [b] = rows(c, Form.objects.get(type="booking"), today, today)
    assert b["booking"]["booking_id"] == "SA37926" and b["data"]["customer_name"] == "Asha"
    assert b["expert"]["id"] == renv.expert_user.id
    [i] = rows(c, pdi, today, today, expert=renv.expert_user.id)
    assert i["inspection"]["status"] == "submitted" and i["data"]["odometer"] == 45
    assert i["submitted_at"] and i["form_version"] == Inspection.objects.get().form_version.number
    assert "last_of_day" not in i
    assert rows(c, pdi, today, today, expert=renv.ops_user.id) == []
    [w] = rows(c, end, today, today)
    assert w["data"] == {"taking_payment": False}
    assert rows(c, Form.objects.get(type="booking"), today, today, expert=renv.ops_user.id) == []


# ---------------------------------------------------------------- users

def test_the_user_list(renv):
    e = renv.expert_user
    User.objects.filter(pk=e.pk).update(home_lat="12.971600", home_lng="77.594600",
                                        travel_rate="4.50")
    gone = renv.make_user(Role.EXPERT)
    User.objects.filter(pk=gone.pk).update(is_active=False)
    c = key_for(renv, users=True)
    people = {u["id"]: u for u in c.get("/api/v1/ext/users").json()["results"]}
    assert people[e.id]["home"] == {"lat": 12.9716, "lng": 77.5946}
    assert people[e.id]["travel_rate"] == 4.5
    assert people[gone.id]["is_active"] is False and people[gone.id]["home"] is None
    assert "home" not in people[renv.ops_user.id]
    assert "api-key-service" not in {u["name"] for u in people.values()}
    experts = c.get("/api/v1/ext/users", {"role": "expert"}).json()["results"]
    assert {u["role"] for u in experts} == {"expert"}


def test_old_check_ins_get_their_time_from_the_booking(renv, booking, settings):
    import importlib

    from django.apps import apps

    first, _ = checked_in(renv, booking, settings)
    assert renv.ops.post(f"/api/v1/bookings/{booking['id']}/force-release").status_code == 200
    second, _ = checked_in(renv, booking, settings, renv.make_user(Role.EXPERT))
    Inspection.objects.update(checked_in_at=None)
    importlib.import_module("apps.bookings.migrations.0017_checked_in_at").fill(apps, None)
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.checked_in_at == first.created_at
    assert second.checked_in_at == second.booking.arrived_at != None  # noqa: E711


def test_checked_in_at_is_the_bookings_arrival_and_stays(renv, booking, settings):
    insp, _ = checked_in(renv, booking, settings)
    arrived = insp.booking.arrived_at
    assert insp.checked_in_at == arrived
    assert renv.ops.post(f"/api/v1/bookings/{booking['id']}/force-release").status_code == 200
    insp.refresh_from_db()
    assert insp.checked_in_at == arrived and insp.booking.arrived_at is None


# ---------------------------------------------------------------- Ops' Review

def test_a_key_given_the_review_reads_it_by_inspection_date(env):
    from apps.bookings.tests.test_review import ANSWERS, completed, save
    from apps.bookings.tests.test_scoring import publish_form

    review = Form.objects.get(type="review")
    publish_form(env.admin, review.id)
    b = completed(env)                                         # inspected 2026-10-14
    assert save(env.ops, b, {**ANSWERS, "approved": True}).status_code == 200
    c = key_for(env, review.key)
    [row] = rows(c, review, "2026-10-01", "2026-10-31")
    assert row["booking"]["booking_id"] == b["booking_id"] and row["form_version"] == 1
    assert row["data"]["approved"] is True and row["data"]["total_fee"] == 620
    assert row["expert"]["id"] == env.expert_user.id
    assert rows(c, review, "2026-10-01", "2026-10-31", expert=env.expert_user.id + 999) == []
    assert rows(c, review, "2026-11-01", "2026-11-30") == []
    # a key without the Review never reaches it
    other = key_for(env, Form.objects.get(type="booking").key)
    assert other.get(f"/api/v1/ext/forms/{review.id}/submissions",
                     {"from": "2026-10-01", "to": "2026-10-31"}).json()["code"] == "OUT_OF_SCOPE"


def test_an_entry_forms_submitted_entries_are_read_by_submit_day(renv):
    from django.utils import timezone

    from apps.entries import services as entries
    from apps.entries.tests.test_entries import FIELDS, _version
    from apps.forms.models import FormType

    form = Form.objects.create(key="service_history", type=FormType.ENTRY, name="Service history",
                               entry_prefix="SH")
    _version(form, 1, FIELDS)
    admin = User.objects.filter(role=Role.ADMIN).first()
    assert admin is not None
    done = entries.save(admin, form, None, {"customer_name": "Karan", "registration_no": "X",
                                            "amount": 999}, submit=True)
    entries.save(admin, form, None, {"customer_name": "draft"})        # drafts never leave
    day = timezone.localdate().isoformat()
    got = rows(key_for(renv, "service_history"), form, day, day)
    assert [r["entry"]["entry_id"] for r in got] == ["SH0001"]
    assert got[0]["entry"]["id"] == str(done.id) and got[0]["data"]["customer_name"] == "Karan"
    assert got[0]["filled_by"]["id"] == admin.id and got[0]["form_version"] == 1


# ---------------------------------------------------------------- one form's questions

def test_a_form_lists_its_questions_with_the_options(renv):
    pdi = Form.objects.get(pk=renv.form_id)
    c = client(new_key(renv, {"forms": {pdi.key: ["read", "update"], "booking": OPS}}))
    got = c.get(f"/api/v1/ext/forms/{pdi.id}").json()
    assert (got["key"], got["type"]) == (pdi.key, "custom") and got["version"] >= 1
    qs = {q["key"]: q for q in got["questions"]}
    assert {"door", "chassis_no"} <= set(qs)                      # every question
    assert qs["door"]["type"] == "single_choice" and qs["door"]["required"] is True
    assert [(o["key"], o["label"]) for o in qs["door"]["options"]][0] == ("ok", "Ok")
    assert "options" not in qs["chassis_no"]
    assert qs["door"]["writable"] is True
    booking = Form.objects.get(key="booking")
    city = next(q for q in c.get(f"/api/v1/ext/forms/{booking.id}").json()["questions"]
                if q["key"] == "city")
    assert {"key": "delhi", "label": "Delhi"} in city["options"]  # a list's live items


def test_a_form_out_of_the_keys_scope_is_refused(renv):
    c = key_for(renv, "booking")
    assert c.get(f"/api/v1/ext/forms/{renv.start.id}").json()["code"] == "OUT_OF_SCOPE"
    assert c.get("/api/v1/ext/forms/999999").json()["code"] == "OUT_OF_SCOPE"


def test_a_write_may_send_an_options_word(renv, booking):
    c = client(new_key(renv, {"forms": {"booking": ["read", "update"]}}))
    r = c.patch(f"/api/v1/ext/bookings/{booking['booking_id']}",
                {"answers": {"city": "DELHI"}}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["data"]["city"] == "delhi"
    r = c.patch(f"/api/v1/ext/bookings/{booking['booking_id']}",
                {"answers": {"city": "Atlantis"}}, format="json")
    assert r.status_code == 400


def test_a_forms_questions_take_a_few_queries_and_say_what_a_write_may_send(
        renv, django_assert_max_num_queries):
    booking = Form.objects.get(key="booking")
    c = key_for(renv, "booking")
    with django_assert_max_num_queries(12):
        got = c.get(f"/api/v1/ext/forms/{booking.id}").json()["questions"]
    kinds = {q["type"]: q["writable"] for q in got}
    assert kinds.get("master_list") is True
    assert all(w is False for t, w in kinds.items() if t in ("calc", "derived", "image"))
