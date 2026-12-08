"""Files on entries (forms filled on their own): uploaded to the entry, named by its answers
only when they are its own, readable as the entry is, gone with it, and purged like a booking's."""
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.entries.models import Entry
from apps.entries.tests.test_entries import _version
from apps.forms.models import Form, FormType
from apps.media import storage
from apps.media.models import MediaAsset

from .conftest import initiate_body, jpeg, put_parts

FIELDS = [("registration_no", "short_text", True), ("report_photo", "photo", False)]


@pytest.fixture
def fenv(make_user):
    form = Form.objects.create(key="sh", type=FormType.ENTRY, name="Service history",
                               entry_prefix="SH",
                               entry_access={"ops": ["fill", "see", "edit"]}, ops_see="own")
    _version(form, 1, FIELDS)
    users = {"ops": make_user("ops"), "ops2": make_user("ops"), "admin": make_user("admin")}

    def client(name):
        c = APIClient()
        c.force_authenticate(users[name])
        return c

    return SimpleNamespace(form=form, client=client)


def _draft(fenv, who="ops"):
    r = fenv.client(who).post(f"/api/v1/entry-forms/{fenv.form.pk}/entries",
                              {"answers": {}, "submit": False}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _upload(fenv, entry_id, settings, who="ops"):
    data = jpeg()
    body = {**initiate_body(None, data, field_key="report_photo"), "entry": entry_id}
    body.pop("booking")
    c = fenv.client(who)
    r = c.post("/api/v1/media/initiate", body, format="json")
    assert r.status_code == 201, r.json()
    init = r.json()
    done = c.post(f"/api/v1/media/{init['id']}/complete",
                  {"parts": put_parts(init, data, settings)}, format="json")
    assert done.status_code == 200, done.json()
    return init["id"]


def _submit(fenv, d, photo, who="ops"):
    return fenv.client(who).patch(
        f"/api/v1/entries/{d['id']}", {"answers": {"registration_no": "DL1", "report_photo":
                                                   [photo]},
                                       "row_version": d["row_version"], "submit": True},
        format="json")


def test_a_photo_uploaded_to_a_draft_is_kept_by_its_submit(fenv, settings):
    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    a = MediaAsset.objects.get(pk=photo)
    assert a.entry_id is not None and a.booking_id is None
    assert a.key.startswith(f"entries/{d['id']}/") and a.status == "verified"
    r = _submit(fenv, d, photo)
    assert r.status_code == 200, r.json()
    assert r.json()["answers"]["report_photo"] == [photo]


def test_an_answer_may_name_only_this_entrys_own_files(fenv, settings):
    other = _draft(fenv)
    photo = _upload(fenv, other["id"], settings)
    r = _submit(fenv, _draft(fenv), photo)
    assert r.status_code == 400 and r.json()["code"] == "UNKNOWN_MEDIA"


def test_only_who_may_change_the_entry_uploads_to_it_and_only_who_sees_it_opens_files(
        fenv, settings):
    d = _draft(fenv)
    body = {**initiate_body(None, jpeg(), field_key="report_photo"), "entry": d["id"]}
    body.pop("booking")
    assert fenv.client("ops2").post("/api/v1/media/initiate", body,
                                    format="json").status_code == 403      # someone's draft
    photo = _upload(fenv, d["id"], settings)
    _submit(fenv, d, photo)
    assert fenv.client("ops").get(f"/api/v1/media/{photo}/url").status_code == 200
    assert fenv.client("ops2").get(f"/api/v1/media/{photo}/url").status_code == 403  # own only
    assert fenv.client("admin").get(f"/api/v1/media/{photo}/url").status_code == 200


def test_a_photo_taken_out_of_the_answers_stays_as_history(fenv, settings):
    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    s = _submit(fenv, d, photo).json()
    r = fenv.client("ops").patch(f"/api/v1/entries/{d['id']}",
                                 {"answers": {"report_photo": []},
                                  "row_version": s["row_version"]}, format="json")
    assert r.status_code == 200, r.json()
    assert MediaAsset.objects.get(pk=photo).replaced_at is not None


def test_deleting_an_entry_deletes_its_files_from_storage(fenv, settings):
    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    key = MediaAsset.objects.get(pk=photo).key
    assert fenv.client("ops").delete(f"/api/v1/entries/{d['id']}").status_code == 204
    assert not MediaAsset.objects.filter(pk=photo).exists()
    listed = storage.client().list_objects_v2(Bucket=settings.S3_BUCKET, Prefix=key)
    assert listed.get("KeyCount", 0) == 0


def test_an_entrys_files_are_purged_after_the_storage_time_from_its_submit(fenv, settings):
    from apps.media.tasks import purge_expired

    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    _submit(fenv, d, photo)
    Entry.objects.filter(pk=d["id"]).update(submitted_at=timezone.now() - timedelta(days=40))
    with mock.patch("apps.core.app_settings.get", return_value={"photo_days": 30,
                                                                  "video_days": 0}):
        assert purge_expired() == 1
    assert MediaAsset.objects.get(pk=photo).status == "purged"
