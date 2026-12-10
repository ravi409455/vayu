"""Lookup questions (docs/plan-lookup-field.md) on the check-in: "Previous booking" lists the
expert's own earlier check-ins of the day; the server copies what the pick shows and refuses an
entry outside the rules, so nobody copies another expert's customer."""
import itertools

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.bookings.models import Inspection
from apps.forms import services as form_services
from apps.forms.models import Form
from apps.media.tests.conftest import s3  # noqa: F401  (in-memory S3 for the selfie)

from .conftest import create
from .test_review_fixes import _checkin
from .test_submissions import assign, ienv, start  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
MINUTE = itertools.count(1)
SHOW = ["booking.booking_id", "booking.customer_name"]
CONFIG = {"source": "start", "show": SHOW, "copy": ["booking.customer_name", "start.selfie"],
          "rules": [{"op": "same_person"}, {"op": "same_day"}, {"op": "before"}], "once": True}


def publish_start(admin, config=CONFIG):
    form = Form.objects.get(type="start")
    v = form.versions.get(status="draft").id
    sec = admin.get(f"/api/v1/form-versions/{v}").json()["pages"][0]["sections"][0]["id"]
    r = admin.post(f"/api/v1/sections/{sec}/fields", {
        "key": "previous_booking", "label": "Previous booking", "type": "lookup",
        "config": config}, format="json")
    if r.status_code != 201:
        return r
    rv = admin.get(f"/api/v1/form-versions/{v}").json()["row_version"]
    return admin.post(f"/api/v1/form-versions/{v}/publish", {"row_version": rv}, format="json")


def check_in(env, booking_id, client=None, user=None, **answers):
    b = create(env.ops, booking_id=booking_id).json()
    assign(env, b, user)
    who = type("Env", (), {"expert": client or env.expert})
    body = _checkin(who, b, env.settings)
    # each check-in a minute after the last, same day
    at = f"{timezone.localdate()}T09:{next(MINUTE):02d}:00+05:30"
    r = start(client or env.expert, b, start_answers={**body["start_answers"], "checkin_time": at,
                                                      **answers})
    return b, r



def insp(b):
    return Inspection.objects.get(booking_id=b["id"])


@pytest.fixture
def lenv(ienv, settings):
    assert publish_start(ienv.admin).status_code == 200
    ienv.settings = settings
    return ienv


def test_the_pick_copies_from_the_expert_s_own_earlier_check_in(lenv):
    first, _ = check_in(lenv, "LK001")
    second, r = check_in(lenv, "LK002", previous_booking={"id": first["id"],
                                                            "label": "typed", "copied": {"x": 1}})
    assert r.status_code == 200, r.json()
    held = insp(second).answers["start"]["previous_booking"]
    name = first["answers"]["customer_name"]
    # what the phone sent is not kept: the server reads it from the picked check-in
    # a photo question copies its photos' ids as they are now (owner: the ids, not new files)
    selfie = insp(first).answers["start"]["selfie"]
    assert held == {"id": first["id"], "label": f"LK001 · {name}",
                    "copied": {"booking": {"customer_name": name}, "start": {"selfie": selfie}}}


def test_another_expert_s_check_in_is_refused(lenv, api_as):
    other, other_user = api_as(Role.EXPERT)
    theirs, r = check_in(lenv, "LK010", client=other, user=other_user)
    assert r.status_code == 200, r.json()
    _, r = check_in(lenv, "LK011", previous_booking={"id": theirs["id"]})
    assert r.status_code == 400 and r.json()["errors"] == {"previous_booking": "INVALID_OPTION"}
    _, r = check_in(lenv, "LK012", previous_booking={"label": "no id"})
    assert r.json()["errors"] == {"previous_booking": "INVALID_TYPE"}


def test_ops_see_the_expert_s_list_and_once_is_left_to_rockwell(lenv):
    first, _ = check_in(lenv, "LK020")
    second, _ = check_in(lenv, "LK021", previous_booking={"id": first["id"]})
    # picked by LK021: the next check-in's list leaves it out, but a pick of it (two offline
    # check-ins) is not refused; rockwell's day check flags it
    third, r = check_in(lenv, "LK022", previous_booking={"id": first["id"]})
    assert r.status_code == 200, r.json()
    listed = lenv.ops.get(f"/api/v1/inspections/{insp(third).id}/lookup/start/previous_booking").json()
    assert [o["label"].split(" · ")[0] for o in listed] == ["LK021", "LK020"]  # its own pick too
    fourth, _ = check_in(lenv, "LK023")
    listed = lenv.ops.get(f"/api/v1/inspections/{insp(fourth).id}/lookup/start/previous_booking").json()
    assert [o["label"].split(" · ")[0] for o in listed] == ["LK022", "LK021"]   # LK020 taken
    assert lenv.expert.get(f"/api/v1/inspections/{insp(fourth).id}/lookup/start/previous_booking") \
        .status_code == 403                                 # experts build the list on the phone
    assert lenv.ops.get(f"/api/v1/inspections/{insp(fourth).id}/lookup/start/nope").status_code == 404


def test_a_bad_lookup_setup_is_refused(ienv):
    for bad in ({**CONFIG, "source": "review"}, {**CONFIG, "show": []},
                {**CONFIG, "show": ["review.approved"]}, {**CONFIG, "rules": [{"op": "near"}]},
                {**CONFIG, "rules": [{"op": "equals", "ref": "booking.city"}]},
                {**CONFIG, "order": "random"}):
        assert publish_start(ienv.admin, bad).status_code == 400, bad


def test_rules_and_formulas_read_what_the_pick_copied(ienv, settings):
    """Owner, 2026-12-09: the copied answers drive this form's logic, like its own answers."""
    name_is = {"==": [{"var": "start.previous_booking.copied.booking.customer_name"}, "Asha"]}
    assert publish_start(ienv.admin).status_code == 200
    ienv.settings = settings
    form = Form.objects.get(type="start")
    form_services.create_draft(ienv.admin_user, form)
    v = form.versions.get(status="draft").id
    sec = ienv.admin.get(f"/api/v1/form-versions/{v}").json()["pages"][0]["sections"][0]["id"]
    for body in ({"key": "why_asha", "label": "Why Asha?", "type": "short_text",
                  "show_if": name_is, "required": True},
                 {"key": "same_customer", "label": "Same customer", "type": "calc", "config": {
                     "formula": 'IF({start.previous_booking.copied.booking.customer_name} '
                                '= "Asha", 1, 0)'}}):
        r = ienv.admin.post(f"/api/v1/sections/{sec}/fields", body, format="json")
        assert r.status_code == 201, r.json()
    rv = ienv.admin.get(f"/api/v1/form-versions/{v}").json()["row_version"]
    r = ienv.admin.post(f"/api/v1/form-versions/{v}/publish", {"row_version": rv}, format="json")
    assert r.status_code == 200, r.json()
    first, _ = check_in(ienv, "LK030")                     # the test bookings' customer: Asha
    _, r = check_in(ienv, "LK031", previous_booking={"id": first["id"]})
    assert r.status_code == 400 and r.json()["errors"] == {"why_asha": "required"}   # shown
    second, r = check_in(ienv, "LK032", previous_booking={"id": first["id"]}, why_asha="Again")
    assert r.status_code == 200, r.json()
    assert insp(second).answers["start"]["same_customer"] == 1


def test_a_saved_pick_stays_as_picked_when_the_picked_booking_changes(lenv):
    """Review of PR 133 (H1): a pick is checked once; later saves keep it and its copies, even
    when the picked booking is released or its answers change."""
    from apps.bookings.models import Booking

    from .test_submissions import submit

    first, _ = check_in(lenv, "LK040")
    second, _ = check_in(lenv, "LK041", previous_booking={"id": first["id"]})
    held = insp(second).answers["start"]["previous_booking"]
    b = Booking.objects.get(pk=first["id"])
    Booking.objects.filter(pk=b.pk).update(answers={**b.answers, "customer_name": "Changed"})
    Inspection.objects.filter(booking_id=first["id"]).update(status="released")
    r = submit(lenv.expert, second)
    assert r.status_code == 200, r.json()
    assert insp(second).answers["start"]["previous_booking"] == held


def test_a_refused_pick_says_why(lenv):
    first, _ = check_in(lenv, "LK050")
    Inspection.objects.filter(booking_id=first["id"]).update(
        answers={"start": {"checkin_time": "2020-01-01T09:00:00+05:30"}})
    _, r = check_in(lenv, "LK051", previous_booking={"id": first["id"]})
    assert r.json()["messages"]["previous_booking"] == "Only one from the same day can be picked."
    _, r = check_in(lenv, "LK052", previous_booking={"id": "00000000-0000-0000-0000-000000000000"})
    assert "isn't in the list" in r.json()["messages"]["previous_booking"]


def test_a_lookup_is_asked_only_on_inspection_parts_and_shows_nothing_hidden(ienv):
    """Owner, 2026-12-09: only the check-in, inspection forms and the wrap-up (the phone lists
    from its own leads); a question hidden from experts is never shown or copied."""
    from apps.forms.models import Field

    form = Form.objects.get(type="booking")
    v = form.versions.filter(status="draft").first() \
        or form_services.create_draft(ienv.admin_user, form)
    sec = ienv.admin.get(f"/api/v1/form-versions/{v.id}").json()["pages"][0]["sections"][0]["id"]
    assert ienv.admin.post(f"/api/v1/sections/{sec}/fields", {
        "key": "earlier", "label": "Earlier", "type": "lookup", "config": CONFIG},
        format="json").status_code == 201
    v.refresh_from_db()
    r = ienv.admin.post(f"/api/v1/form-versions/{v.id}/publish", {"row_version": v.row_version},
                        format="json")
    assert r.status_code == 400 and "NOT_HERE" in str(r.json())
    Field.objects.filter(version__form=form, key="earlier").delete()
    Field.objects.filter(version__form=form, version__status="published",
                         key="customer_phone").update(access={"expert": {
        s: "hidden" for s in ("draft", "assigned", "in_progress", "submitted", "completed",
                              "cancelled")}})
    from apps.forms import access

    access._published_levels.cache_clear()
    r = publish_start(ienv.admin, {**CONFIG, "copy": ["booking.customer_phone"]})
    assert r.status_code == 400 and "booking.customer_phone" in str(r.json())


def test_a_check_in_lookup_never_copies_an_inspection_answer_hidden_from_experts(ienv):
    """Rows of a check-in Lookup carry the earlier booking's inspection too: an inspection
    question hidden from experts (on any inspection form) is refused there as well."""
    from apps.forms import access
    from apps.forms.models import Field

    key = Field.objects.filter(version__form__type="custom",
                               version__status="published").values_list("key", flat=True)[0]
    Field.objects.filter(version__form__type="custom", version__status="published",
                         key=key).update(access={"expert": {
        s: "hidden" for s in ("draft", "assigned", "in_progress", "submitted", "completed",
                              "cancelled")}})
    access._published_levels.cache_clear()
    r = publish_start(ienv.admin, {**CONFIG, "copy": [f"inspection.{key}"]})
    assert r.status_code == 400 and f"inspection.{key}" in str(r.json())


def test_a_lookup_experts_never_see_may_copy_what_is_hidden_from_them(ienv):
    """Both questions' access decides (owner, 2026-12-10): an Ops-only Lookup never reaches the
    expert's phone, so it may copy an answer hidden from experts."""
    from apps.forms import access
    from apps.forms.models import Field

    Field.objects.filter(version__form__type="booking", version__status="published",
                         key="customer_phone").update(access={"expert": {
        s: "hidden" for s in ("draft", "assigned", "in_progress", "submitted", "completed",
                              "cancelled")}})
    access._published_levels.cache_clear()
    form = Form.objects.get(type="start")
    v = form.versions.get(status="draft")
    sec = ienv.admin.get(f"/api/v1/form-versions/{v.id}").json()["pages"][0]["sections"][0]["id"]
    assert ienv.admin.post(f"/api/v1/sections/{sec}/fields", {
        "key": "previous_booking", "label": "Previous booking", "type": "lookup",
        "config": {**CONFIG, "copy": ["booking.customer_phone"]}},
        format="json").status_code == 201
    Field.objects.filter(version=v, key="previous_booking").update(access={"expert": {
        s: "hidden" for s in ("draft", "assigned", "in_progress", "submitted", "completed",
                              "cancelled")}})
    v.refresh_from_db()
    r = ienv.admin.post(f"/api/v1/form-versions/{v.id}/publish", {"row_version": v.row_version},
                        format="json")
    assert r.status_code == 200, r.json()


def test_an_answer_hidden_only_once_completed_is_still_refused(ienv):
    """A row is often a completed booking: hidden from experts there is hidden."""
    from apps.forms import access
    from apps.forms.models import Field

    Field.objects.filter(version__form__type="booking", version__status="published",
                         key="customer_phone").update(access={"expert": {"completed": "hidden"}})
    access._published_levels.cache_clear()
    r = publish_start(ienv.admin, {**CONFIG, "copy": ["booking.customer_phone"]})
    assert r.status_code == 400 and "booking.customer_phone" in str(r.json())
