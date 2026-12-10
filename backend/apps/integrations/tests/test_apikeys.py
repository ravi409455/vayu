import hashlib
import json

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, User
from apps.bookings.models import Booking
from apps.bookings.tests.conftest import answers, create
from apps.bookings.tests.test_submissions import GOOD, assign, start, submit
from apps.integrations import apikeys
from apps.integrations.models import ApiKey, Delivery

from .conftest import HOOK, make

pytestmark = pytest.mark.django_db
OPS = ["create", "read", "update", "delete"]
RU = ["read", "update"]                         # an inspection or the Review
ENTRY = ["create", "read", "update"]            # a form filled on its own
RW = {"forms": {"booking": ["create", "read", "update"]}}
ALL = RW


def new_key(env, scope=ALL, **over):
    r = env.admin.post("/api/v1/api-keys", {"name": "ERP", "scope": scope, **over}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def client(key):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Api-Key {key['key']}")
    return c


# ---------------------------------------------------------------- managing keys

def test_a_key_is_shown_once_stored_hashed_with_a_visible_prefix(env):
    k = new_key(env)
    assert k["key"].startswith(f"vk_{k['prefix']}_") and k["scope"] == RW
    row = ApiKey.objects.get()
    assert row.key_hash == hashlib.sha256(k["key"].encode()).hexdigest()
    assert k["key"] not in json.dumps(
        [env.admin.get("/api/v1/api-keys").json(), env.admin.get(f"/api/v1/api-keys/{k['id']}").json()])
    assert env.admin.get("/api/v1/api-keys").json()[0]["prefix"] == k["prefix"]


def test_only_admin_manages_keys_and_everything_is_audited(env):
    for c in (env.ops, env.expert):
        assert c.get("/api/v1/api-keys").status_code == 403
        assert c.post("/api/v1/api-keys", {}, format="json").status_code == 403
    k = new_key(env, {"forms": {"booking": ["delete"]}})
    env.admin.patch(f"/api/v1/api-keys/{k['id']}", {"name": "ERP2", "scope": {
        "forms": {"booking": ["read"]}, "users": ["read"]}}, format="json")
    env.admin.post(f"/api/v1/api-keys/{k['id']}/revoke")
    summaries = " | ".join(AuditLog.objects.filter(action__startswith="api_key.")
                           .values_list("summary", flat=True))
    assert "booking: read, delete" in summaries
    assert "Updated API key ERP2 (" in summaries and "booking: read; users: read" in summaries
    assert "Revoked" in summaries and k["key"] not in summaries


@pytest.mark.parametrize("scope", [None, {}, {"forms": {}}, {"forms": []}, {"x": 1},
                                   {"forms": {"ghost": ["read"]}}, {"forms": {"booking": []}},
                                   {"forms": {"booking": ["write"]}},
                                   {"forms": {"booking": "read"}},
                                   {"forms": {"booking": [1]}}, {"users": ["fly"]},
                                   {"users": "read"},
                                   # only what the form has an API for (nothing else grants
                                   # anything): the user list and Check-in are read only, an
                                   # inspection has no create or delete
                                   {"users": ["create"]}, {"forms": {"start": ["update"]}},
                                   {"forms": {"pdi": ["delete"]}}])
def test_bad_scopes_are_refused(env, scope):
    r = env.admin.post("/api/v1/api-keys", {"name": "x", "scope": scope}, format="json")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_SCOPE"


@pytest.mark.parametrize("body,code", [({"name": ""}, "INVALID_NAME"), ({"name": 5}, "INVALID_NAME")])
def test_bad_key_bodies_are_refused(env, body, code):
    r = env.admin.post("/api/v1/api-keys", {"name": "x", "scope": ALL, **body}, format="json")
    assert r.status_code == 400 and r.json()["code"] == code


def test_patch_validation_and_revoked_keys_are_frozen(env):
    k = new_key(env)
    url = f"/api/v1/api-keys/{k['id']}"
    assert env.admin.patch(url, {"name": ""}, format="json").status_code == 400
    # any write includes read; the operations come back in a fixed order
    assert env.admin.patch(url, {"scope": {"forms": {"booking": ["delete", "update"]},
                                           "users": ["read"]}}, format="json").json()["scope"] \
        == {"forms": {"booking": ["read", "update", "delete"]}, "users": ["read"]}
    # a rename alone keeps the permissions as they are
    renamed = env.admin.patch(url, {"name": " ERP 2 "}, format="json").json()
    assert (renamed["name"], renamed["scope"]) == \
        ("ERP 2", {"forms": {"booking": ["read", "update", "delete"]}, "users": ["read"]})
    env.admin.post(url + "/revoke")
    env.admin.post(url + "/revoke")                               # twice is harmless
    assert AuditLog.objects.filter(action="api_key.revoke").count() == 1
    assert env.admin.patch(url, {"name": "x"}, format="json").status_code == 409


# ---------------------------------------------------------------- authentication

def test_requests_need_a_valid_unrevoked_key(env, booking, logged):
    k = new_key(env)
    assert APIClient().get("/api/v1/ext/bookings").status_code in (401, 403)
    assert env.admin.get("/api/v1/ext/bookings").status_code == 403         # a session is not a key
    bad = APIClient()
    bad.credentials(HTTP_AUTHORIZATION="Api-Key vk_deadbeef_wrong")
    assert bad.get("/api/v1/ext/bookings").status_code == 401
    odd = APIClient()
    odd.credentials(HTTP_AUTHORIZATION="Api-Key short")
    assert odd.get("/api/v1/ext/bookings").status_code == 401
    wrong_secret = APIClient()
    wrong_secret.credentials(HTTP_AUTHORIZATION=f"Api-Key vk_{k['prefix']}_nope")
    assert wrong_secret.get("/api/v1/ext/bookings").status_code == 401
    via_header = APIClient()
    via_header.credentials(HTTP_X_API_KEY=k["key"])
    assert via_header.get("/api/v1/ext/bookings").status_code == 200
    refused = logged("api_key.refused")
    assert [r["key_prefix"] for r in refused] == ["unknown", "unknown", k["prefix"]]
    assert logged("api_key.used")[-1]["key_prefix"] == k["prefix"]
    assert k["key"] not in str(logged())                              # the prefix only
    assert client(k).get("/api/v1/ext/bookings").status_code == 200
    assert ApiKey.objects.get().last_used_at is not None
    env.admin.post(f"/api/v1/api-keys/{k['id']}/revoke")
    r = client(k).get("/api/v1/ext/bookings")                                # revoke is immediate
    assert r.status_code == 401
    assert logged("api_key.refused")[-1]["reason"] == "revoked"


def test_the_service_identity_cannot_sign_in_and_is_not_an_admin_for_last_admin_rules(env):
    u = apikeys.service_user()
    assert apikeys.service_user().pk == u.pk
    assert u.is_active is False and not u.has_usable_password()
    login = APIClient().post("/api/v1/auth/login", {"username": u.username, "password": "x",
                                                    "client": "web"}, format="json")
    assert login.status_code in (401, 403)
    assert User.objects.filter(role="admin", is_active=True).exclude(pk=u.pk).exists()


# ---------------------------------------------------------------- reading and writing

def test_lookup_by_internal_id_or_booking_id(env, booking):
    c = client(new_key(env))
    by_id = c.get(f"/api/v1/ext/bookings/{booking['id']}").json()
    by_ref = c.get("/api/v1/ext/bookings/sa37926").json()                   # case-insensitive
    assert by_id == by_ref and by_id["id"] == booking["id"] and by_id["booking_id"] == "SA37926"
    assert by_id["data"]["customer_name"] == "Asha" and by_id["stage"] == "draft"
    err = c.get("/api/v1/ext/bookings/ghost")
    assert err.status_code == 404 and err.json()["code"] == "NOT_FOUND"


def test_listing_filters_and_shows_every_field(env, booking):
    from apps.bookings.tests.conftest import custom_form, publish_draft

    publish_draft(env.admin, custom_form(env.admin, "ev")["id"])
    create(env.ops, booking_id="B2", city="delhi", inspection_type="ev")
    c = client(new_key(env, {"forms": {"booking": ["read"]}}))
    page = c.get("/api/v1/ext/bookings").json()
    assert page["count"] == 2
    assert all(r["data"]["customer_name"] for r in page["results"])       # no field lists
    assert c.get("/api/v1/ext/bookings?type=ev").json()["count"] == 1
    assert c.get("/api/v1/ext/bookings?stage=draft&city=delhi").json()["count"] == 2
    assert c.get("/api/v1/ext/bookings?search=b2").json()["count"] == 1
    assert c.get("/api/v1/ext/bookings?stage=cancelled").json()["count"] == 0


def test_a_key_without_the_booking_form_in_scope_sees_nothing(ienv, booking):
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
    for path in ("/api/v1/ext/bookings", f"/api/v1/ext/bookings/{booking['id']}"):
        r = c.get(path)
        # a form the key has nothing on is not named
        assert r.status_code == 403 and r.json() == {"code": "OUT_OF_SCOPE",
                                                     "detail": "This key may not use that form."}
    assert c.post("/api/v1/ext/bookings", {"answers": answers()}, format="json").status_code == 403


def test_create_update_with_field_keys(env):
    c = client(new_key(env))
    r = c.post("/api/v1/ext/bookings", {"answers": answers(booking_id="API1")}, format="json")
    assert r.status_code == 201 and r.json()["booking_id"] == "API1"
    assert AuditLog.objects.filter(action="api.booking.create").exists()
    r = c.patch("/api/v1/ext/bookings/API1", {"answers": {"customer_name": "Renamed"}},
                format="json")
    assert r.json()["data"]["customer_name"] == "Renamed"
    assert c.post("/api/v1/ext/bookings", {"answers": answers(booking_id="API1")},
                  format="json").json()["code"] == "DUPLICATE_BOOKING_ID"
    assert c.post("/api/v1/ext/bookings", {"answers": "x"}, format="json").status_code == 400
    assert c.post("/api/v1/ext/bookings", {"answers": {"city": "nowhere"}},
                  format="json").status_code == 400
    assert c.patch("/api/v1/ext/bookings/API1", {"answers": []}, format="json").status_code == 400


def test_each_operation_needs_its_own_permission(env, booking, logged):
    c = client(new_key(env, {"forms": {"booking": ["read"]}}))
    url = f"/api/v1/ext/bookings/{booking['id']}"
    assert c.get(url).status_code == 200
    r = c.patch(url, {"answers": {"customer_name": "Hacker"}}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"
    assert r.json()["detail"] == ("This key may not update the Booking form; an Admin can give it Update "
                                  "on it.")
    assert logged("api_key.refused")[-1]["op"] == "update"
    assert Booking.objects.get(pk=booking["id"]).customer_name == "Asha"        # nothing written
    assert c.post("/api/v1/ext/bookings", {"answers": answers()}, format="json").status_code == 403
    assert c.delete(url).status_code == 403
    w = client(new_key(env, {"forms": {"booking": ["update"]}}))       # update, no create
    assert w.patch(url, {"answers": {"customer_name": "Renamed"}}, format="json").status_code == 200
    assert w.post("/api/v1/ext/bookings", {"answers": answers()}, format="json").status_code == 403


def test_a_stale_row_version_is_a_409_and_actions_only_fields_are_refused(env, booking):
    c = client(new_key(env))
    url = f"/api/v1/ext/bookings/{booking['id']}"
    c.patch(url, {"answers": {"city": "delhi", "address": "Z"}}, format="json")
    stale = c.patch(url, {"answers": {"address": "Y"}, "row_version": 0}, format="json")
    assert stale.status_code == 409 and stale.json()["code"] == "STALE_BOOKING"
    current = c.get(url).json()["row_version"]
    assert c.patch(url, {"answers": {"address": "Y"}, "row_version": current},
                   format="json").status_code == 200
    assert c.patch(url, {"answers": {"assigned_expert": env.expert_user.id}},
                   format="json").json()["code"] == "USE_ACTION"


def test_delete_is_off_by_default_and_audited_when_granted(env, booking):
    off = client(new_key(env))
    r = off.delete(f"/api/v1/ext/bookings/{booking['id']}")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"
    assert Booking.objects.filter(pk=booking["id"]).exists()
    on = new_key(env, {"forms": {"booking": ["delete"]}})
    assert client(on).delete(f"/api/v1/ext/bookings/{booking['id']}").status_code == 204
    assert not Booking.objects.filter(pk=booking["id"]).exists()
    log = AuditLog.objects.filter(action="api.booking.delete").get()
    assert on["prefix"] in log.summary and log.actor.username == "api-key-service"
    assert client(on).delete("/api/v1/ext/bookings/ghost").status_code == 404


def test_delete_on_another_form_is_not_delete_on_bookings(ienv, booking):
    k = new_key(ienv, {"forms": {"pdi": RU}})
    assert client(k).delete(f"/api/v1/ext/bookings/{booking['id']}").status_code == 403


def test_bulk_patch_reports_per_item_failures(env, booking):
    create(env.ops, booking_id="B2")
    c = client(new_key(env, {"forms": {"booking": ["update"]}}))
    r = c.post("/api/v1/ext/bookings/bulk", {"items": [
        {"ref": "SA37926", "answers": {"address": "One"}},
        {"ref": "B2", "answers": {"assigned_expert": env.expert_user.id}},   # an action's field
        {"ref": "ghost", "answers": {"address": "x"}},               # unknown booking
        {"ref": "B2", "answers": {"city": "nowhere"}},               # invalid value
        {"ref": 7, "answers": {}},                                   # bad item
        "junk",
        {"ref": "B2", "answers": {"address": "Two"}}]}, format="json")
    out = r.json()
    assert r.status_code == 200 and out["failed"] == 5
    assert [x["ok"] for x in out["results"]] == [True, False, False, False, False, False, True]
    assert out["results"][1]["error"]["code"] == "USE_ACTION"
    assert out["results"][2]["error"]["code"] == "NOT_FOUND"
    assert out["results"][3]["error"]["code"] == "INVALID_ANSWERS"
    assert Booking.objects.get(booking_id="B2").answers["address"] == "Two"   # others went through
    assert Booking.objects.get(booking_id="SA37926").answers["address"] == "One"
    ro = client(new_key(env, {"forms": {"booking": ["read"]}}))
    # without Update the whole call is refused once (one refusal logged, not one per item)
    r = ro.post("/api/v1/ext/bookings/bulk", {"items": [{"ref": "B2", "answers": {
        "address": "Three"}}] * 3}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"


@pytest.mark.parametrize("items", [None, [], "x", [{"ref": "a"}] * 101])
def test_bulk_needs_between_1_and_100_items(env, items):
    c = client(new_key(env))
    assert c.post("/api/v1/ext/bookings/bulk", {"items": items}, format="json").status_code == 400


# ---------------------------------------------------------------- inspections through the API

def test_inspection_read_needs_read_and_a_write_needs_update(ienv, booking):
    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    ro = client(new_key(ienv, {"forms": {"booking": ["read"], "pdi": ["read"]}}))
    got = ro.get(f"/api/v1/ext/bookings/{booking['id']}/inspection").json()
    assert {"door": "ok", "odometer": 45}.items() <= got["data"].items()
    assert got["status"] == "submitted"
    out = ro.patch(f"/api/v1/ext/bookings/{booking['id']}/inspection",
                   {"answers": {"odometer": 99}}, format="json")
    assert out.status_code == 403 and out.json()["code"] == "OUT_OF_SCOPE"
    c = client(new_key(ienv, {"forms": {"pdi": ["update"]}}))
    r = c.patch(f"/api/v1/ext/bookings/{booking['id']}/inspection",
                {"answers": {"odometer": 99}}, format="json")
    assert r.status_code == 200 and r.json()["data"]["odometer"] == 99
    assert c.patch(f"/api/v1/ext/bookings/{booking['id']}/inspection", {"answers": 5},
                   format="json").status_code == 400
    cur = c.get(f"/api/v1/ext/bookings/{booking['id']}/inspection").json()["row_version"]
    assert c.patch(f"/api/v1/ext/bookings/{booking['id']}/inspection", {
        "answers": {"odometer": 100}, "row_version": cur - 1}, format="json").status_code == 409
    assert c.patch(f"/api/v1/ext/bookings/{booking['id']}/inspection", {
        "answers": {"odometer": 100}, "row_version": cur}, format="json").status_code == 200


def test_inspection_needs_the_form_in_scope_and_an_inspection(ienv, booking):
    c = client(new_key(ienv, {"forms": {"booking": OPS}}))
    assert c.get(f"/api/v1/ext/bookings/{booking['id']}/inspection").status_code == 403
    d = client(new_key(ienv, {"forms": {"pdi": ["read"]}}))
    r = d.get(f"/api/v1/ext/bookings/{booking['id']}/inspection")
    assert r.status_code == 404 and r.json()["code"] == "NO_INSPECTION"
    assert GOOD


# ---------------------------------------------------------------- API writes fire webhooks

def test_api_writes_and_bulk_updates_fire_webhooks(env, http, booking):
    from apps.integrations.tests.conftest import booking_form_id

    for event in ("booking.created", "booking.updated", "booking.deleted"):
        make(env, booking_form_id(), name=event, event=event)
    c = client(new_key(env, {"forms": {"booking": OPS}}))
    c.post("/api/v1/ext/bookings", {"answers": answers(booking_id="W1")}, format="json")
    c.patch("/api/v1/ext/bookings/W1", {"answers": {"address": "A1"}}, format="json")
    c.post("/api/v1/ext/bookings/bulk", {"items": [{"ref": "W1", "answers": {"address": "A2"}},
                                                    {"ref": "SA37926",
                                                     "answers": {"address": "A3"}}]},
           format="json")
    c.delete("/api/v1/ext/bookings/W1")
    got = [(json.loads(x.request.body)["event"], json.loads(x.request.body)["booking"]["booking_id"])
           for x in http.calls if x.request.url == HOOK]
    assert got == [("booking.created", "W1"), ("booking.updated", "W1"),
                   ("booking.updated", "W1"), ("booking.updated", "SA37926"),
                   ("booking.deleted", "W1")]
    assert Delivery.objects.count() == 5


# ---------------------------------------------------------------- API docs

def test_swagger_is_admin_only_and_describes_the_api(env):
    assert env.admin.get("/api/v1/docs").status_code == 200
    schema = env.admin.get("/api/v1/schema")
    assert schema.status_code == 200 and b"/api/v1/ext/bookings" in schema.content
    for c in (env.ops, env.expert):
        assert c.get("/api/v1/docs").status_code == 403
        assert c.get("/api/v1/schema").status_code == 403


def test_a_booking_type_without_an_active_form_cannot_be_reached_through_the_api(ienv, booking):
    from apps.forms.models import Form

    Form.objects.filter(type="custom").update(is_active=False)
    c = client(new_key(ienv, {"forms": {"booking": ["read"]}}))
    assert c.get(f"/api/v1/ext/bookings/{booking['id']}/inspection").status_code == 403


def test_an_inspection_patch_writes_only_to_the_inspection_that_counts(ienv, booking):
    """F-109: never a draft (the expert's submit would overwrite it), never a superseded one."""
    from apps.bookings.models import Inspection

    assign(ienv, booking)
    start(ienv.expert, booking)
    c = client(new_key(ienv, {"forms": {"pdi": ["update"]}}))
    draft = c.patch(f"/api/v1/ext/bookings/{booking['id']}/inspection",
                    {"answers": {"odometer": 7}}, format="json")
    assert draft.status_code == 409 and draft.json()["code"] == "NOT_SUBMITTED"
    submit(ienv.expert, booking)
    kept = Inspection.objects.get(booking_id=booking["id"])
    Inspection.objects.create(booking_id=booking["id"], expert=ienv.expert_user,
                              form_version=kept.form_version, status="superseded",
                              answers=kept.answers)                     # newer, but set aside
    r = c.patch(f"/api/v1/ext/bookings/{booking['id']}/inspection",
                {"answers": {"odometer": 99}}, format="json")
    assert r.status_code == 200 and r.json()["id"] == str(kept.id)
    assert Inspection.objects.get(pk=kept.pk).answers["inspection"]["odometer"] == 99
    got = c.get(f"/api/v1/ext/bookings/{booking['id']}/inspection").json()
    assert got["id"] == str(kept.id)                     # GET reads what PATCH writes


def test_inspection_get_reads_the_running_draft_and_nothing_during_a_conflict(ienv, booking):
    from apps.bookings.models import Booking

    assign(ienv, booking)
    s = start(ienv.expert, booking).json()
    c = client(new_key(ienv, {"forms": {"pdi": ["read"]}}))
    got = c.get(f"/api/v1/ext/bookings/{booking['id']}/inspection").json()
    assert got["id"] == s["inspection"]["id"] and got["status"] == "draft"
    Booking.objects.filter(pk=booking["id"]).update(conflict="TWO_EXPERTS")
    r = c.get(f"/api/v1/ext/bookings/{booking['id']}/inspection")
    assert r.status_code == 404 and r.json()["code"] == "NO_INSPECTION"


# ---------------------------------------------------------------- booking actions: Update on Booking

def test_booking_actions_need_update_on_bookings(env, booking, logged):
    from apps.core import events

    url = f"/api/v1/ext/bookings/{booking['id']}"
    ro = client(new_key(env, {"forms": {"booking": ["read"]}}))
    r = ro.post(f"{url}/assign", {"expert": env.expert_user.id}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"
    assert logged("api_key.refused")[-1]["op"] == "update"
    c = client(new_key(env, {"forms": {"booking": ["update"]}}))
    with events.capture() as seen:
        r = c.post(f"{url}/assign", {"expert": env.expert_user.id}, format="json")
    assert r.status_code == 200 and r.json()["stage"] == "assigned"
    assert "booking.updated" in [n for n, _ in seen]                    # webhooks fire as usual
    assert AuditLog.objects.filter(action="api.booking.assign").exists()
    r = c.post(f"{url}/reschedule", {"date": "2026-10-20", "time": "11:00",
                                     "reason": "customer_request"}, format="json")
    assert r.status_code == 200, r.json()
    assert c.post(f"{url}/change-type", {"inspection_type": "pdi"},
                  format="json").status_code == 200
    assert c.post(f"{url}/fly", {}, format="json").status_code == 404
    bad = c.post(f"{url}/assign", {"expert": 999999}, format="json")
    assert bad.status_code == 400 and bad.json()["code"] == "INVALID_EXPERT"   # the web's rules
    from unittest import mock

    with mock.patch("apps.bookings.services.active_item", return_value=True):
        assert c.post(f"{url}/cancel", {"reason": "x"}, format="json").status_code == 200
    assert Booking.objects.get(pk=booking["id"]).stage == "cancelled"


def test_create_may_choose_the_expert(env):
    body = {"answers": answers(booking_id="KX1", assigned_expert=env.expert_user.id)}
    r = client(new_key(env, {"forms": {"booking": ["create"]}})).post(
        "/api/v1/ext/bookings", body, format="json")
    assert r.status_code == 201 and r.json()["stage"] == "assigned"


def test_update_may_move_the_booking(env, booking):
    c = client(new_key(env, {"forms": {"booking": ["update"]}}))
    r = c.patch(f"/api/v1/ext/bookings/{booking['id']}", {"answers": {"inspection_time": "09:00"}},
                format="json")
    assert r.status_code == 200 and r.json()["data"]["inspection_time"] == "09:00"


# ---------------------------------------------------------------- forms switched off

def test_a_switched_off_form_can_be_kept_but_not_given(env, django_assert_max_num_queries):
    from apps.forms.models import Form, FormType

    Form.objects.create(key="old", type=FormType.ENTRY, name="Old form")
    k = new_key(env, {"forms": {"booking": ["read"], "old": ["read"]}})
    Form.objects.filter(key="old").update(is_active=False)
    url = f"/api/v1/api-keys/{k['id']}"
    # the key still has it: renaming, or changing another permission, still saves
    with django_assert_max_num_queries(12):     # the forms are read once, not one by one
        r = env.admin.patch(url, {"name": "ERP2", "scope": {"forms": {
            "booking": ["read", "update"], "old": ["read"]}}}, format="json")
    assert r.status_code == 200, r.json()
    # ...but not widened: it had Read only
    r = env.admin.patch(url, {"scope": {"forms": {"old": ["read", "update"]}}}, format="json")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_SCOPE"
    # a new key, or one that never had it, may not be given it
    r = env.admin.post("/api/v1/api-keys", {"name": "x", "scope": {"forms": {"old": ["read"]}}},
                       format="json")
    assert r.status_code == 400 and r.json()["detail"] == "The Old form form is switched off."


def test_the_user_list_refusal_is_logged_like_any_other(ienv, logged):
    c = client(new_key(ienv))
    assert c.get("/api/v1/ext/users").json()["code"] == "OUT_OF_SCOPE"
    assert logged("api_key.refused")[-1]["form"] == "users"


def test_the_review_is_refused_before_the_booking_is_looked_up(ienv):
    c = client(new_key(ienv))                             # no Review permission
    assert c.get("/api/v1/ext/bookings/NOPE/review").status_code == 403   # not 404

