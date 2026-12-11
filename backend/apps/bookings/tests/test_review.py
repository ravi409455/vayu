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
ANSWERS = {"outcome": "completed", "waited_hour": False, "tshirt": True, "on_time": True,
           "google_review": False, "adjustment": 120, "adjustment_reason": "Toll"}


def rockwell_km(env, b, to=0, back=0) -> None:
    """What rockwell writes: the km of the trip (the expert's rate ₹4); with no km the
    conveyance is the adjustment alone."""
    from apps.accounts.models import User

    User.objects.filter(pk=env.expert_user.pk).update(travel_rate=4)
    live = Form.objects.get(type="review").versions.filter(status="published").order_by("-number")
    if live.exists():
        BookingReview.objects.update_or_create(booking_id=b["id"], defaults={
            "version": live.first(), "answers": {"km_to_here": to, "km_back_home": back}})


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
    rockwell_km(env, b)
    return b


def url(b):
    return f"/api/v1/bookings/{b['id']}/review"


def save(client, b, answers, row_version=None, **extra):
    rv = client.get(url(b)).json()["row_version"] if row_version is None else row_version
    return client.patch(url(b), {"answers": answers, "row_version": rv, **extra}, format="json")


def test_the_review_form_is_a_system_form_with_the_pay_questions():
    form = Form.objects.get(type="review")
    keys = list(Field.objects.filter(version__form=form).values_list("key", flat=True))
    assert keys == ["outcome", "no_fee_reason", "waited_hour", "tshirt", "checkin_selfie", "on_time",
                    "google_review",
                    "booked_time_shown", "checkin_time_shown", "delay_shown",
                    "delay_amount_shown", "delay_mode_shown", "delay_screenshot_shown",
                    "payment_mode_shown", "payment_amount_shown", "payment_screenshot_shown",
                    "payment_ok", "from_where", "km_to_here", "km_back_home",
                    "conveyance_problem", "travel_rate", "adjustment", "adjustment_reason",
                    "conveyance", "base_fee", "bonuses", "waiting_fee", "conveyance_pay",
                    "total_fee", "approved"]
    fee = Field.objects.get(version__form=form, key="total_fee")
    assert fee.type == "calc" and fee.config["ast"]                      # read, as when saved


def test_ops_fill_it_and_the_fee_is_worked_out(renv):
    r = save(renv.ops, renv.b, ANSWERS)
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["open"] is True and body["answers"]["total_fee"] == 620      # 400 + 50 + 50 + 0 + 120
    assert body["last"]["by"] == renv.ops_user.name and body["last"]["at"]
    row = BookingActivity.objects.get(kind="review_edited")
    assert row.changes["review.total_fee"] == [None, 620]


def test_only_what_is_sent_changes_and_approved_records_who(renv):
    save(renv.ops, renv.b, ANSWERS)
    r = save(renv.admin, renv.b, {"approved": True})
    assert r.json()["answers"]["total_fee"] == 620
    assert r.json()["last"]["by"] == renv.admin_user.name       # the last change: Approved?


def test_it_opens_at_the_check_in_and_stays_open_after_a_cancel(renv):
    """Owner 2026-12-07: from the check-in on (in progress, uploading, completed, cancelled)."""
    for stage in ("in_progress", "submitted", "cancelled"):
        Booking.objects.filter(pk=renv.b["id"]).update(stage=stage)
        assert renv.ops.get(url(renv.b)).json()["open"] is True, stage
    assert save(renv.ops, renv.b, ANSWERS).status_code == 200


def test_never_before_the_check_in(renv):
    b = create(renv.ops, booking_id="RVNO").json()
    assign(renv, b)
    assert renv.ops.get(url(b)).json()["open"] is False
    Booking.objects.filter(pk=b["id"]).update(stage="cancelled")       # cancelled before arrival
    assert renv.ops.get(url(b)).json()["open"] is False
    r = save(renv.ops, b, ANSWERS)
    assert r.status_code == 409 and r.json()["code"] == "REVIEW_NOT_OPEN"


def test_a_cancel_after_the_check_in_is_paid_from_the_check_in_alone(renv):
    """Nothing sent: the Review reads the expert's draft (its check-in) and works the fee out
    by what happened: ₹200 on arrival, the full base after a wait, no bonuses either way."""
    b = create(renv.ops, booking_id="RVCX").json()
    assign(renv, b)
    assert start(renv.expert, b).status_code == 200
    rockwell_km(renv, b)
    assert renv.ops.post(f"/api/v1/bookings/{b['id']}/cancel",
                         {"reason": "on_arrival"}, format="json").status_code == 200
    assert renv.ops.get(url(b)).json()["open"] is True
    r = save(renv.ops, b, {**ANSWERS, "outcome": "cancelled_on_arrival", "adjustment": 80})
    assert r.status_code == 200, r.json()
    assert r.json()["answers"]["total_fee"] == 280                        # 200 + 80
    r = save(renv.ops, b, {"outcome": "cancelled_after_wait", "waited_hour": True})
    assert r.json()["answers"]["total_fee"] == 480                        # 400 + 80


def test_a_cancelled_fee_needs_no_bonus_answers(renv):
    """The fee formula leaves the bonus questions out on a cancel, so it doesn't wait for them
    (owner, 2026-12-08): only the outcome and the conveyance are answered."""
    b = create(renv.ops, booking_id="RVCB").json()
    assign(renv, b)
    assert start(renv.expert, b).status_code == 200
    rockwell_km(renv, b)
    assert renv.ops.post(f"/api/v1/bookings/{b['id']}/cancel",
                         {"reason": "on_arrival"}, format="json").status_code == 200
    r = save(renv.ops, b, {"outcome": "cancelled_on_arrival", "adjustment": 80})
    assert r.status_code == 200, r.json()
    assert r.json()["answers"]["total_fee"] == 280                        # 200 + 80


def test_a_long_wait_before_the_inspection_adds_the_waiting_fee(renv):
    r = save(renv.ops, renv.b, {**ANSWERS, "waited_hour": True})
    assert r.json()["answers"]["total_fee"] == 770                       # 620 + 150


def test_a_force_release_clears_the_review_and_logs_what_it_held(renv):
    b = create(renv.ops, booking_id="RVFR").json()
    assign(renv, b)
    assert start(renv.expert, b).status_code == 200
    rockwell_km(renv, b)
    assert save(renv.ops, b, ANSWERS).status_code == 200
    assert renv.ops.post(f"/api/v1/bookings/{b['id']}/force-release").status_code == 200
    assert not BookingReview.objects.filter(booking_id=b["id"]).exists()
    assert renv.ops.get(url(b)).json()["open"] is False                   # no check-in now
    row = BookingActivity.objects.filter(booking_id=b["id"], kind="review_edited").order_by("id").last()
    assert row is not None and row.changes["review.conveyance"] == [120, None]


def test_a_stale_save_is_refused(renv):
    save(renv.ops, renv.b, ANSWERS)
    r = save(renv.ops, renv.b, {"adjustment": 10}, row_version=0)
    assert r.status_code == 409 and r.json()["code"] == "STALE_REVIEW"


def test_answers_are_checked_like_any_form(renv):
    r = save(renv.ops, renv.b, {"adjustment": "lots", "nope": 1})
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
    Field.objects.filter(version=version, key="adjustment").update(
        access={"ops": {"completed": "hidden"}})
    access._published_levels.cache_clear()
    body = renv.ops.get(url(renv.b)).json()
    assert "adjustment" not in body["answers"]
    r = save(renv.ops, renv.b, {"adjustment": 1})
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


def test_a_default_is_suggested_until_answered_and_only_to_who_may_answer(env):
    from apps.forms import access

    v = _review_draft()
    _field(env.admin, v, "bonus", "number", default=200)
    _field(env.admin, v, "checked", "yes_no", default=True)
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env)
    assert env.ops.get(url(b)).json()["defaults"] == {"bonus": 200, "checked": True,
                                                    "adjustment": 0}
    save(env.ops, b, {"bonus": 300})
    assert env.ops.get(url(b)).json()["defaults"] == {"checked": True,     # answered: no suggestion
                                                    "adjustment": 0}
    version = Form.objects.get(type="review").versions.get(status="published")
    Field.objects.filter(version=version, key="checked").update(access={"ops": {"completed": "view"}})
    access._published_levels.cache_clear()
    assert env.ops.get(url(b)).json()["defaults"] == {"adjustment": 0}     # can't answer it


def test_a_default_no_longer_a_valid_answer_is_left_empty(env):
    v = _review_draft()
    _field(env.admin, v, "bonus", "number", default=200)
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env)
    Field.objects.filter(key="bonus").update(config={"default": "many"})
    assert env.ops.get(url(b)).json()["defaults"] == {"adjustment": 0}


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


@pytest.fixture
def three(renv):
    """Three completed bookings: one approved, one reviewed but not approved, one not reviewed."""
    renv.approved, renv.waiting, renv.unreviewed = renv.b, completed(renv), completed(renv)
    BookingReview.objects.filter(booking_id=renv.unreviewed["id"]).delete()     # rockwell's km too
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


def test_the_report_can_show_a_review_answer_but_a_review_change_never_dates_it(three):
    """Owner 2026-12-08: every booking gets a Review after the visit, so its changes would date
    every report; a report goes out of date only with the inspection and booking data."""
    from apps.bookings.models import Inspection
    from apps.reports.context import Source
    from apps.reports.models import Report

    b = Booking.objects.get(pk=three.approved["id"])
    values = Source(b, Inspection.objects.get(booking=b, status="submitted")).values()["review"]
    assert (values["total_fee"], values["approved"]) == ("₹620", "Yes")
    from apps.reports import placeholders

    placeholders.check("Pay: {{ review.total_fee }}", "text")             # a PDF may say it
    assert placeholders.render("{{ review.total_fee }}", {"review": values}) == "₹620"
    report = Report.objects.create(booking=b)
    assert save(three.ops, three.approved, {"google_review": True}).status_code == 200
    report.refresh_from_db()
    assert report.stale is False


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
    assert save(renv.ops, renv.b, {"adjustment": 150}).status_code == 200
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


def test_a_force_release_with_an_empty_review_logs_nothing(renv):
    b = create(renv.ops, booking_id="RVFE").json()
    assign(renv, b)
    assert start(renv.expert, b).status_code == 200
    version = FormVersion.objects.filter(form__type="review", status="published").last()
    assert version is not None
    BookingReview.objects.create(booking_id=b["id"], version=version, answers={})
    assert renv.ops.post(f"/api/v1/bookings/{b['id']}/force-release").status_code == 200
    assert not BookingReview.objects.filter(booking_id=b["id"]).exists()
    assert not BookingActivity.objects.filter(booking_id=b["id"], kind="review_edited").exists()


def test_its_field_rules_are_the_completed_ones_at_every_open_stage(renv):
    """Admin set them when the Review opened only at Completed: a question hidden there stays
    hidden on a cancelled or in-progress booking too."""
    from apps.forms import access

    save(renv.ops, renv.b, ANSWERS)
    version = BookingReview.objects.get().version
    Field.objects.filter(version=version, key="adjustment").update(
        access={"ops": {"completed": "hidden"}})
    access._published_levels.cache_clear()
    for stage in ("in_progress", "cancelled"):
        Booking.objects.filter(pk=renv.b["id"]).update(stage=stage)
        assert "adjustment" not in renv.ops.get(url(renv.b)).json()["answers"], stage
        assert save(renv.ops, renv.b, {"adjustment": 1}).status_code == 403, stage


def test_an_approved_review_keeps_its_fee_when_the_expert_sends_more(renv):
    """An expert's progress copy works the Review out again, but never an approved one."""
    from .test_progress import progress

    b = create(renv.ops, booking_id="RVAP").json()
    assign(renv, b)
    assert start(renv.expert, b).status_code == 200
    rockwell_km(renv, b)
    assert save(renv.ops, b, {**ANSWERS, "approved": True}).json()["answers"]["total_fee"] == 620
    review = BookingReview.objects.get(booking_id=b["id"])
    BookingReview.objects.filter(pk=review.pk).update(answers={**review.answers, "conveyance": 500})
    assert progress(renv.expert, b, {"chassis_no": "MA3YPKCSKTJ273129"}).status_code == 200
    assert BookingReview.objects.get(pk=review.pk).answers["total_fee"] == 620     # as approved


def test_a_shown_answer_set_editable_is_changed_where_it_was_asked(env):
    """Beta round 2, point 2: a "Show answer" question set to "Can be edited here" lets whoever
    may change the original answer change it from the Review; it is saved as an edit there."""
    from apps.bookings.models import Inspection

    from .conftest import custom_form

    pdi = custom_form(env.admin, "pdi", "PDI")
    _field(env.admin, pdi["draft_version"]["id"], "km", "number")
    publish_form(env.admin, pdi["id"])
    v = _review_draft()
    _field(env.admin, v, "km_shown", "show_answer", source="inspection.km", editable=True)
    _field(env.admin, v, "km_seen", "show_answer", source="inspection.chassis_no")
    _field(env.admin, v, "name_shown", "show_answer", source="booking.customer_name",
           editable=True)
    _field(env.admin, v, "km_twice", "calc", formula="{inspection.km} * 2")
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env, km=10)
    got = env.ops.get(url(b)).json()
    assert got["editable_sources"] == ["booking.customer_name", "inspection.km"]
    r = save(env.ops, b, {}, sources={"inspection.km": [10, 12],
                                      "booking.customer_name": [b["answers"]["customer_name"], "Asha"]})
    assert r.status_code == 200, r.json()
    assert r.json()["answers"]["km_twice"] == 24          # the Review reads the new answer
    insp = Inspection.objects.get(booking_id=b["id"])
    assert insp.answers["inspection"]["km"] == 12
    assert Booking.objects.get(pk=b["id"]).customer_name == "Asha"
    edit = BookingActivity.objects.get(kind="inspection_edited")
    assert edit.changes == {"inspection.km": [10, 12]} and edit.actor == env.ops_user
    # someone changed it meanwhile: refused, nothing written
    r = save(env.ops, b, {}, sources={"inspection.km": [10, 13]})
    assert r.status_code == 409 and r.json()["code"] == "STALE_ANSWER"
    # not set editable, or not a shown answer of this Review: refused
    for ref in ("inspection.chassis_no", "end.nope"):
        r = save(env.ops, b, {}, sources={ref: [None, "x"]})
        assert r.status_code == 403 and r.json()["keys"] == [ref]
    assert save(env.ops, b, {}, sources={"inspection.km": 5}).status_code == 400
    assert Inspection.objects.get(booking_id=b["id"]).answers["inspection"]["km"] == 12
    # a booking answer alone
    assert save(env.ops, b, {}, sources={"booking.customer_name": ["Asha", "Bina"]}
                ).status_code == 200
    assert Booking.objects.get(pk=b["id"]).customer_name == "Bina"
    # while it is being inspected, booking details are locked: not offered here either
    Booking.objects.filter(pk=b["id"]).update(stage="in_progress")
    assert env.ops.get(url(b)).json()["editable_sources"] == ["inspection.km"]


def test_a_shown_answer_is_editable_only_for_who_may_change_the_original(env, monkeypatch):
    from apps.bookings import review

    from .conftest import custom_form

    pdi = custom_form(env.admin, "pdi", "PDI")
    _field(env.admin, pdi["draft_version"]["id"], "km", "number")
    publish_form(env.admin, pdi["id"])
    v = _review_draft()
    _field(env.admin, v, "km_shown", "show_answer", source="inspection.km", editable=True)
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env, km=10)
    real = review.levels_for

    def ops_view_only(version, role, stage):      # Ops may only see the original answer
        got = real(version, role, stage)
        return {**got, "km": "view"} if version.form.type != "review" and role == "ops" else got

    monkeypatch.setattr(review, "levels_for", ops_view_only)
    assert env.ops.get(url(b)).json()["editable_sources"] == []
    assert save(env.ops, b, {}, sources={"inspection.km": [10, 11]}).status_code == 403
    assert env.admin.get(url(b)).json()["editable_sources"] == ["inspection.km"]
    # nobody may change booking details while it is being inspected; a draft not taken over
    Booking.objects.filter(pk=b["id"]).update(stage="in_progress")
    from apps.bookings.models import Inspection

    Inspection.objects.filter(booking_id=b["id"]).update(status="draft")
    assert env.admin.get(url(b)).json()["editable_sources"] == []


def test_editable_must_be_true_or_false(env):
    v = _review_draft()
    sec = env.admin.get(f"/api/v1/form-versions/{v}").json()["pages"][0]["sections"][0]["id"]
    r = env.admin.post(f"/api/v1/sections/{sec}/fields", {
        "key": "x", "label": "x", "type": "show_answer",
        "config": {"source": "start.selfie", "editable": "yes"}}, format="json")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_CONFIG"


def test_a_shown_answer_its_own_form_does_not_ask_now_is_refused_not_dropped(env):
    """The wrap-up asks the payment mode only when payment was taken: changing the mode from the
    Review while it says No would be dropped there, so it is refused with the reason."""
    from apps.bookings.models import Inspection

    from .conftest import custom_form

    pdi = custom_form(env.admin, "pdi", "PDI")
    v = pdi["draft_version"]["id"]
    _field(env.admin, v, "paid", "yes_no")
    sec = env.admin.get(f"/api/v1/form-versions/{v}").json()["pages"][0]["sections"][0]["id"]
    assert env.admin.post(f"/api/v1/sections/{sec}/fields", {
        "key": "mode", "label": "Mode", "type": "short_text",
        "show_if": {"==": [{"var": "inspection.paid"}, True]}}, format="json").status_code == 201
    publish_form(env.admin, pdi["id"])
    r = _review_draft()
    _field(env.admin, r, "mode_shown", "show_answer", source="inspection.mode", editable=True)
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env, paid=False)
    got = save(env.ops, b, {}, sources={"inspection.mode": [None, "UPI"]})
    assert got.status_code == 409 and got.json()["code"] == "SOURCE_NOT_ASKED"
    assert got.json()["keys"] == ["inspection.mode"]
    assert "mode" not in Inspection.objects.get(booking_id=b["id"]).answers["inspection"]
    assert not BookingActivity.objects.filter(kind="inspection_edited").exists()


def test_a_shown_answer_whose_form_needs_more_names_what(env, monkeypatch):
    """UPI needs a payment screenshot in the wrap-up: changing the mode from the Review says
    which question is missing and where to give it; nothing is saved."""
    from apps.core.errors import fail

    from .conftest import custom_form

    pdi = custom_form(env.admin, "pdi", "PDI")
    v = pdi["draft_version"]["id"]
    _field(env.admin, v, "mode", "short_text")
    sec = env.admin.get(f"/api/v1/form-versions/{v}").json()["pages"][0]["sections"][0]["id"]
    assert env.admin.post(f"/api/v1/sections/{sec}/fields", {
        "key": "proof", "label": "Payment proof", "type": "short_text",
        "required_if": {"==": [{"var": "inspection.mode"}, "upi"]}}, format="json").status_code == 201
    publish_form(env.admin, pdi["id"])
    r = _review_draft()
    _field(env.admin, r, "mode_shown", "show_answer", source="inspection.mode", editable=True)
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env, mode="cash")
    got = save(env.ops, b, {}, sources={"inspection.mode": ["cash", "upi"]})
    assert got.status_code == 400 and got.json()["code"] == "SOURCE_NEEDS_MORE"
    assert "Payment proof" in got.json()["detail"] and got.json()["keys"] == ["inspection.mode"]
    assert got.json()["detail"] == "Also needed: Payment proof."
    assert not BookingActivity.objects.filter(kind="inspection_edited").exists()
    # any other refusal of the original form reaches the person as it is
    from apps.bookings import submissions

    def locked(*_a, **_k):
        raise fail("BOOKING_LOCKED", "Locked.", 409)

    monkeypatch.setattr(submissions, "edit_inspection", locked)
    got = save(env.ops, b, {}, sources={"inspection.mode": ["cash", "card"]})
    assert got.status_code == 409 and got.json()["code"] == "BOOKING_LOCKED"


def test_who_may_edit_only_their_own_bookings_changes_only_theirs_here(env, monkeypatch):
    """Security review: "own" Edit bookings reaches the Review only for bookings of theirs."""
    from apps.accounts import permissions

    v = _review_draft()
    _field(env.admin, v, "name_shown", "show_answer", source="booking.customer_name",
           editable=True)
    publish_form(env.admin, Form.objects.get(type="review").id)
    b = completed(env)
    real = permissions.scope_for

    def own_edit(user, key, *a):
        return "own" if key == "bookings.edit" else real(user, key, *a)

    monkeypatch.setattr(permissions, "scope_for", own_edit)
    assert env.ops.get(url(b)).json()["editable_sources"] == []
    r = save(env.ops, b, {}, sources={"booking.customer_name": [b["answers"]["customer_name"],
                                                                 "X"]})
    assert r.status_code == 403
    Booking.objects.filter(pk=b["id"]).update(assigned_expert=env.ops_user)   # now theirs
    assert env.ops.get(url(b)).json()["editable_sources"] == ["booking.customer_name"]


def test_the_conveyance_is_the_km_at_the_assigned_experts_rate(renv):
    """(km to here + km back home) × the expert's ₹ per km (Admin › Users) + adjustment; with no
    rate set it waits instead of paying ₹0 (owner, 2026-12-09)."""
    from apps.accounts.models import User

    rockwell_km(renv, renv.b, to=6, back=8)
    body = save(renv.ops, renv.b, {**ANSWERS, "adjustment": -10}).json()
    assert body["answers"]["travel_rate"] == 4 and body["answers"]["conveyance"] == 46
    assert body["answers"]["total_fee"] == 546                       # 400 + 50 + 50 + 0 + 46
    assert renv.ops.get(url(renv.b)).json()["expert"] == {"travel_rate": 4.0}
    # the km the system fills: Ops see them, the tab locks them, a save of them is refused
    assert {"from_where", "km_to_here", "km_back_home"} <= set(
        renv.ops.get(url(renv.b)).json()["view_only"])
    assert save(renv.ops, renv.b, {"km_to_here": 7}).status_code == 403
    User.objects.filter(pk=renv.expert_user.pk).update(travel_rate=None)
    body = save(renv.ops, renv.b, {"adjustment": 0}).json()
    assert body["answers"].get("conveyance") is None and body["answers"].get("total_fee") is None


def test_an_adjustment_must_say_why_before_the_review_is_approved(renv):
    r = save(renv.ops, renv.b, {**ANSWERS, "adjustment_reason": None, "approved": True})
    assert r.status_code == 400, r.json()
    r = save(renv.ops, renv.b, {**ANSWERS, "approved": True})            # with its reason
    assert r.status_code == 200, r.json()


def test_a_new_rate_works_the_expert_s_open_reviews_out_again(renv):
    """Review of PR 133 (M5): Excel and the API read the stored conveyance, so a changed ₹ per
    km must reach the expert's Reviews that are not approved yet."""
    rockwell_km(renv, renv.b, to=6, back=8)
    save(renv.ops, renv.b, {**ANSWERS, "adjustment": 0})
    assert BookingReview.objects.get(booking_id=renv.b["id"]).answers["conveyance"] == 56
    r = renv.admin.patch(f"/api/v1/users/{renv.expert_user.pk}", {"travel_rate": "5.00"},
                         format="json")
    assert r.status_code == 200, r.json()
    assert BookingReview.objects.get(booking_id=renv.b["id"]).answers["conveyance"] == 70


def test_no_pay_pays_nothing_and_conveyance_only_pays_the_travel(renv):
    """Ops' own outcomes (owner, 2026-12-10): "No pay" is ₹0 whatever else is typed, an
    adjustment included; "Conveyance only" keeps the travel, no fee or bonus."""
    r = save(renv.ops, renv.b, {**ANSWERS, "outcome": "no_pay",
                                "no_fee_reason": "Customer refunded: poor inspection"})
    assert r.status_code == 200, r.json()
    a = r.json()["answers"]
    assert (a["base_fee"], a["bonuses"], a["conveyance_pay"], a["total_fee"]) == (0, 0, 0, 0)
    a = save(renv.ops, renv.b, {"outcome": "conveyance_only"}).json()["answers"]
    assert (a["base_fee"], a["bonuses"], a["conveyance_pay"], a["total_fee"]) == (0, 0, 120, 120)


def test_no_fee_needs_its_reason_before_approval(renv):
    r = save(renv.ops, renv.b, {**ANSWERS, "outcome": "no_pay"})
    assert r.status_code == 200, r.json()                    # saved as Ops go, still to answer
    r = save(renv.admin, renv.b, {"approved": True})
    assert r.status_code == 400, r.json()
    assert "Say why there is no fee" in str(r.json())
    r = save(renv.admin, renv.b, {"no_fee_reason": "Refunded", "approved": True})
    assert r.status_code == 200, r.json()


def test_approval_waits_for_what_happened(renv):
    """The pay lines wait for the outcome: approved without it, the payout would read blank."""
    r = save(renv.admin, renv.b, {"adjustment": 0, "approved": True})
    assert r.status_code == 400 and "Say what happened" in str(r.json()), r.json()


def test_recalc_locks_the_booking_before_its_review_as_save_does(renv):
    """Both lock the booking, then the Review: two writes at once wait, never deadlock (an
    inspection edit's recalc and rockwell's km save deadlocked on staging, 2026-12-10)."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from apps.bookings import review

    with CaptureQueriesContext(connection) as q:
        review.recalc(Booking.objects.get(pk=renv.b["id"]))
    locked = [x["sql"].split(" FROM ")[1].split()[0].strip('"') for x in q.captured_queries
              if "FOR UPDATE" in x["sql"]]
    assert locked[:2] == ["bookings_booking", "bookings_bookingreview"]


def test_ops_correct_the_wrap_up_payment_from_the_review_but_not_the_delay_one():
    """owner, 2026-12-10: a wrong wrap-up payment (mode, amount, screenshot) is fixed on the
    Review ("Can be edited here"; who may is the wrap-up form's own access, as tested above);
    the delay payment is only shown."""
    from apps.forms.system_fields import STARTER_FIELDS

    editable = sorted(f["config"]["source"] for f in STARTER_FIELDS["review"]
                      if f["type"] == "show_answer" and f["config"].get("editable"))
    assert editable == ["end.payment_amount", "end.payment_mode", "end.payment_screenshot"]


def test_a_review_with_nothing_editable_here_offers_no_edits(renv):
    """Admin may switch "Can be edited here" off everywhere: then Ops edit nothing from here."""
    for f in Field.objects.filter(type="show_answer", version__form__type="review"):
        # straight in the table: a published version refuses saves (Admin would publish anew)
        Field.objects.filter(pk=f.pk).update(
            config={k: v for k, v in f.config.items() if k != "editable"})
    assert renv.ops.get(url(renv.b)).json()["editable_sources"] == []
