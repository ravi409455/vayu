"""GET / PATCH ext/bookings/{ref}/review: an API key with Read on the Review reads Ops' Review,
with Update writes it (rockwell: the conveyance km from the check-ins, and Approved? before an expert's day
goes to Slack)."""
import pytest

from apps.accounts.models import User
from apps.bookings.models import BookingActivity
from apps.bookings.tests.test_scoring import publish_form
from apps.bookings.tests.test_submissions import assign, start
from apps.forms.models import Form

from .test_apikeys import OPS, client, new_key

pytestmark = pytest.mark.django_db
KM = {"from_where": "Home", "km_to_here": 6, "km_back_home": 8}
ROCKWELL = {"forms": {"review": ["read", "update"]}}


@pytest.fixture
def renv(ienv, booking):
    publish_form(ienv.admin, Form.objects.get(type="review").id)
    User.objects.filter(pk=ienv.expert_user.pk).update(travel_rate=4)
    ienv.b, ienv.key = booking, client(new_key(ienv, ROCKWELL))
    return ienv


def url(ref="SA37926"):
    return f"/api/v1/ext/bookings/{ref}/review"


def test_the_key_writes_the_km_once_the_expert_checked_in_and_reads_approved(renv):
    assert renv.key.get(url()).json() == {"open": False, "row_version": 0, "data": {}}
    r = renv.key.patch(url(), {"answers": KM}, format="json")
    assert r.status_code == 409 and r.json()["code"] == "REVIEW_NOT_OPEN"
    assign(renv, renv.b)
    start(renv.expert, renv.b)
    r = renv.key.patch(url(), {"answers": KM}, format="json")
    assert r.status_code == 200, r.json()
    assert KM.items() <= r.json()["data"].items() and r.json()["open"] is True
    assert BookingActivity.objects.filter(kind="review_edited").exists()
    # Ops' first save confirms the Adjustment's 0: the conveyance is (6 + 8) × ₹4
    ops = f"/api/v1/bookings/{renv.b['id']}/review"
    rv = renv.ops.get(ops).json()["row_version"]
    body = renv.ops.patch(ops, {"answers": {"adjustment": 0, "outcome": "completed",
                                            "approved": True},
                                "row_version": rv}, format="json").json()
    assert body["answers"]["conveyance"] == 56
    got = renv.key.get(url()).json()["data"]
    assert {**KM, "approved": True}.items() <= got.items() and got["conveyance"] == 56
    # every run of rockwell overwrites the km; the Review is worked out again
    r = renv.key.patch(url(), {"answers": {"km_back_home": 0}}, format="json")
    assert r.status_code == 200
    assert renv.ops.get(ops).json()["answers"]["conveyance"] == 24


def test_what_the_key_may_not_do(renv):
    assign(renv, renv.b)
    start(renv.expert, renv.b)
    ro = client(new_key(renv, {"forms": {"review": ["read"]}}))
    assert ro.get(url()).status_code == 200
    r = ro.patch(url(), {"answers": {"km_to_here": 5}}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"
    r = renv.key.patch(url(), {"answers": "km"}, format="json")
    assert r.status_code == 400
    other = client(new_key(renv, {"forms": {"pdi": OPS}}))
    assert other.get(url()).json()["code"] == "OUT_OF_SCOPE"
    r = renv.key.patch(url(), {"answers": {"km_to_here": "far"}}, format="json")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_ANSWERS"
    assert renv.key.get(url("NOPE")).status_code == 404


def test_without_row_version_the_key_writes_the_latest_with_one_it_is_checked(renv):
    """rockwell works an expert's day out at each check-in, so two runs can overlap: without a
    row_version each write goes onto the latest Review (read under its lock), never a 409."""
    assign(renv, renv.b)
    start(renv.expert, renv.b)
    first = renv.key.patch(url(), {"answers": KM}, format="json").json()["row_version"]
    assert renv.key.patch(url(), {"answers": {"km_to_here": 7}}, format="json").status_code == 200
    r = renv.key.patch(url(), {"answers": {"km_to_here": 9}, "row_version": first}, format="json")
    assert r.status_code == 409 and r.json()["code"] == "STALE_REVIEW"
    # the Review tab always sends one: null is refused, not taken as "the latest"
    ops = f"/api/v1/bookings/{renv.b['id']}/review"
    r = renv.ops.patch(ops, {"answers": {"adjustment": 0}, "row_version": None}, format="json")
    assert r.status_code == 400
