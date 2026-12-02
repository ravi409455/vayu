"""Reports (owner, 2026-12-02): templates of booking columns, downloaded as a formatted Excel
file for a span of inspection dates. Admin only by default; never experts; a person only gets
what they may see."""
import io
import uuid
from datetime import date, datetime

import openpyxl
import pytest

from apps.accounts.models import AuditLog, RolePermission
from apps.bookings.models import Booking
from apps.bookings.tests.test_review import ANSWERS, completed, save
from apps.bookings.tests.test_scoring import publish_form
from apps.exports.models import ReportTemplate
from apps.forms.models import Form

pytestmark = pytest.mark.django_db
URL = "/api/v1/report-templates"
OCTOBER = {"date_from": "2026-10-01", "date_to": "2026-10-31"}
COLUMNS = [
    {"ref": "booking.assigned_expert", "header": "Engineer"},
    {"ref": "booking.booking_id", "header": "Booking ID"},
    {"ref": "booking.inspection_date"},
    {"ref": "sys.created_at", "header": "Created At"},
    {"ref": "booking.city"},
    {"ref": "review.tshirt", "header": "T-Shirt Bonus"},
    {"ref": "review.conveyance"},
    {"ref": "review.total_fee", "header": "Total Inspection Fee"},
]


@pytest.fixture
def renv(env):
    """A published Review, two completed bookings (one reviewed) and one cancelled."""
    publish_form(env.admin, Form.objects.get(type="review").id)
    env.a, env.b = completed(env), completed(env)
    assert save(env.ops, env.a, {**ANSWERS, "approved": True}).status_code == 200
    env.cancelled = completed(env)
    Booking.objects.filter(pk=env.cancelled["id"]).update(stage="cancelled")
    return env


def make(client, **over):
    body = {"name": "Expert payout", "columns": COLUMNS, "filters": {"stage": "completed"},
            "sort": ["booking.booking_id"], **over}
    return client.post(URL, body, format="json")


def sheet(r) -> list[list]:
    assert r.status_code == 200, r.content[:300]
    ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
    return [[c.value for c in row] for row in ws.iter_rows()]


def test_admin_builds_a_report_and_downloads_it_as_formatted_excel(renv):
    t = make(renv.admin).json()
    assert t["columns"][2] == {"ref": "booking.inspection_date", "header": "Date",
                               "type": "date"}                  # the question's own name and type
    assert [c["type"] for c in t["columns"]][-3:] == ["yes_no", "money", "money"]
    r = renv.admin.get(f"{URL}/{t['id']}/download", OCTOBER)
    assert r["Content-Type"].startswith("application/vnd.openxmlformats")
    assert "Expert payout_01-10-2026_to_31-10-2026.xlsx" in r["Content-Disposition"]
    rows = sheet(r)
    assert rows[0] == ["Engineer", "Booking ID", "Date", "Created At", "City", "T-Shirt Bonus",
                       "Conveyance", "Total Inspection Fee"]
    ids = sorted([renv.a["booking_id"], renv.b["booking_id"]])          # cancelled: filtered out
    assert [r[1] for r in rows[1:3]] == ids
    a = next(r for r in rows if r[1] == renv.a["booking_id"])
    assert a[0] == renv.expert_user.name or renv.expert_user.username   # a person by name
    assert a[2] == datetime(2026, 10, 14) and isinstance(a[3], datetime)  # real Excel dates
    assert (a[4], a[5], a[6], a[7]) == ("Delhi", "Yes", 120, 220)         # labels, numbers
    b = next(r for r in rows if r[1] == renv.b["booking_id"])
    assert b[5:] == [None, None, None]                                    # not reviewed: blank
    assert rows[3][0] == "Total" and rows[3][7] == 220 and rows[3][6] == 120
    ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref
    row_a = next(c.row for c in ws["B"] if c.value == renv.a["booking_id"])
    assert ws.cell(row_a, 8).number_format == '"₹"#,##0'
    assert ws.cell(row_a, 3).number_format == "dd-mm-yyyy"
    t = ReportTemplate.objects.get(pk=t["id"])
    assert t.last_download_by == renv.admin_user and t.last_download_at is not None
    log = AuditLog.objects.get(action="report.downloaded")
    assert log.summary == "Expert payout: 2026-10-01 to 2026-10-31, 2 bookings"


def test_the_list_says_who_made_it_and_when_it_was_last_taken(renv):
    t = make(renv.admin).json()
    renv.admin.get(f"{URL}/{t['id']}/download", OCTOBER)
    [row] = renv.admin.get(URL).json()
    assert row["created_by"] and row["last_download_by"] and len(row["columns"]) == 8
    assert renv.admin.get(f"{URL}/{t['id']}/download", {**OCTOBER, "count": "1"}).json() == {
        "bookings": 2}


def test_a_sort_and_a_header_can_be_changed_and_a_stale_edit_is_refused(renv):
    t = make(renv.admin).json()
    body = {**t, "sort": ["review.total_fee", "booking.booking_id"],
            "columns": [*t["columns"][:1], {**t["columns"][1], "header": "ID"}, *t["columns"][2:]]}
    r = renv.admin.patch(f"{URL}/{t['id']}", body, format="json")
    assert r.status_code == 200 and r.json()["columns"][1]["header"] == "ID"
    rows = sheet(renv.admin.get(f"{URL}/{t['id']}/download", OCTOBER))
    assert rows[1][1] == renv.a["booking_id"] and rows[2][7] is None      # empty cells last
    assert renv.admin.patch(f"{URL}/{t['id']}", body, format="json").json()["code"] == \
        "STALE_TEMPLATE"
    assert renv.admin.delete(f"{URL}/{t['id']}").status_code == 204
    assert AuditLog.objects.filter(action__startswith="report_template.").count() == 3


@pytest.mark.parametrize("over,code", [
    ({"name": " "}, "INVALID_TEMPLATE"),
    ({"columns": []}, "INVALID_TEMPLATE"),
    ({"columns": [{"ref": "booking.nope"}]}, "INVALID_COLUMN"),
    ({"columns": [{"ref": "booking.city"}, {"ref": "booking.city"}]}, "INVALID_COLUMN"),
    ({"columns": [{"ref": "booking.city", "type": "links"}]}, "INVALID_COLUMN"),
    ({"columns": [{"ref": "start.selfie", "type": "text"}]}, "INVALID_COLUMN"),
    ({"columns": [{"ref": "booking.city", "type": "colour"}]}, "INVALID_COLUMN"),
    ({"columns": [{"ref": "booking.city", "header": "x" * 101}]}, "INVALID_COLUMN"),
    ({"filters": {"date_from": "2026-01-01"}}, "INVALID_FILTERS"),
    ({"filters": {"stage": 3}}, "INVALID_FILTERS"),
    ({"filters": {"stage": "flying"}}, "INVALID_FILTERS"),
    ({"filters": []}, "INVALID_FILTERS"),
    ({"sort": ["booking.customer_name"]}, "INVALID_SORT"),
    ({"sort": "booking.city"}, "INVALID_SORT"),
])
def test_a_template_is_checked(renv, over, code):
    r = make(renv.admin, **over)
    assert r.status_code == 400 and r.json()["code"] == code, r.json()


def test_names_are_unique_and_the_body_is_an_object(renv):
    make(renv.admin)
    assert make(renv.admin, name="expert PAYOUT").json()["code"] == "NAME_TAKEN"
    from apps.core.errors import CodedError
    from apps.exports.views import _clean

    with pytest.raises(CodedError):
        _clean(renv.admin_user, [1])


def test_files_come_as_links_valid_for_a_week(renv, settings):
    from apps.exports.columns import cell, file_links
    from apps.media.models import MediaAsset

    b = Booking.objects.get(pk=renv.a["id"])
    m = MediaAsset.objects.create(client_uuid=uuid.uuid4(), booking=b, uploaded_by=renv.admin_user,
                                  field_key="selfie", kind="photo", content_type="image/jpeg",
                                  sha256="0" * 64, size=1, status="verified",
                                  key="x/selfie.jpg")
    links = file_links([[str(m.id), "not-a-uuid"], None])
    assert list(links) == [str(m.id)] and "selfie.jpg" in links[str(m.id)]
    assert cell("links", None, [str(m.id)], None, links) == links[str(m.id)]  # type: ignore[arg-type]
    assert file_links([None, []]) == {}


def test_column_types_turn_text_into_numbers_dates_and_yes_no():
    from apps.exports.columns import Names, cell

    names = Names()
    assert cell("money", None, "₹1,299", names, {}) == 1299.0
    assert cell("number", None, True, names, {}) is None
    assert cell("number", None, "abc", names, {}) is None
    assert cell("date", None, "2026-10-14T10:00:00+05:30", names, {}) == date(2026, 10, 14)
    assert cell("date", None, "", names, {}) is None
    assert cell("datetime", None, "2026-10-14T04:30:00+00:00", names, {}) == datetime(
        2026, 10, 14, 10, 0)
    assert cell("datetime", None, "bad", names, {}) is None
    assert cell("datetime", None, 5, names, {}) is None
    assert cell("yes_no", None, "yes", names, {}) == "Yes"
    assert cell("yes_no", None, False, names, {}) == "No"
    assert cell("yes_no", None, None, names, {}) is None
    assert cell("text", None, 4.5, names, {}) == "4.5"


def test_who_may_build_and_download(renv):
    t = make(renv.admin).json()
    for client in (renv.ops, renv.expert):
        assert client.get(URL).status_code == 403
        assert client.get(f"{URL}/{t['id']}/download", OCTOBER).status_code == 403
        assert make(client, name="x").status_code == 403
    # Ops given Download only: no Review columns without Fill review, no editing
    RolePermission.objects.create(role="ops", permission="exports.download", scope="all")
    RolePermission.objects.filter(role="ops", permission="review.fill").delete()
    rows = sheet(renv.ops.get(f"{URL}/{t['id']}/download", OCTOBER))
    assert rows[0] == ["Engineer", "Booking ID", "Date", "Created At", "City"]
    assert renv.ops.get(f"{URL}/{t['id']}").status_code == 200
    assert renv.ops.patch(f"{URL}/{t['id']}", {}, format="json").status_code == 403
    assert renv.ops.get(f"{URL}/columns").status_code == 403
    # without See bookings: nothing at all
    RolePermission.objects.filter(role="ops", permission="bookings.view").delete()
    assert renv.ops.get(f"{URL}/{t['id']}/download", OCTOBER).status_code == 403


def test_someone_who_sees_only_their_own_bookings_gets_only_those(renv):
    from apps.exports.build import bookings

    t = ReportTemplate.objects.get(pk=make(renv.admin).json()["id"])
    RolePermission.objects.filter(role="ops", permission="bookings.view").update(scope="own")
    found = bookings(renv.ops_user, t, date(2026, 10, 1), date(2026, 10, 31))
    assert found == []                                   # none are assigned to this person


def test_the_range_is_checked(renv):
    t = make(renv.admin).json()
    for q in ({}, {"date_from": "2026-10-01", "date_to": "x"},
              {"date_from": "2026-10-31", "date_to": "2026-10-01"},
              {"date_from": "2025-01-01", "date_to": "2026-10-01"}):
        r = renv.admin.get(f"{URL}/{t['id']}/download", q)
        assert r.status_code == 400 and r.json()["code"] == "INVALID_RANGE", q


def test_the_columns_list_and_timing_facts_follow_permissions(renv):
    from apps.bookings.tests.test_submissions import _publish_with

    _publish_with(renv.admin, "start")
    refs = {c["ref"]: c for c in renv.admin.get(f"{URL}/columns").json()}
    assert refs["review.total_fee"]["type"] == "money" and "sys.late_minutes" in refs
    assert refs["start.selfie"]["type"] == "links" and "review.checkin_selfie" not in refs
    RolePermission.objects.create(role="ops", permission="exports.manage", scope="all")
    RolePermission.objects.filter(role="ops", permission="bookings.review_timing").delete()
    RolePermission.objects.filter(role="ops", permission="submissions.view").delete()
    ops = {c["ref"] for c in renv.ops.get(f"{URL}/columns").json()}
    assert "sys.late_minutes" not in ops and "sys.stage" in ops
    assert not {r for r in ops if r.startswith(("start.", "inspection.", "end."))}


def test_every_part_and_fact_can_be_a_column(renv):
    cols = [{"ref": r} for r in (
        "booking.inspection_date", "inspection.chassis_no", "booking.inspection_type",
        "sys.stage", "sys.expert_username", "sys.arrived_at", "sys.finished_at",
        "sys.late_minutes", "sys.duration_minutes")]
    t = make(renv.admin, columns=cols, filters={},
             sort=["booking.inspection_date", "sys.finished_at"]).json()
    Booking.objects.filter(pk=renv.b["id"]).update(conflict="TWO_EXPERTS")   # nothing counts yet
    rows = sheet(renv.admin.get(f"{URL}/{t['id']}/download", OCTOBER))[:-1]    # no Total row
    assert rows[0][:4] == ["Date", "Chassis number", "Inspection type", "Stage"]
    stages = sorted(r[3] for r in rows[1:])
    assert stages == ["Cancelled", "Completed", "Completed"]
    chassis = {r[1] for r in rows[1:]}
    assert chassis == {"MA3YPKCSKTJ273129", None}                 # the conflicted one: blank
    assert {r[4] for r in rows[1:]} == {renv.expert_user.username}
    assert all(isinstance(r[5], datetime) for r in rows[1:])      # checked in
    # Ops allowed to download see the same, through their own field access
    RolePermission.objects.create(role="ops", permission="exports.download", scope="all")
    assert sheet(renv.ops.get(f"{URL}/{t['id']}/download", OCTOBER))[0][:2] == [
        "Date", "Chassis number"]


def test_answers_read_as_people_name_them():
    from apps.accounts.models import User
    from apps.exports.columns import Names
    from apps.forms.models import Field, MasterList, MasterListItem

    MasterListItem.objects.create(list=MasterList.objects.create(key="colour", name="Colour"),
                                  key="red", label="Red")
    u = User.objects.create(username="priyanshu", name="Priyanshu", role="expert")
    n = Names()

    def f(t, **config):
        return Field(type=t, config=config)

    choice = f("single_choice", options=[{"key": "ok", "label": "OK"}])
    assert n.text(choice, "ok") == "OK" and n.text(choice, "typed") == "typed"
    assert n.text(f("multi_choice", options=[{"key": "a", "label": "A"}]), ["a", "b"]) == "A, b"
    assert n.text(f("master_list", list="colour"), "red") == "Red"
    assert n.text(f("user_picker"), u.pk) == "Priyanshu"
    assert n.text(f("form_choice"), "unknown") == "unknown"
    assert n.text(f("gps"), {"lat": 1.5, "lng": 2}) == "1.5, 2"
    assert n.text(f("date"), "2026-10-14") == "14-10-2026" and n.text(f("date"), "x") == "x"
    assert n.text(f("short_text"), ["a", "b"]) == "a, b"
    assert n.text(f("number"), 2.5) == "2.5" and n.text(f("number"), 3) == "3"
    assert n.text(None, datetime(2026, 10, 14, 4, 30).astimezone()) .endswith("AM")
    assert (n.text(None, True), n.text(None, None), n.text(None, 7)) == ("Yes", "", "7")


def test_guards_blank_what_a_person_may_not_see(renv):
    from rest_framework.exceptions import PermissionDenied

    from apps.exports.build import bookings
    from apps.exports.columns import Values, _date

    b = Booking.objects.get(pk=renv.a["id"])
    RolePermission.objects.filter(role="ops", permission="review.fill").delete()
    v = Values(renv.ops_user, [b])
    assert v.raw(b, "review.tshirt") is None                    # no Fill review
    assert v.raw(b, "start.selfie") is None                     # no check-in form in use
    assert Values(renv.admin_user, [b]).raw(b, "review.tshirt") is True
    assert _date(datetime(2026, 10, 14, 10).astimezone()) == date(2026, 10, 14)
    assert _date(date(2026, 10, 14)) == date(2026, 10, 14)
    t = ReportTemplate.objects.create(name="t", columns=[], filters={})
    RolePermission.objects.filter(role="ops", permission="bookings.view").delete()
    with pytest.raises(PermissionDenied):
        bookings(renv.ops_user, t, date(2026, 10, 1), date(2026, 10, 31))


def test_a_number_first_column_holds_its_total_and_a_hidden_sort_column_is_skipped(renv):
    t = make(renv.admin, columns=[{"ref": "review.total_fee"}, {"ref": "booking.booking_id"}],
             sort=["review.total_fee"]).json()
    rows = sheet(renv.admin.get(f"{URL}/{t['id']}/download", OCTOBER))
    assert rows[-1] == [220, None]                              # no "Total" over a number
    RolePermission.objects.create(role="ops", permission="exports.download", scope="all")
    RolePermission.objects.filter(role="ops", permission="review.fill").delete()
    assert sheet(renv.ops.get(f"{URL}/{t['id']}/download", OCTOBER))[0] == ["Booking ID"]


def test_review_fixes_sheet_names_hidden_filters_races_and_query_count(renv):
    from unittest import mock

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from apps.exports import views

    t = make(renv.admin, name="'Pay: [Oct]'").json()                  # Excel-unsafe name
    assert sheet(renv.admin.get(f"{URL}/{t['id']}/download", OCTOBER))[0][0] == "Engineer"
    # a saved answer filter Ops may not use: a clear coded refusal
    import json as j

    t2 = make(renv.admin, name="Approved", filters={
        "type": "pdi", "answers": j.dumps([["review.approved", "true"]])}).json()
    RolePermission.objects.create(role="ops", permission="exports.download", scope="all")
    RolePermission.objects.filter(role="ops", permission="review.fill").delete()
    r = renv.ops.get(f"{URL}/{t2['id']}/download", OCTOBER)
    assert r.status_code == 400 and r.json()["code"] == "INVALID_FILTERS"
    # two saves of one name at once: NAME_TAKEN, never a server error
    body = {"name": "Approved", "columns": COLUMNS[:1], "filters": {}, "sort": []}
    with mock.patch.object(views, "_clean", return_value={**body, "columns": [
            {"ref": "booking.booking_id", "header": "x", "type": "text"}]}):
        assert renv.admin.post(URL, body, format="json").json()["code"] == "NAME_TAKEN"
        r = renv.admin.patch(f"{URL}/{t['id']}", {"row_version": 0}, format="json")
        assert r.json()["code"] == "NAME_TAKEN"
    # a download's queries do not grow with its rows
    for _ in range(3):
        completed(renv)
    with CaptureQueriesContext(connection) as q:
        renv.admin.get(f"{URL}/{t['id']}/download", OCTOBER)
    assert len(q) < 40, len(q)
