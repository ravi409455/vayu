"""Entries of forms filled on their own: who may do what, drafts, numbers, edits on the newest
version (answers never lost), archive and delete."""
from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.entries.models import Entry, EntryActivity
from apps.forms.models import Field, Form, FormType, FormVersion, Page, Section

FIELDS = [("customer_name", "short_text", False), ("registration_no", "short_text", True),
          ("amount", "currency", True)]


def _version(form, number, fields):
    v = FormVersion.objects.create(form=form, number=number)
    page = Page.objects.create(version=v, title="Page 1", order=0)
    sec = Section.objects.create(version=v, page=page, title="Order", order=0)
    for i, (key, typ, req) in enumerate(fields):
        Field.objects.create(version=v, section=sec, key=key, label=key.replace("_", " ").title(),
                             type=typ, required=req, order=i)
    FormVersion.objects.filter(pk=v.pk).update(status="published")
    return v


@pytest.fixture
def ev(make_user):
    form = Form.objects.create(key="service_history", type=FormType.ENTRY, name="Service history",
                               entry_prefix="SH", entry_access={"ops": ["fill", "see", "edit",
                                                                        "archive"]})
    _version(form, 1, FIELDS)
    users = {r: make_user(r) for r in ("admin", "ops", "expert")}
    users["ops2"] = make_user("ops")

    def client(name):
        c = APIClient()
        c.force_authenticate(users[name])
        return c

    return SimpleNamespace(form=form, users=users, client=client)


FULL = {"customer_name": "Karan", "registration_no": "DL3C7710", "amount": 999}


def new(ev, who="ops", answers=None, submit=True):
    return ev.client(who).post(f"/api/v1/entry-forms/{ev.form.pk}/entries",
                               {"answers": FULL if answers is None else answers,
                                "submit": submit}, format="json")


def test_a_draft_takes_no_number_and_numbers_run_on_without_gaps(ev):
    d = new(ev, answers={"customer_name": "Half"}, submit=False)
    assert d.status_code == 201, d.json()
    assert d.json()["status"] == "draft" and d.json()["entry_id"] == ""
    assert new(ev).json()["entry_id"] == "SH0001"
    r = ev.client("ops").patch(f"/api/v1/entries/{d.json()['id']}",
                               {"answers": FULL, "submit": True,
                                "row_version": d.json()["row_version"]}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["entry_id"] == "SH0002"


def test_a_draft_may_leave_required_questions_but_a_submit_may_not(ev):
    assert new(ev, answers={"customer_name": "x"}, submit=False).status_code == 201
    r = new(ev, answers={"customer_name": "x"})
    assert r.status_code == 400
    assert set(r.json()["errors"]) == {"registration_no", "amount"}


def test_a_draft_is_private_to_its_maker(ev):
    d = new(ev, answers={}, submit=False).json()
    assert ev.client("ops2").get(f"/api/v1/entries/{d['id']}").status_code == 404
    assert ev.client("admin").get(f"/api/v1/entries/{d['id']}").status_code == 404
    drafts = ev.client("admin").get(f"/api/v1/entry-forms/{ev.form.pk}/entries?status=draft")
    assert drafts.json()["results"] == []


def test_experts_never_see_entry_forms(ev):
    new(ev)
    assert ev.client("expert").get("/api/v1/entry-forms").json() == []
    assert new(ev, who="expert").status_code == 403


def test_ops_see_only_what_the_form_gives_them(ev):
    mine = new(ev).json()
    theirs = new(ev, who="ops2").json()
    Form.objects.filter(pk=ev.form.pk).update(ops_see="own")
    listed = ev.client("ops").get(f"/api/v1/entry-forms/{ev.form.pk}/entries").json()["results"]
    assert [e["id"] for e in listed] == [mine["id"]]
    assert ev.client("ops").get(f"/api/v1/entries/{theirs['id']}").status_code == 404


def test_fill_alone_still_lets_ops_open_their_own_entries(ev):
    Form.objects.filter(pk=ev.form.pk).update(entry_access={"ops": ["fill"]})
    mine = new(ev).json()
    theirs = new(ev, who="admin").json()
    assert ev.client("ops").get(f"/api/v1/entries/{mine['id']}").status_code == 200
    assert ev.client("ops").get(f"/api/v1/entries/{theirs['id']}").status_code == 404
    r = ev.client("ops").patch(f"/api/v1/entries/{mine['id']}",
                               {"answers": {"amount": 1}, "row_version": mine["row_version"]},
                               format="json")
    assert r.status_code == 403 and r.json()["code"] == "ENTRY_NOT_ALLOWED"


def test_an_edit_is_logged_with_its_old_and_new_value(ev):
    e = new(ev).json()
    r = ev.client("admin").patch(f"/api/v1/entries/{e['id']}",
                                 {"answers": {"amount": 1499}, "row_version": e["row_version"]},
                                 format="json")
    assert r.status_code == 200, r.json()
    log = ev.client("ops").get(f"/api/v1/entries/{e['id']}/activity").json()
    assert log[0]["kind"] == "edited" and log[0]["changes"] == {"amount": [999, 1499]}
    stale = ev.client("ops").patch(f"/api/v1/entries/{e['id']}",
                                   {"answers": {"amount": 5}, "row_version": e["row_version"]},
                                   format="json")
    assert stale.status_code == 409 and stale.json()["code"] == "STALE_ENTRY"


def test_a_removed_question_keeps_its_answer_archived_and_brings_it_back(ev):
    e = new(ev).json()
    _version(ev.form, 2, [f for f in FIELDS if f[0] != "customer_name"])
    r = ev.client("ops").patch(f"/api/v1/entries/{e['id']}",
                               {"answers": {"amount": 5}, "row_version": e["row_version"]},
                               format="json")
    assert r.status_code == 200, r.json()
    assert "customer_name" not in r.json()["answers"]
    row = Entry.objects.get(pk=e["id"])
    assert row.archived_answers["customer_name"]["value"] == "Karan"
    assert row.archived_answers["customer_name"]["label"] == "Customer Name"
    assert row.archived_answers["customer_name"]["version"] == 1
    kinds = [x["kind"] for x in ev.client("ops").get(f"/api/v1/entries/{e['id']}/activity").json()]
    assert "answer_archived" not in kinds                                 # Admin only
    admin = ev.client("admin").get(f"/api/v1/entries/{e['id']}/activity").json()
    assert any(x["kind"] == "answer_archived" for x in admin)
    _version(ev.form, 3, FIELDS)                                          # the question is back
    r = ev.client("ops").patch(f"/api/v1/entries/{e['id']}",
                               {"answers": {"amount": 6}, "row_version": r.json()["row_version"]},
                               format="json")
    assert r.json()["answers"]["customer_name"] == "Karan"


def test_an_edit_that_sends_back_a_removed_questions_answer_still_saves(ev):
    """The web and the phone send every answer they loaded; one to a question the form dropped
    is archived on the server, never a reason to refuse the save."""
    e = new(ev).json()
    _version(ev.form, 2, [f for f in FIELDS if f[0] != "customer_name"])
    r = ev.client("ops").patch(f"/api/v1/entries/{e['id']}",
                               {"answers": {**FULL, "amount": 5}, "row_version": e["row_version"]},
                               format="json")
    assert r.status_code == 200, r.json()
    assert Entry.objects.get(pk=e["id"]).archived_answers["customer_name"]["value"] == "Karan"


def test_an_answer_sent_empty_is_cleared(ev):
    e = new(ev).json()
    r = ev.client("ops").patch(f"/api/v1/entries/{e['id']}",
                               {"answers": {**FULL, "customer_name": None},
                                "row_version": e["row_version"]}, format="json")
    assert r.status_code == 200 and "customer_name" not in r.json()["answers"]


def test_an_edit_must_answer_a_new_required_question(ev):
    e = new(ev).json()
    _version(ev.form, 2, [*FIELDS, ("order_type", "short_text", True)])
    r = ev.client("ops").patch(f"/api/v1/entries/{e['id']}",
                               {"answers": {"amount": 5}, "row_version": e["row_version"]},
                               format="json")
    assert r.status_code == 400 and "order_type" in r.json()["errors"]


def test_archive_makes_it_read_only_until_restored(ev):
    e = new(ev).json()
    a = ev.client("ops").post(f"/api/v1/entries/{e['id']}/archive",
                              {"row_version": e["row_version"]}, format="json")
    assert a.status_code == 200 and a.json()["status"] == "archived"
    edit = ev.client("ops").patch(f"/api/v1/entries/{e['id']}", {"answers": {"amount": 1},
                                  "row_version": a.json()["row_version"]}, format="json")
    assert edit.status_code == 409 and edit.json()["code"] == "ENTRY_ARCHIVED"
    url = f"/api/v1/entry-forms/{ev.form.pk}/entries"
    assert ev.client("ops").get(url).json()["results"] == []
    assert len(ev.client("ops").get(url + "?status=archived").json()["results"]) == 1
    back = ev.client("ops").post(f"/api/v1/entries/{e['id']}/restore",
                                 {"row_version": a.json()["row_version"]}, format="json")
    assert back.json()["status"] == "submitted"


def test_a_switched_off_form_is_read_only(ev):
    e = new(ev).json()
    Form.objects.filter(pk=ev.form.pk).update(is_active=False)
    assert ev.client("ops").get(f"/api/v1/entries/{e['id']}").status_code == 200
    assert new(ev).json()["code"] == "ENTRY_FORM_OFF"
    assert ev.client("admin").delete(f"/api/v1/entries/{e['id']}").status_code == 409


def test_delete_needs_its_own_permission_and_is_audited(ev):
    e = new(ev).json()
    assert ev.client("ops").delete(f"/api/v1/entries/{e['id']}").status_code == 403
    assert ev.client("admin").delete(f"/api/v1/entries/{e['id']}").status_code == 204
    assert not Entry.objects.filter(pk=e["id"]).exists()
    assert not EntryActivity.objects.filter(entry_id=e["id"]).exists()
    assert AuditLog.objects.filter(action="entry.delete", summary__contains="SH0001").exists()


def test_search_finds_the_entry_id_and_text_answers_but_not_question_keys(ev):
    new(ev)
    url = f"/api/v1/entry-forms/{ev.form.pk}/entries?q="
    assert len(ev.client("ops").get(url + "sh0001").json()["results"]) == 1
    assert len(ev.client("ops").get(url + "karan").json()["results"]) == 1
    assert ev.client("ops").get(url + "registration").json()["results"] == []


def test_the_date_filter_reads_the_submit_day_as_the_list_shows(ev):
    from datetime import timedelta

    from django.utils import timezone

    e = new(ev).json()
    Entry.objects.filter(pk=e["id"]).update(created_at=timezone.now() - timedelta(days=9))
    day = timezone.localdate().isoformat()
    url = f"/api/v1/entry-forms/{ev.form.pk}/entries?from={day}&to={day}"
    assert [x["id"] for x in ev.client("ops").get(url).json()["results"]] == [e["id"]]


def test_the_forms_list_counts_entries_and_my_drafts(ev):
    new(ev)
    new(ev, answers={}, submit=False)
    [f] = ev.client("ops").get("/api/v1/entry-forms").json()
    assert (f["entries"], f["my_drafts"], f["can"]["delete"]) == (1, 1, False)
    assert f["allow_clone"] is False  # the phone and web show Clone from this


def test_an_entry_form_never_shows_up_among_booking_forms(ev):
    """Inspection types and the bookings answer filter list only booking forms."""
    keys = [t["key"] for t in ev.client("ops").get("/api/v1/inspection-types").json()]
    assert "service_history" not in keys
    fields = ev.client("admin").get("/api/v1/bookings/answer-fields").json()
    assert not any(f.get("form") == ev.form.pk or "entry." in str(f) for f in fields)


def test_an_entry_form_rule_may_read_only_its_own_answers(ev):
    from apps.forms.rules import validate_version

    v = ev.form.versions.get(number=1)
    Field.objects.filter(version=v, key="amount").update(
        show_if={"==": [{"var": "booking.city"}, "Delhi"]})
    codes = {(i.code, i.ref) for i in validate_version(v)}
    assert ("UNKNOWN_FIELD", "booking.city") in codes


def test_the_entries_list_costs_the_same_queries_for_1_or_5_entries(ev):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    url, c = f"/api/v1/entry-forms/{ev.form.pk}/entries", ev.client("ops")
    new(ev)
    with CaptureQueriesContext(connection) as one:
        c.get(url)
    for _ in range(4):
        new(ev)
    with CaptureQueriesContext(connection) as five:
        assert len(c.get(url).json()["results"]) == 5
    assert len(five) == len(one)


def test_filters_by_answer_and_by_who_filled_it(ev):
    import json

    v = _version(ev.form, 2, FIELDS)                  # a new version with one choice question
    FormVersion.objects.filter(pk=v.pk).update(status="draft")
    Field.objects.create(version=v, section=Section.objects.get(version=v), key="status",
                         label="Status", type="single_choice", order=9,
                         config={"options": [{"key": "ordered", "label": "Ordered"},
                                             {"key": "delivered", "label": "Delivered"}]})
    FormVersion.objects.filter(pk=v.pk).update(status="published")
    a = new(ev, answers={**FULL, "status": "ordered"}).json()
    b = new(ev, who="ops2", answers={**FULL, "status": "delivered"}).json()
    c = new(ev, answers=FULL).json()
    url = f"/api/v1/entry-forms/{ev.form.pk}/entries"
    ids = lambda q: {e["id"] for e in ev.client("admin").get(url + q).json()["results"]}  # noqa: E731
    pick = lambda pairs: "?answers=" + json.dumps(pairs)  # noqa: E731
    assert ids(pick([["status", "ordered"]])) == {a["id"]}
    assert ids(pick([["status", "ordered,delivered"]])) == {a["id"], b["id"]}
    assert ids(pick([["status", "__none__"]])) == {c["id"]}
    assert ids(f"?by={ev.users['ops2'].pk}") == {b["id"]}
    assert ev.client("admin").get(url + "?by=²").json()["code"] == "BAD_FILTER"
    bad = ev.client("admin").get(url + pick([["status", "lost"]]))
    assert bad.status_code == 400 and bad.json()["code"] == "BAD_FILTER"
    f = ev.client("admin").get(f"/api/v1/entry-forms/{ev.form.pk}/filters").json()
    assert [q["field"] for q in f["answers"]] == ["status"]
    assert {p["id"] for p in f["people"]} == {ev.users["ops"].pk, ev.users["ops2"].pk}


def test_each_person_keeps_their_own_columns(ev):
    url = f"/api/v1/entry-forms/{ev.form.pk}/my-columns"
    assert ev.client("ops").get(url).json() == {"keys": []}
    r = ev.client("ops").put(url, {"keys": ["amount", "customer_name"]}, format="json")
    assert r.status_code == 200, r.json()
    assert ev.client("ops").get(url).json() == {"keys": ["amount", "customer_name"]}
    assert ev.client("ops2").get(url).json() == {"keys": []}               # someone else's own
    bad = ev.client("ops").put(url, {"keys": ["nope"]}, format="json")
    assert bad.status_code == 400 and bad.json()["code"] == "INVALID_COLUMNS"
    assert ev.client("expert").get(url).status_code == 403


def test_export_gives_the_filtered_entries_with_the_chosen_columns(ev):
    import io

    import openpyxl

    new(ev)
    new(ev, who="ops2", answers={**FULL, "customer_name": "Meera"})
    url = (f"/api/v1/entry-forms/{ev.form.pk}/export?columns=customer_name,amount"
           f"&by={ev.users['ops2'].pk}")
    r = ev.client("ops").get(url)
    assert r.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
    rows = [[c.value for c in row] for row in ws.iter_rows()]
    assert rows[0] == ["Entry", "Customer Name", "Amount", "Filled by", "Submitted"]
    assert len(rows) == 2 and rows[1][:3] == ["SH0002", "Meera", "999"]   # a plain number, as in Reports
    assert AuditLog.objects.filter(action="entries.exported").exists()
    bad = ev.client("ops").get(f"/api/v1/entry-forms/{ev.form.pk}/export?columns=nope")
    assert bad.json()["code"] == "INVALID_COLUMNS"
    assert ev.client("expert").get(url).status_code == 403
