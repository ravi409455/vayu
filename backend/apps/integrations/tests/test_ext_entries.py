"""The outside API writes entries of a form filled on its own: created submitted and checked like
a submit on the web (a missing required answer is a 400), edited and deleted (for good) by entry
ID; each needs its operation on the form (create, read, update, delete)."""
import pytest

from apps.entries.models import Entry
from apps.entries.tests.test_entries import FIELDS, _version
from apps.forms.models import Form, FormType

from .test_apikeys import ENTRY, client, new_key

pytestmark = pytest.mark.django_db


@pytest.fixture
def form():
    f = Form.objects.create(key="service_history", type=FormType.ENTRY, name="Service history",
                            entry_prefix="SH")
    _version(f, 1, FIELDS)
    return f


FULL = {"customer_name": "Karan", "registration_no": "DL1", "amount": 999}


def test_a_key_creates_a_submitted_entry_and_edits_it_by_entry_id(ienv, form):
    c = client(new_key(ienv, {"forms": {"service_history": ENTRY}}))
    r = c.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["entry"]["entry_id"] == "SH0001" and r.json()["entry"]["status"] == "submitted"
    e = c.patch("/api/v1/ext/entries/SH0001", {"answers": {"amount": 1499}}, format="json")
    assert e.status_code == 200, e.json()
    assert e.json()["data"]["amount"] == 1499
    stale = c.patch("/api/v1/ext/entries/SH0001", {"answers": {"amount": 1},
                    "row_version": r.json()["row_version"]}, format="json")
    assert stale.status_code == 409 and stale.json()["code"] == "STALE_ENTRY"


def test_a_missing_required_answer_is_a_400(ienv, form):
    c = client(new_key(ienv, {"forms": {"service_history": ENTRY}}))
    r = c.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": {"customer_name": "x"}},
               format="json")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_ANSWERS"
    assert not Entry.objects.exists()


def test_a_key_creates_only_with_create_on_its_form(ienv, form):
    narrow = client(new_key(ienv, {"forms": {"service_history": ["read", "update"]}}))
    r = narrow.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"    # no Create
    full = client(new_key(ienv, {"forms": {"service_history": ENTRY}}))
    full.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    other = client(new_key(ienv))                      # the booking form only
    assert other.get("/api/v1/ext/entries/SH0001").status_code == 404
    assert other.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL},
                      format="json").status_code == 403


def test_answers_must_be_an_object(ienv, form):
    c = client(new_key(ienv, {"forms": {"service_history": ENTRY}}))
    assert c.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": [1]},
                  format="json").status_code == 400
    c.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    assert c.patch("/api/v1/ext/entries/SH0001", {"answers": "x"},
                   format="json").status_code == 400


def test_read_only_may_read_but_not_edit_and_a_non_entry_form_is_not_found(ienv, form):
    ENTRY_KEY = client(new_key(ienv, {"forms": {"service_history": ENTRY}}))
    ENTRY_KEY.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    ro = client(new_key(ienv, {"forms": {"service_history": ["read"]}}))
    assert ro.get("/api/v1/ext/entries/SH0001").status_code == 200
    r = ro.patch("/api/v1/ext/entries/SH0001", {"answers": {"amount": 1}}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"
    # the booking form is not a form filled on its own: not found, whatever the key may do
    booking = Form.objects.get(type=FormType.BOOKING)
    r = client(new_key(ienv)).post(f"/api/v1/ext/forms/{booking.pk}/entries",
                                   {"answers": FULL}, format="json")
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"



def test_a_key_deletes_an_entry_only_with_delete_on_its_form(ienv, form):
    from apps.accounts.models import AuditLog

    writer = client(new_key(ienv, {"forms": {"service_history": ENTRY}}))
    writer.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    r = writer.delete("/api/v1/ext/entries/SH0001")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE"    # no Delete
    assert client(new_key(ienv)).delete("/api/v1/ext/entries/SH0001").status_code == 404
    deleter = client(new_key(ienv, {"forms": {"service_history": ["read", "delete"]}}))
    assert deleter.delete("/api/v1/ext/entries/SH0001").status_code == 204
    assert not Entry.objects.exists()
    by_key = AuditLog.objects.get(action="api.entry.delete")
    assert "via API key" in by_key.summary and "SH0001" in by_key.summary
    assert deleter.delete("/api/v1/ext/entries/SH0001").status_code == 404   # already gone


def test_an_entry_of_a_switched_off_form_is_not_deleted(ienv, form):
    c = client(new_key(ienv, {"forms": {"service_history": ENTRY + ["delete"]}}))
    c.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    Form.objects.filter(pk=form.pk).update(is_active=False)
    r = c.delete("/api/v1/ext/entries/SH0001")
    assert r.status_code == 409 and r.json()["code"] == "ENTRY_FORM_OFF"
    assert Entry.objects.count() == 1


def test_a_draft_is_not_found_and_a_delete_tells_integrations(ienv, form, monkeypatch):
    from apps.entries import services as entries
    from apps.integrations.apikeys import service_user

    sent = []
    monkeypatch.setattr(entries.events, "emit", lambda name, **kw: sent.append(name))
    c = client(new_key(ienv, {"forms": {"service_history": ENTRY + ["delete"]}}))
    draft = entries.save(service_user(), form, None, {"customer_name": "x"})
    assert c.delete(f"/api/v1/ext/entries/{draft.id}").status_code == 404    # a draft: never
    c.post(f"/api/v1/ext/forms/{form.pk}/entries", {"answers": FULL}, format="json")
    assert c.delete("/api/v1/ext/entries/SH0001").status_code == 204
    assert "entry.deleted" in sent
