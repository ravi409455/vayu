"""Calculation questions on real inspections: worked out by the server on submit and on every
edit (a phone's value is never kept), across parts, after the booking's answers change, and
overwritten by Ops where the question allows it."""
import uuid

import pytest

from apps.bookings.models import BookingActivity, Inspection
from apps.forms.models import Form

from .conftest import create, custom_form
from .test_scoring import override
from .test_submissions import assign, publish_form, start

pytestmark = pytest.mark.django_db
CHASSIS = {"chassis_no": "MA3YPKCSKTJ273129"}
FEE = 'IF({booking.inspection_type} = "PDI", 400, 600) + IF({inspection.tshirt}, 50, 0) + ' \
      "{inspection.km} * 2"


def _field(admin, version_id, key, type, **config):
    sec = admin.get(f"/api/v1/form-versions/{version_id}").json()["pages"][0]["sections"][0]["id"]
    r = admin.post(f"/api/v1/sections/{sec}/fields", {"key": key, "label": key, "type": type,
                                                      "config": config}, format="json")
    assert r.status_code == 201, r.json()


@pytest.fixture
def cenv(env):
    admin = env.admin
    end = Form.objects.get(type="end").versions.get(status="draft").id       # the wrap-up
    _field(admin, end, "amount", "currency")
    _field(admin, end, "amount_twice", "calc", formula="{end.amount} * 2")
    publish_form(admin, Form.objects.get(type="end").id)
    form = custom_form(admin, "pdi", "PDI")
    v = form["draft_version"]["id"]
    _field(admin, v, "km", "number")
    _field(admin, v, "tshirt", "yes_no")
    _field(admin, v, "fee", "calc", formula=FEE, overwrite=True)
    _field(admin, v, "city_bonus", "calc", formula='IF({booking.city} = "delhi", 10, 0)')
    # another part's Calculation: the wrap-up is checked after the inspection
    _field(admin, v, "share", "calc", formula="{end.amount_twice} / 4")
    publish_form(admin, form["id"])
    return env


def submit(env, inspection, end=None):
    b = create(env.ops, booking_id="CA" + uuid.uuid4().hex[:6]).json()
    assign(env, b)
    assert start(env.expert, b).status_code == 200
    body = {"client_submission_uuid": str(uuid.uuid4()),
            "answers": {"inspection": {**CHASSIS, **inspection},
                        "end": {"taking_payment": False, **(end or {})}}}
    r = env.expert.post(f"/api/v1/bookings/{b['id']}/submit", body, format="json")
    assert r.status_code == 200, r.json()
    return b, Inspection.objects.get(booking_id=b["id"])


def stored(insp):
    insp.refresh_from_db()
    return insp.answers


def test_submit_keeps_the_servers_values_not_the_phones(cenv):
    _, insp = submit(cenv, {"km": 10, "tshirt": True, "fee": 1},
                     end={"amount": 1500, "amount_twice": 1})
    a = stored(insp)
    assert a["inspection"]["fee"] == 470 and a["inspection"]["city_bonus"] == 10
    assert a["end"]["amount_twice"] == 3000 and a["inspection"]["share"] == 750


def test_a_calculation_waits_for_every_answer_it_uses(cenv):
    _, insp = submit(cenv, {"tshirt": True})
    a = stored(insp)
    assert "fee" not in a["inspection"] and "share" not in a["inspection"]


def test_an_ops_edit_works_it_out_again(cenv):
    _, insp = submit(cenv, {"km": 10, "tshirt": False})
    r = cenv.ops.patch(f"/api/v1/inspections/{insp.id}", {
        "answers": {"inspection": {"km": 20}}, "row_version": insp.row_version}, format="json")
    assert r.status_code == 200, r.json()
    assert stored(insp)["inspection"]["fee"] == 440


def test_ops_overwrite_and_go_back_to_calculated(cenv):
    b, insp = submit(cenv, {"km": 10, "tshirt": True})
    r = override(cenv.ops, insp, {"calc": {"inspection": {"fee": 999}}})
    assert r.status_code == 200, r.json()
    assert stored(insp)["inspection"]["fee"] == 999
    assert insp.overrides["calc"] == {"inspection": {"fee": 999}}
    row = BookingActivity.objects.filter(booking_id=b["id"], kind="inspection_edited").last()
    assert row is not None and row.changes["inspection.fee"] == [470, 999]
    override(cenv.ops, insp, {"ratings": {}})                # other overrides keep it
    assert stored(insp)["inspection"]["fee"] == 999
    cenv.ops.patch(f"/api/v1/inspections/{insp.id}", {          # an edit keeps it too
        "answers": {"inspection": {"km": 30}}, "row_version": insp.row_version}, format="json")
    assert stored(insp)["inspection"]["fee"] == 999
    assert override(cenv.ops, insp, {"calc": {"inspection": {"fee": None}}}).status_code == 200
    assert stored(insp)["inspection"]["fee"] == 510 and insp.overrides.get("calc") is None


def test_the_same_overwrite_again_logs_nothing(cenv):
    b, insp = submit(cenv, {"km": 10, "tshirt": True})
    override(cenv.ops, insp, {"calc": {"inspection": {"fee": 470}}})     # what it already is
    assert not BookingActivity.objects.filter(booking_id=b["id"],
                                              kind="inspection_edited").exists()


@pytest.mark.parametrize("calc", [
    {"inspection": {"city_bonus": 5}},           # its overwrite setting is off
    {"inspection": {"km": 5}},                   # not a Calculation
    {"review": {"fee": 5}},                      # no such part here
    {"inspection": {"fee": 1.5}},                # more places than the question has
    {"inspection": {"fee": "a lot"}},
    {"inspection": 5},
    [],
])
def test_bad_overwrites_are_refused(cenv, calc):
    _, insp = submit(cenv, {"km": 10, "tshirt": True})
    r = override(cenv.ops, insp, {"calc": calc})
    assert r.status_code == 400 and r.json()["code"] == "INVALID_OVERRIDES"


def test_typing_over_needs_permission_to_edit_submissions(cenv):
    from apps.accounts.catalog import DEFAULTS

    _, insp = submit(cenv, {"km": 10, "tshirt": True})
    perms = {k: v for k, v in DEFAULTS["ops"].items() if k != "submissions.edit"}
    cenv.admin.put("/api/v1/roles/ops/permissions", {"permissions": perms}, format="json")
    r = override(cenv.ops, insp, {"calc": {"inspection": {"fee": 999}}})
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"
    assert override(cenv.ops, insp, {"overall": "good"}).status_code == 200   # ratings still


def test_typing_over_a_question_hidden_from_the_role_is_refused_and_not_shown(cenv):
    from apps.forms.models import Field

    _, insp = submit(cenv, {"km": 10, "tshirt": True})
    override(cenv.ops, insp, {"calc": {"inspection": {"fee": 999}}})
    from apps.forms import access

    Field.objects.filter(version=insp.form_version, key="fee").update(
        access={"ops": {"completed": "hidden", "submitted": "hidden"}})
    access._published_levels.cache_clear()       # a live version changed behind the cache
    r = override(cenv.ops, insp, {"calc": {"inspection": {"fee": 5}}})
    assert r.status_code == 403 and r.json()["code"] == "FIELD_ACCESS"
    shown = cenv.ops.get(f"/api/v1/inspections/{insp.id}").json()["overrides"]
    assert shown["calc"]["inspection"] == {}
    assert cenv.admin.get(f"/api/v1/inspections/{insp.id}").json()["overrides"]["calc"] == \
        {"inspection": {"fee": 999}}


def test_a_booking_change_works_its_inspections_out_again(cenv):
    from apps.forms.models import MasterList, MasterListItem

    MasterListItem.objects.create(list=MasterList.objects.get(key="city"), key="pune",
                                  label="Pune")
    b, insp = submit(cenv, {"km": 10, "tshirt": True})
    rv = cenv.admin.get(f"/api/v1/bookings/{b['id']}").json()["row_version"]
    r = cenv.admin.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"city": "pune"},
                                                         "row_version": rv}, format="json")
    assert r.status_code == 200, r.json()
    assert stored(insp)["inspection"]["city_bonus"] == 0
    assert insp.last_change["by"] == "system"            # open screens see the new value
    rv = r.json()["row_version"]
    r = cenv.admin.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"customer_name": "Ravi"},
                                                         "row_version": rv}, format="json")
    assert r.status_code == 200 and stored(insp)["inspection"]["city_bonus"] == 0  # unmoved


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_overrides_run_in_their_own_transaction(cenv):
    """As on the server, not inside a test's transaction: the row lock needs set_overrides to be
    atomic (a misplaced decorator once broke every ratings override)."""
    _, insp = submit(cenv, {"km": 10, "tshirt": True})
    assert override(cenv.ops, insp, {"ratings": {}}).status_code == 200
    assert override(cenv.ops, insp, {"calc": {"inspection": {"fee": 1}}}).status_code == 200
