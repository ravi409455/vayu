"""What changed since a report was made (beta round 2, point 1): each kind of history row becomes
lines a person can read, and only rows after the PDF count."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from apps.forms.models import Field
from apps.reports import changes
from apps.reports.models import Report

from .test_reports import complete_job, renv, set_template  # noqa: F401

pytestmark = pytest.mark.django_db


def _f(type, **config):
    return Field(key="x", label="X", type=type, config=config)


def test_values_read_as_the_report_shows_them():
    assert changes._text(_f("number", unit="km"), None) is None
    assert changes._text(_f("number", unit="km"), 99) == "99 km"
    assert changes._text(_f("photo"), "2 files") == "2 files"        # the log keeps a count
    assert changes._text(_f("photo"), ["a", "b"]) is None            # never the ids
    assert changes._text(None, "free") == "free"                     # a question no longer there
    assert changes._text(_f("date"), "not a date") == "not a date"   # cut short by the log
    assert changes._text(_f("short_text"), 0) == "0"


def test_each_kind_of_row_becomes_its_lines():
    known = {("inspection", "door"): Field(key="door", label="Door", type="short_text")}

    def field(key, part="booking"):
        if "." in key:
            part, _, key = key.partition(".")
        return part, known.get((part, key))

    who = {"by": {"name": "Vikrant"}, "at": "2026-12-08T10:00:00+05:30"}
    assert changes._items({**who, "kind": "ratings_changed", "changes": {}, "keys": []},
                          field, {})[0]["note"] == "changed"
    files = changes._items({**who, "kind": "media_replaced", "changes": {},
                            "keys": ["inspection.door", "end.gone"]}, field, {})
    assert [(i["part"], i["label"], i["note"]) for i in files] == [
        ("Inspection", "Door", "file replaced"), ("Wrap-up", "end.gone", "file replaced")]
    checks = changes._items({**who, "by": None, "kind": "key_checks_changed", "keys": [],
                             "changes": {"check.acc": ["", "Repainted"],
                                         "check.gone": ["Old", None]}}, field, {"acc": "Accident"})
    assert [(i["label"], i["old"], i["new"], i["by"]) for i in checks] == [
        ("Accident", None, "Repainted", "The system"), ("gone", "Old", None, "The system")]
    plain = changes._items({**who, "kind": "edited", "keys": [],
                            "changes": {"customer_name": ["A", "B"]}}, field, {})
    assert plain[0]["part"] == "Booking" and plain[0]["label"] == "customer_name"


def test_only_what_came_after_the_pdf_and_at_most_fifty(renv, settings, monkeypatch):  # noqa: F811
    set_template(renv)
    b = complete_job(renv, settings=settings)
    r = Report.objects.get(booking_id=b["id"])
    from apps.bookings.models import Booking

    booking = Booking.objects.get(pk=b["id"])
    assert changes.since_report(booking, renv.ops_user, r) == []          # not out of date
    r.stale = True
    made = r.generated_at
    assert made is not None
    after = (made + timedelta(minutes=5)).isoformat()
    before = (made - timedelta(minutes=5)).isoformat()
    many: list[dict] = [{"kind": "edited", "by": None, "at": after, "keys": [],
             "changes": {f"k{i}": [None, i] for i in range(30)}}] * 2
    rows = [{"kind": "report_downloaded", "by": None, "at": after, "changes": {}, "keys": []},
            *many,
            {"kind": "edited", "by": None, "at": before, "changes": {"old": [1, 2]}, "keys": []}]
    monkeypatch.setattr(changes.activity, "for_user", lambda *_: rows)
    got = changes.since_report(booking, renv.ops_user, r)
    assert len(got) == changes.MAX_ITEMS and all(g["label"].startswith("k") for g in got)
    rows[1:] = [rows[-1]]                                       # only one from before the PDF
    assert changes.since_report(booking, renv.ops_user, r) == []
    # no inspection and no PDF time yet: nothing to list, nothing breaks
    r.generated_at = None
    assert changes.since_report(booking, renv.ops_user, r) == []
    empty = SimpleNamespace(stale=True, generated_at=r.generated_at)
    assert changes.since_report(booking, renv.ops_user, empty) == []


def test_a_review_answer_is_named_by_its_question(renv, settings, monkeypatch):  # noqa: F811
    from apps.bookings.models import Booking, BookingReview
    from apps.bookings.tests.test_scoring import publish_form
    from apps.forms.models import Form

    publish_form(renv.admin, Form.objects.get(type="review").id)
    set_template(renv)
    b = complete_job(renv, settings=settings)
    booking = Booking.objects.get(pk=b["id"])
    version = Form.objects.get(type="review").versions.get(status="published")
    BookingReview.objects.create(booking=booking, version=version, answers={})
    r = Report.objects.get(booking_id=b["id"])
    r.stale = True
    assert r.generated_at is not None
    at = (r.generated_at + timedelta(minutes=1)).isoformat()
    monkeypatch.setattr(changes.activity, "for_user", lambda *_: [
        {"kind": "review_edited", "by": None, "at": at, "keys": [],
         "changes": {"review.conveyance": [None, 120]}}])
    got = changes.since_report(Booking.objects.get(pk=b["id"]), renv.ops_user, r)
    assert [(g["part"], g["new"]) for g in got] == [("Review", "₹120")]
    monkeypatch.setattr("apps.bookings.review._inspection", lambda _b: None)
    assert changes.since_report(booking, renv.ops_user, r)[0]["part"] == "Review"


def test_the_list_needs_leave_to_see_the_bookings_history(renv, settings, monkeypatch):  # noqa: F811
    """Security review: the changes are the booking's history rows, so they follow its access."""
    from apps.bookings.models import Inspection
    from apps.reports import views

    set_template(renv)
    b = complete_job(renv, settings=settings)
    insp = Inspection.objects.get(booking_id=b["id"])
    assert renv.ops.patch(f"/api/v1/inspections/{insp.id}", {
        "answers": {"inspection": {"odometer": 77}}, "row_version": 0},
        format="json").status_code == 200
    assert renv.ops.get(f"/api/v1/bookings/{b['id']}/report").json()["changes"]
    real = views.scope_for
    monkeypatch.setattr(views, "scope_for", lambda u, k, *a: None if k == "bookings.view"
                        else real(u, k, *a))
    got = renv.ops.get(f"/api/v1/bookings/{b['id']}/report").json()
    assert got["out_of_date"] is True and got["changes"] == []
