"""Webhooks of forms filled on their own: entry.submitted / updated / archived / deleted, sent
to that form's integrations, with only the fields they let leave; nothing of a deleted entry."""
import json

from apps.entries.tests.test_entries import FIELDS, _version
from apps.forms.models import Form, FormType

from .conftest import HOOK, make


def _form():
    form = Form.objects.create(key="service_history", type=FormType.ENTRY, name="Service history",
                               entry_prefix="SH", entry_access={"ops": ["fill", "see", "edit"]})
    _version(form, 1, FIELDS)
    return form


def _sent(http):
    return [json.loads(c.request.body) for c in http.calls if c.request.url == HOOK]


def test_an_entry_form_sends_its_own_events_with_its_answers(ienv, http):
    form = _form()
    for event in ("entry.submitted", "entry.updated", "entry.archived", "entry.deleted"):
        make(ienv, form.pk, event=event, fields=["customer_name"])
    admin = ienv.admin
    url = f"/api/v1/entry-forms/{form.pk}/entries"
    draft = admin.post(url, {"answers": {"customer_name": "Karan"}, "submit": False},
                       format="json").json()
    assert _sent(http) == []                                  # a draft never leaves
    e = admin.patch(f"/api/v1/entries/{draft['id']}", {"answers": {
        "registration_no": "DL1", "amount": 999}, "submit": True,
        "row_version": draft["row_version"]}, format="json").json()
    admin.patch(f"/api/v1/entries/{e['id']}", {"answers": {"amount": 5},
                "row_version": e["row_version"]}, format="json")
    admin.delete(f"/api/v1/entries/{e['id']}")
    bodies = _sent(http)
    assert [b["event"] for b in bodies] == ["entry.submitted", "entry.updated", "entry.deleted"]
    submitted, updated, deleted = bodies
    assert submitted["form"] == "service_history" and submitted["entry"]["entry_id"] == "SH0001"
    assert submitted["data"] == {"entry": {"customer_name": "Karan"}}     # only fields allowed
    assert updated["changed_keys"] == ["amount"]
    assert deleted["entry"] == {"id": e["id"], "entry_id": "SH0001"} and "data" not in deleted


def test_a_custom_body_reads_entry_answers_and_facts(ienv, http):
    form = _form()
    make(ienv, form.pk, event="entry.submitted", body_mode="custom",
         body={"id": "{{record.entry_id}}", "who": "{{record.filled_by}}",
               "name": "{{entry.customer_name}}"})
    r = ienv.admin.post(f"/api/v1/entry-forms/{form.pk}/entries", {
        "answers": {"customer_name": "Meera", "registration_no": "X", "amount": 1},
        "submit": True}, format="json")
    assert r.status_code == 201, r.json()
    [body] = _sent(http)
    assert body["id"] == "SH0001" and body["name"] == "Meera" and body["who"]


def test_booking_events_never_reach_an_entry_form(ienv):
    form = _form()
    bad = ienv.admin.post("/api/v1/integrations", {"form": form.pk, "name": "x", "url": HOOK,
                                                   "event": "booking.created"}, format="json")
    assert bad.json()["code"] == "INVALID_EVENT"
    refs = {x["ref"] for x in ienv.admin.get(
        f"/api/v1/integrations/catalogue?form={form.pk}&event=entry.submitted").json()}
    assert {"record.entry_id", "entry.customer_name", "event.name"} <= refs
    assert not any(r.startswith(("job.", "booking.")) for r in refs)
