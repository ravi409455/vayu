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


def test_a_label_reads_an_entry_choice_as_its_words(ienv, http):
    from apps.forms.models import Field

    form = Form.objects.create(key="service_history", type=FormType.ENTRY, name="Service history",
                               entry_prefix="SH", entry_access={"ops": ["fill", "see", "edit"]})
    _version(form, 1, [*FIELDS, ("vendor", "single_choice", False)])
    Field.objects.filter(version__form=form, key="vendor").update(config={"options": [
        {"key": "v1", "label": "Vendor 1"}, {"key": "v2", "label": "Vendor 2"}]})
    make(ienv, form.pk, event="entry.submitted", body_mode="custom",
         body={"vendor": "{{entry.vendor | label}}", "raw": "{{entry.vendor}}",
               "name": "{{entry.customer_name | label}}"})
    r = ienv.admin.post(f"/api/v1/entry-forms/{form.pk}/entries", {
        "answers": {"customer_name": "Meera", "registration_no": "X", "amount": 1,
                    "vendor": "v2"}, "submit": True}, format="json")
    assert r.status_code == 201, r.json()
    [body] = _sent(http)
    assert body == {"vendor": "Vendor 2", "raw": "v2", "name": "Meera"}


def test_booking_events_never_reach_an_entry_form(ienv):
    form = _form()
    bad = ienv.admin.post("/api/v1/integrations", {"form": form.pk, "name": "x", "url": HOOK,
                                                   "event": "booking.created"}, format="json")
    assert bad.json()["code"] == "INVALID_EVENT"
    refs = {x["ref"] for x in ienv.admin.get(
        f"/api/v1/integrations/catalogue?form={form.pk}&event=entry.submitted").json()}
    assert {"record.entry_id", "entry.customer_name", "event.name"} <= refs
    assert not any(r.startswith(("job.", "booking.")) for r in refs)


def test_without_data_with_a_pdf_link_and_a_custom_body_of_a_deleted_entry(ienv, http):
    from apps.reports.models import PdfTemplate, PdfTemplateVersion

    form = _form()
    make(ienv, form.pk, event="entry.submitted", include_data=False, include_pdf=True)
    gone = make(ienv, form.pk, event="entry.deleted", body_mode="custom",
                body={"id": "{{record.entry_id}}"})
    t = PdfTemplate.objects.create(form=form)
    PdfTemplateVersion.objects.create(template=t, number=1, status="published",
                                      definition={"pages": []})
    e = ienv.admin.post(f"/api/v1/entry-forms/{form.pk}/entries", {"answers": {
        "customer_name": "Karan", "registration_no": "DL1", "amount": 1}, "submit": True},
        format="json").json()
    ienv.admin.delete(f"/api/v1/entries/{e['id']}")
    submitted, deleted = _sent(http)
    assert "data" not in submitted and "/api/v1/l/pdf/entry:" in submitted["pdf_url"]
    assert deleted == {"id": "SH0001"}                       # nothing of a deleted entry leaves
    # an entry gone before its delivery went: its ID, and nothing else
    from apps.integrations import values
    from apps.integrations.models import Delivery

    d = Delivery.objects.create(integration_id=gone["id"], event="entry.submitted",
                                context={"entry": e["id"], "entry_id": "SH0001"})
    r = values.Resolver(d, "send", {})
    assert r.get("record.entry_id") == "SH0001" and r.get("record.filled_by") is None


def test_the_test_button_of_an_entry_form_sends_made_up_values(ienv, http):
    form = _form()
    i = make(ienv, form.pk, event="entry.submitted", fields=["customer_name"])
    out = ienv.admin.post(f"/api/v1/integrations/{i['id']}/test", {}, format="json")
    assert out.status_code == 200, out.json()
    [body] = _sent(http)
    assert body["form"] == "service_history" and set(body["data"]["entry"]) == {"customer_name"}
    bare = make(ienv, form.pk, event="entry.updated", include_data=False)
    ienv.admin.post(f"/api/v1/integrations/{bare['id']}/test", {}, format="json")
    assert "data" not in _sent(http)[-1]                     # answers only when asked for
