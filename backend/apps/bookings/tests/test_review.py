"""Ops' Review of a completed booking: a system form Admin builds, answered by people with Fill
review, worked out with Calculations over every part, never seen by experts."""
import uuid

import pytest

from apps.bookings.models import Booking, BookingActivity, BookingReview
from apps.forms.models import Field, Form, FormVersion

from .conftest import create
from .test_scoring import publish_form
from .test_submissions import assign, start

pytestmark = pytest.mark.django_db
CHASSIS = {"chassis_no": "MA3YPKCSKTJ273129"}
ANSWERS = {"tshirt": True, "on_time": True, "google_review": False, "conveyance": 120}


def _review_draft() -> int:
    return Form.objects.get(type="review").versions.get(status="draft").id


def _field(admin, version_id, key, type, **config):
    sec = admin.get(f"/api/v1/form-versions/{version_id}").json()["pages"][0]["sections"][0]["id"]
    r = admin.post(f"/api/v1/sections/{sec}/fields", {"key": key, "label": key, "type": type,
                                                      "config": config}, format="json")
    assert r.status_code == 201, r.json()


@pytest.fixture
def renv(env):
    """A published Review form (its starter questions) and a completed booking."""
    publish_form(env.admin, Form.objects.get(type="review").id)
    env.b = completed(env)
    return env


def completed(env, **inspection):
    b = create(env.ops, booking_id="RV" + uuid.uuid4().hex[:6]).json()
    assign(env, b)
    assert start(env.expert, b).status_code == 200
    body = {"client_submission_uuid": str(uuid.uuid4()),
            "answers": {"inspection": {**CHASSIS, **inspection}}}
    assert env.expert.post(f"/api/v1/bookings/{b['id']}/submit", body,
                           format="json").status_code == 200
    Booking.objects.filter(pk=b["id"]).update(stage="completed")
    return b


def url(b):
    return f"/api/v1/bookings/{b['id']}/review"


def save(client, b, answers, row_version=None, **extra):
    rv = client.get(url(b)).json()["row_version"] if row_version is None else row_version
    return client.patch(url(b), {"answers": answers, "row_version": rv, **extra}, format="json")


def test_the_review_form_is_a_system_form_with_the_pay_questions():
    form = Form.objects.get(type="review")
    keys = list(Field.objects.filter(version__form=form).values_list("key", flat=True))
    assert keys == ["tshirt", "checkin_selfie", "on_time", "google_review", "delay_shown",
                    "delay_amount_shown", "delay_mode_shown", "delay_screenshot_shown",
                    "payment_mode_shown", "payment_amount_shown", "payment_screenshot_shown",
                    "payment_ok", "conveyance", "total_fee", "approved"]
    fee = Field.objects.get(version__form=form, key="total_fee")
    assert fee.type == "calc" and fee.config["ast"]                      # read, as when saved


def test_ops_fill_it_and_the_fee_is_worked_out(renv):
    r = save(renv.ops, renv.b, ANSWERS)
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["open"] is True and body["answers"]["total_fee"] == 220      # 50 + 50 + 0 + 120
    assert body["last"]["by"] == renv.ops_user.name and body["last"]["at"]
    row = BookingActivity.objects.get(kind="review_edited")
    assert row.changes["review.total_fee"] == [None, 220]


def test_only_what_is_sent_changes_and_approved_records_who(renv):
    save(renv.ops, renv.b, ANSWERS)
    r = save(renv.admin, renv.b, {"approved": True})
    assert r.json()["answers"]["total_fee"] == 220
    assert r.json()["last"]["by"] == renv.admin_user.name       # the last change: Approved?


def test_it_opens_only_when_the_booking_is_completed(renv):
    Booking.objects.filter(pk=renv.b["id"]).update(stage="submitted")
    assert renv.ops.get(url(renv.b)).json()["open"] is False
    r = save(renv.ops, renv.b, ANSWERS)
    assert r.status_code == 409 and r.json()["code"] == "REVIEW_NOT_OPEN"


def test_a_stale_save_is_refused(renv):
    save(renv.ops, renv.b, ANSWERS)
    r = save(renv.ops, renv.b, {"conveyance": 10}, row_version=0)
    assert r.status_code == 409 and r.json()["code"] == "STALE_REVIEW"


def test_answers_are_checked_like_any_form(renv):
    r = save(renv.ops, renv.b, {"conveyance": "lots", "nope": 1})
    assert r.status_code == 400
    r = save(renv.ops, renv.b, "not an object")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_ANSWERS"


def test_experts_never_reach_it(renv):
    assert renv.expert.get(url(renv.b)).status_code == 403
    assert save(renv.expert, renv.b, ANSWERS, row_version=0).status_code == 403
    save(renv.ops, renv.b, ANSWERS)
    rows = renv.expert.get(f"/api/v1/bookings/{renv.b['id']}/activity").json()
    assert not [r for r in rows if r["kind"] == "review_edited"]
    ops_rows = renv.ops.get(f"/api/v1/bookings/{renv.b['id']}/activity").json()
    assert "review.total_fee" in [r for r in ops_rows if r["kind"] == "review_edited"][0]["keys"]


def test_fill_review_can_never_be_given_to_experts(renv):
    from apps.accounts.models import RolePermission

    r = renv.admin.put("/api/v1/roles/expert/permissions",
                       {"permissions": {"review.fill": "all"}}, format="json")
    assert r.status_code == 400 and r.json()["code"] == "NOT_FOR_EXPERTS"
    RolePermission.objects.create(role="expert", permission="review.fill", scope="all")
    assert renv.expert.get(url(renv.b)).status_code == 403               # a stored row is ignored


def test_without_a_published_review_form_it_says_so(env):
    b = completed(env)
    r = env.ops.get(url(b))
    assert r.status_code == 409 and r.json()["code"] == "NO_REVIEW_FORM"


def test_a_formula_reads_the_inspection_and_names_the_expert_by_username(env):
    from .conftest import custom_form

    pdi = custom_form(env.admin, "pdi", "PDI")
    _field(env.admin, pdi["draft_version"]["id"], "km", "number")
    publish_form(env.admin, pdi["id"])
    v = _review_draft()
    expert = env.expert_user.username
    _field(env.admin, v, "base", "calc",
           formula=f'IF({{booking.assigned_expert}} = "{expert}", 450, 400) + {{inspection.km}}')
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env, km=10)
    r = save(env.ops, b, {})
    assert r.status_code == 200, r.json()
    assert r.json()["answers"]["base"] == 460


def test_ops_type_over_a_calculation_that_allows_it(env):
    v = _review_draft()
    _field(env.admin, v, "bonus", "calc", formula="{review.conveyance} * 2", overwrite=True)
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env)
    r = save(env.ops, b, ANSWERS, calc={"bonus": 999})
    assert r.json()["answers"]["bonus"] == 999 and r.json()["overrides"]["calc"] == {"bonus": 999}
    r = save(env.ops, b, {}, calc={"bonus": None})
    assert r.json()["answers"]["bonus"] == 240 and r.json()["overrides"]["calc"] == {}
    bad: tuple[object, ...] = ({"total_fee": 5}, {"bonus": "x"}, [])
    for calc in bad:                  # not allowed / bad
        assert save(env.ops, b, {}, calc=calc).status_code == 400
    assert save(env.ops, b, {}, calc={}).status_code == 200             # nothing changes
    r = save(env.ops, b, {}, calc={"bonus": 240})        # typed what it works out to anyway
    assert r.json()["overrides"]["calc"] == {"bonus": 240}
    # kept, but no answer moved: nothing to log
    assert BookingActivity.objects.filter(kind="review_edited").count() == 2


def test_a_save_says_which_version_it_was_made_on(renv):
    r = renv.ops.patch(url(renv.b), {"answers": ANSWERS}, format="json")
    assert r.status_code == 400 and "row_version" in r.json()["fields"]


def test_a_question_hidden_from_ops_is_neither_shown_nor_written(renv):
    from apps.forms import access

    save(renv.ops, renv.b, ANSWERS)
    version = BookingReview.objects.get().version
    Field.objects.filter(version=version, key="conveyance").update(
        access={"ops": {"completed": "hidden"}})
    access._published_levels.cache_clear()
    body = renv.ops.get(url(renv.b)).json()
    assert "conveyance" not in body["answers"]
    r = save(renv.ops, renv.b, {"conveyance": 1})
    assert r.status_code == 403 and r.json()["code"] == "FIELD_ACCESS"
    Field.objects.filter(version=version, key="total_fee").update(
        config={**Field.objects.get(version=version, key="total_fee").config, "overwrite": True},
        access={"ops": {"completed": "view"}})
    access._published_levels.cache_clear()
    assert save(renv.ops, renv.b, {}, calc={"total_fee": 1}).status_code == 403


def test_the_review_keeps_the_version_it_started_on(renv):
    save(renv.ops, renv.b, ANSWERS)
    first = BookingReview.objects.get().version_id
    Form.objects.get(type="review").versions.update(status="draft")      # no live version now
    assert renv.ops.get(url(renv.b)).json()["version"] == first


def test_a_review_follows_the_newest_form_until_it_is_approved(renv):
    from apps.forms import services as form_services

    other = completed(renv)
    save(renv.ops, renv.b, ANSWERS)                                   # not approved
    save(renv.ops, other, {**ANSWERS, "approved": True})              # approved
    v1 = BookingReview.objects.get(booking_id=renv.b["id"]).version_id
    draft = form_services.create_draft(renv.admin_user, Form.objects.get(type="review"))
    _field(renv.admin, draft.id, "late_fee", "currency")
    publish_form(renv.admin, Form.objects.get(type="review").id)
    v2 = Form.objects.get(type="review").versions.filter(status="published").order_by("-number")[0].id
    assert v2 != v1
    body = renv.ops.get(url(renv.b)).json()
    assert body["version"] == v2 and body["answers"]["conveyance"] == 120   # answers carried over
    assert save(renv.ops, renv.b, {"late_fee": 150}).status_code == 200
    assert BookingReview.objects.get(booking_id=renv.b["id"]).version_id == v2
    assert renv.ops.get(url(other)).json()["version"] == v1            # approved: as approved


def test_show_answer_needs_a_question_this_form_can_show(env):
    v = _review_draft()
    r = env.admin.post(f"/api/v1/sections/{env.admin.get(f'/api/v1/form-versions/{v}').json()['pages'][0]['sections'][0]['id']}/fields",
                       {"key": "photo", "label": "Photo", "type": "show_answer",
                        "config": {"source": "nope"}}, format="json")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_CONFIG"
    _field(env.admin, v, "selfie_shown", "show_answer", source="start.selfie")
    _field(env.admin, v, "ghost", "show_answer", source="start.nope")
    issues = {(i["path"], i["code"]) for i in
              env.admin.post(f"/api/v1/form-versions/{v}/validate").json()["issues"]}
    assert ("fields.ghost.config.source", "UNKNOWN_FIELD") in issues
    assert not any(p.startswith("fields.selfie_shown") for p, _ in issues)
    assert FormVersion.objects.get(pk=v).form.type == "review"


def test_ops_who_see_only_their_own_bookings_cannot_open_anothers_review(renv):
    from apps.accounts.catalog import DEFAULTS

    perms = {**DEFAULTS["ops"], "bookings.view": "own"}
    renv.admin.put("/api/v1/roles/ops/permissions", {"permissions": perms}, format="json")
    assert renv.ops.get(url(renv.b)).status_code == 404


def test_review_activity_follows_fill_review_and_each_questions_access(renv):
    from apps.accounts.catalog import DEFAULTS
    from apps.forms import access

    save(renv.ops, renv.b, ANSWERS)
    version = BookingReview.objects.get().version
    Field.objects.filter(version=version, key="conveyance").update(
        access={"ops": {"completed": "hidden"}})
    access._published_levels.cache_clear()
    rows = renv.ops.get(f"/api/v1/bookings/{renv.b['id']}/activity").json()
    keys = [r for r in rows if r["kind"] == "review_edited"][0]["keys"]
    assert "review.tshirt" in keys and "review.conveyance" not in keys
    perms = {k: v for k, v in DEFAULTS["ops"].items() if k != "review.fill"}
    renv.admin.put("/api/v1/roles/ops/permissions", {"permissions": perms}, format="json")
    rows = renv.ops.get(f"/api/v1/bookings/{renv.b['id']}/activity").json()
    assert not [r for r in rows if r["kind"] == "review_edited"]


def test_on_time_is_suggested_from_the_booking_timing_until_answered(renv):
    Booking.objects.filter(pk=renv.b["id"]).update(late_minutes=2)      # within the grace
    assert renv.ops.get(url(renv.b)).json()["defaults"] == {"on_time": True}
    Booking.objects.filter(pk=renv.b["id"]).update(late_minutes=45)
    assert renv.ops.get(url(renv.b)).json()["defaults"] == {"on_time": False}
    Booking.objects.filter(pk=renv.b["id"]).update(late_minutes=None)   # not known: no guess
    assert renv.ops.get(url(renv.b)).json()["defaults"] == {}
    save(renv.ops, renv.b, {"on_time": True})
    Booking.objects.filter(pk=renv.b["id"]).update(late_minutes=45)
    assert renv.ops.get(url(renv.b)).json()["defaults"] == {}            # answered: no suggestion


def test_a_default_that_does_not_fit_its_question_is_left_empty(env):
    v = _review_draft()
    _field(env.admin, v, "note", "short_text", default='{booking.city} + 1')     # not a number
    _field(env.admin, v, "km", "number", default='"many"')                        # wrong kind
    _field(env.admin, v, "city_copy", "short_text", default="{booking.city}")
    _field(env.admin, v, "quick_note", "yes_no", default="{timing.quick}")
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env)
    Field.objects.filter(key="note").update(config={"default": "1 +"})           # unreadable
    Booking.objects.filter(pk=b["id"]).update(duration_minutes=5)
    defaults = env.ops.get(url(b)).json()["defaults"]
    assert defaults["city_copy"] == "delhi" and defaults["quick_note"] is True
    assert "note" not in defaults and "km" not in defaults


def test_a_formula_can_use_the_booking_timing(env):
    v = _review_draft()
    _field(env.admin, v, "late_fine", "calc", formula="IF({timing.late}, 0 - 50, 0)")
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env)
    Booking.objects.filter(pk=b["id"]).update(late_minutes=45)
    assert save(env.ops, b, {}).json()["answers"]["late_fine"] == -50


def test_a_review_waits_for_a_conflict_to_be_settled(renv):
    Booking.objects.filter(pk=renv.b["id"]).update(conflict="TWO_EXPERTS")
    assert renv.ops.get(url(renv.b)).json()["open"] is False         # the tab says so, too
    r = save(renv.ops, renv.b, ANSWERS)
    assert r.status_code == 409 and r.json()["code"] == "CONFLICT_OPEN"


def test_the_stored_fee_follows_the_booking_and_the_inspection(env):
    from apps.bookings.models import Inspection
    from apps.forms.models import MasterList, MasterListItem

    from .conftest import custom_form

    MasterListItem.objects.create(list=MasterList.objects.get(key="city"), key="pune",
                                  label="Pune")
    pdi = custom_form(env.admin, "pdi", "PDI")
    _field(env.admin, pdi["draft_version"]["id"], "km", "number")
    publish_form(env.admin, pdi["id"])
    _field(env.admin, _review_draft(), "fee", "calc",
           formula='{inspection.km} * 2 + IF({booking.city} = "pune", 100, 0)')
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env, km=10)
    assert save(env.ops, b, {}).json()["answers"]["fee"] == 20
    insp = Inspection.objects.get(booking_id=b["id"], status="submitted")
    r = env.ops.patch(f"/api/v1/inspections/{insp.id}",
                      {"answers": {"inspection": {"km": 15}}, "row_version": insp.row_version},
                      format="json")
    assert r.status_code == 200, r.json()
    review = BookingReview.objects.get(booking_id=b["id"])
    assert review.answers["fee"] == 30 and review.last_change["by"] == "system"
    rv = env.admin.get(f"/api/v1/bookings/{b['id']}").json()["row_version"]
    r = env.admin.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"city": "pune"},
                                                        "row_version": rv}, format="json")
    assert r.status_code == 200, r.json()
    review.refresh_from_db()
    assert review.answers["fee"] == 130
    rv = review.row_version                          # unmoved: nothing written
    env.admin.patch(f"/api/v1/bookings/{b['id']}", {"answers": {"customer_name": "Ravi"},
                    "row_version": r.json()["row_version"]}, format="json")
    review.refresh_from_db()
    assert review.row_version == rv


def test_fill_review_without_seeing_bookings_reaches_none(renv):
    from apps.accounts.catalog import DEFAULTS

    perms = {k: v for k, v in DEFAULTS["ops"].items() if k != "bookings.view"}
    renv.admin.put("/api/v1/roles/ops/permissions", {"permissions": perms}, format="json")
    assert renv.ops.get(url(renv.b)).status_code == 403


def test_defaults_are_worked_out_from_what_the_person_may_see(renv):
    from apps.accounts.catalog import DEFAULTS
    from apps.forms import access

    Booking.objects.filter(pk=renv.b["id"]).update(late_minutes=45)
    assert renv.ops.get(url(renv.b)).json()["defaults"] == {"on_time": False}
    version = Form.objects.get(type="review").versions.get(status="published")
    Field.objects.filter(version=version, key="on_time").update(
        access={"ops": {"completed": "view"}})
    access._published_levels.cache_clear()
    assert renv.ops.get(url(renv.b)).json()["defaults"] == {}            # can't answer it
    Field.objects.filter(version=version, key="on_time").update(access={})
    access._published_levels.cache_clear()
    perms = {k: v for k, v in DEFAULTS["ops"].items() if k != "bookings.review_timing"}
    renv.admin.put("/api/v1/roles/ops/permissions", {"permissions": perms}, format="json")
    assert renv.ops.get(url(renv.b)).json()["defaults"] == {}            # timing not theirs


def test_a_default_never_repeats_an_answer_hidden_from_the_person(env):
    from apps.forms import access

    v = _review_draft()
    _field(env.admin, v, "city_copy", "short_text", default="{booking.city}")
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env)
    assert env.ops.get(url(b)).json()["defaults"]["city_copy"] == "delhi"
    Field.objects.filter(version__form__type="booking", key="city").update(
        access={"ops": {"completed": "hidden"}})
    access._published_levels.cache_clear()
    assert "city_copy" not in env.ops.get(url(b)).json()["defaults"]


@pytest.fixture
def three(renv):
    """Three completed bookings: one approved, one reviewed but not approved, one not reviewed."""
    renv.approved, renv.waiting, renv.unreviewed = renv.b, completed(renv), completed(renv)
    assert save(renv.ops, renv.approved, {**ANSWERS, "approved": True}).status_code == 200
    assert save(renv.ops, renv.waiting, ANSWERS).status_code == 200
    return renv


def test_the_bookings_list_filters_by_a_review_answer(three):
    import json

    fields = {r["field"]: r for r in three.ops.get("/api/v1/bookings/answer-fields").json()}
    assert fields["review.approved"]["form"] == "Review"
    assert "review.approved" not in {
        r["field"] for r in three.expert.get("/api/v1/bookings/answer-fields").json()}

    def codes(value: str) -> set[str]:
        r = three.ops.get("/api/v1/bookings", {"answers": json.dumps([["review.approved", value]]),
                                               "match": "all", "stage": "completed"})
        assert r.status_code == 200, r.json()
        return {b["booking_id"] for b in r.json()["results"]}

    assert codes("true") == {three.approved["booking_id"]}
    # not filled: reviewed without an answer; a booking with no Review isn't "reviewed"
    assert codes("__none__") == {three.waiting["booking_id"]}


def test_the_report_can_show_a_review_answer_and_goes_out_of_date_with_it(three):
    from apps.bookings.models import Inspection
    from apps.reports.context import Source
    from apps.reports.models import Report

    b = Booking.objects.get(pk=three.approved["id"])
    values = Source(b, Inspection.objects.get(booking=b, status="submitted")).values()["review"]
    assert (values["total_fee"], values["approved"]) == ("₹220", "Yes")
    from apps.reports import placeholders

    placeholders.check("Pay: {{ review.total_fee }}", "text")             # a PDF may say it
    assert placeholders.render("{{ review.total_fee }}", {"review": values}) == "₹220"
    report = Report.objects.create(booking=b)
    assert save(three.ops, three.approved, {"google_review": True}).status_code == 200
    report.refresh_from_db()
    assert report.stale is True


def _new_version(env, *fields):
    """Publish a new Review form version with these extra questions (key, type, config)."""
    from apps.forms import services as form_services

    draft = form_services.create_draft(env.admin_user, Form.objects.get(type="review"))
    for key, type, config in fields:
        _field(env.admin, draft.id, key, type, **config)
    return draft


def test_an_answer_to_a_question_the_newer_form_dropped_never_blocks_a_save(renv):
    _new_version(renv, ("remarks", "short_text", {}))
    publish_form(renv.admin, Form.objects.get(type="review").id)
    assert save(renv.ops, renv.b, {**ANSWERS, "remarks": "late"}).status_code == 200
    draft = _new_version(renv)
    gone = Field.objects.get(version=draft, key="remarks").id
    assert renv.admin.delete(f"/api/v1/fields/{gone}").status_code == 204
    publish_form(renv.admin, Form.objects.get(type="review").id)
    assert save(renv.ops, renv.b, {"conveyance": 150}).status_code == 200
    assert "remarks" not in BookingReview.objects.get().answers


def test_a_new_review_form_reworks_the_fees_of_reviews_not_yet_approved(
        renv, django_capture_on_commit_callbacks):
    other = completed(renv)
    save(renv.ops, renv.b, ANSWERS)
    save(renv.ops, other, {**ANSWERS, "approved": True})
    _new_version(renv, ("double", "calc", {"formula": "{review.conveyance} * 2"}))
    with django_capture_on_commit_callbacks(execute=True):
        publish_form(renv.admin, Form.objects.get(type="review").id)
    assert BookingReview.objects.get(booking_id=renv.b["id"]).answers["double"] == 240
    assert "double" not in BookingReview.objects.get(booking_id=other["id"]).answers  # approved


def test_publishing_another_form_reworks_no_review(renv, django_capture_on_commit_callbacks):
    from unittest import mock

    from apps.forms import services as form_services

    form_services.create_draft(renv.admin_user, Form.objects.get(type="booking"))
    with mock.patch("apps.bookings.tasks.recalc_reviews.delay") as later, \
            django_capture_on_commit_callbacks(execute=True):
        publish_form(renv.admin, Form.objects.get(type="booking").id)
    later.assert_not_called()
