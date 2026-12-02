"""Expert payouts: per expert, the pay of the completed bookings whose Review counts."""
import csv
import io

import pytest

from apps.forms.models import Form

from .test_review import ANSWERS, completed, save
from .test_scoring import publish_form

pytestmark = pytest.mark.django_db
SPAN = "date_from=2026-10-01&date_to=2026-10-31"


@pytest.fixture
def penv(env):
    publish_form(env.admin, Form.objects.get(type="review").id)
    env.approved, env.waiting, env.unreviewed = completed(env), completed(env), completed(env)
    assert save(env.ops, env.approved, {**ANSWERS, "approved": True}).status_code == 200
    assert save(env.ops, env.waiting, ANSWERS).status_code == 200
    return env


def test_each_expert_is_owed_the_pay_of_approved_bookings(penv):
    r = penv.admin.get(f"/api/v1/payouts?{SPAN}")
    assert r.status_code == 200, r.json()
    d = r.json()
    assert (d["pay"], d["when"]) == ("total_fee", "approved")       # the defaults
    fee = 50 + 50 + 120                                              # T-shirt, on time, conveyance
    [e] = d["experts"]
    assert (e["approved"], e["waiting"], e["pay"]) == (1, 2, fee)
    by_id = {row["booking_id"]: row for row in d["rows"]}
    assert by_id[penv.approved["booking_id"]]["counts"] is True
    assert by_id[penv.unreviewed["booking_id"]]["reviewed"] is False


def test_admin_picks_the_pay_question_and_when_a_booking_counts(penv):
    d = penv.admin.get(f"/api/v1/payouts?{SPAN}&pay=conveyance&when=all").json()
    assert (d["pay"], d["when"]) == ("conveyance", None)
    assert d["experts"][0]["pay"] == 240 and d["experts"][0]["approved"] == 2   # every Review
    d = penv.admin.get(f"/api/v1/payouts?{SPAN}&pay=nope&when=nope").json()
    assert (d["pay"], d["when"]) == ("total_fee", "approved")       # unknown: the defaults


def test_the_csv_has_one_row_per_booking_with_every_review_answer(penv):
    r = penv.admin.get(f"/api/v1/payouts?{SPAN}&export=csv")
    assert r["Content-Disposition"] == 'attachment; filename="payouts_2026-10-01_to_2026-10-31.csv"'
    rows = list(csv.reader(io.StringIO(r.content.decode())))
    assert rows[0][:5] == ["Booking", "Inspection date", "Expert", "Counts", "Pay"]
    assert "Approved?" in rows[0] and "Check-in selfie" not in rows[0]   # Show answer: no value
    first = dict(zip(rows[0], next(x for x in rows if x[0] == penv.approved["booking_id"]),
                     strict=True))
    assert (first["Counts"], first["Pay"], first["Approved?"]) == ("Yes", "220", "Yes")
    assert len(rows) == 4


def test_only_with_the_permission_and_never_for_experts(penv):
    assert penv.ops.get(f"/api/v1/payouts?{SPAN}").status_code == 403
    assert penv.expert.get(f"/api/v1/payouts?{SPAN}").status_code == 403


def test_without_a_review_form_nothing_is_owed(env):
    completed(env)
    d = env.admin.get(f"/api/v1/payouts?{SPAN}").json()
    assert d["pay"] is None and d["experts"][0]["pay"] == 0 and d["options"]["pay"] == []


def test_answers_read_as_a_person_names_them():
    from apps.bookings.payouts import _shown
    from apps.forms.models import Field

    f = Field(type="multi_choice", config={"options": [{"key": "a", "label": "Cash"}]})
    assert (_shown(f, ["a", "typed"]), _shown(f, None), _shown(f, False)) == ("Cash, typed", "", "No")


def test_the_bookings_list_filters_by_a_review_answer(penv):
    import json

    fields = {r["field"]: r for r in penv.ops.get("/api/v1/bookings/answer-fields").json()}
    assert fields["review.approved"]["form"] == "Review"
    assert "review.approved" not in {
        r["field"] for r in penv.expert.get("/api/v1/bookings/answer-fields").json()}

    def codes(value: str) -> set[str]:
        r = penv.ops.get("/api/v1/bookings", {"answers": json.dumps([["review.approved", value]]),
                                              "match": "all", "stage": "completed"})
        assert r.status_code == 200, r.json()
        return {b["booking_id"] for b in r.json()["results"]}

    assert codes("true") == {penv.approved["booking_id"]}
    # not filled: reviewed without an answer; a booking with no Review isn't "reviewed"
    assert codes("__none__") == {penv.waiting["booking_id"]}


def test_the_report_can_show_a_review_answer_and_goes_out_of_date_with_it(penv):
    from apps.bookings.models import Booking, Inspection
    from apps.reports.context import Source
    from apps.reports.models import Report

    b = Booking.objects.get(pk=penv.approved["id"])
    src = Source(b, Inspection.objects.get(booking=b, status="submitted"))
    assert (src.values()["review"]["total_fee"], src.values()["review"]["approved"]) == ("₹220", "Yes")
    report = Report.objects.create(booking=b)
    assert save(penv.ops, penv.approved, {"google_review": True}).status_code == 200
    report.refresh_from_db()
    assert report.stale is True


def test_without_a_money_calculation_the_last_number_is_the_pay(env):
    from apps.forms.models import Field

    publish_form(env.admin, Form.objects.get(type="review").id)
    live = Form.objects.get(type="review").versions.get(status="published")
    Field.objects.filter(version=live, type="calc").update(config={"formula": "1", "ast": {"num": 1}})
    assert env.admin.get(f"/api/v1/payouts?{SPAN}").json()["pay"] == "total_fee"   # a number still
