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

from .conftest import initiate_body, jpeg, png, put_parts

FIELDS = [("registration_no", "short_text", True), ("report_photo", "photo", False),
          ("customer_sign", "signature", False)]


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


def _upload(fenv, entry_id, settings, who="ops", field_key="report_photo", kind="photo"):
    data, ctype = (png(), "image/png") if kind == "signature" else (jpeg(), "image/jpeg")
    body = {**initiate_body(None, data, field_key=field_key, kind=kind, content_type=ctype),
            "entry": entry_id}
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
                                    format="json").status_code == 404      # someone's draft
    photo = _upload(fenv, d["id"], settings)
    _submit(fenv, d, photo)
    assert fenv.client("ops").get(f"/api/v1/media/{photo}/url").status_code == 200
    assert fenv.client("ops2").get(f"/api/v1/media/{photo}/url").status_code == 404  # own only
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


def test_a_signature_is_signed_again(fenv, settings):
    d = _draft(fenv)
    first = _upload(fenv, d["id"], settings, field_key="customer_sign", kind="signature")
    s = fenv.client("ops").patch(f"/api/v1/entries/{d['id']}",
                                 {"answers": {"customer_sign": first},
                                  "row_version": d["row_version"]}, format="json")
    assert s.status_code == 200, s.json()
    second = _upload(fenv, d["id"], settings, field_key="customer_sign", kind="signature")
    r = fenv.client("ops").patch(f"/api/v1/entries/{d['id']}",
                                 {"answers": {"customer_sign": second},
                                  "row_version": s.json()["row_version"]}, format="json")
    assert r.status_code == 200 and r.json()["answers"]["customer_sign"] == second


def test_an_entry_whose_files_were_purged_can_still_be_changed(fenv, settings):
    from apps.media.tasks import purge_expired

    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    s = _submit(fenv, d, photo).json()
    Entry.objects.filter(pk=d["id"]).update(submitted_at=timezone.now() - timedelta(days=40))
    with mock.patch("apps.core.app_settings.get", return_value={"photo_days": 30,
                                                                  "video_days": 0}):
        purge_expired()
    r = fenv.client("ops").patch(f"/api/v1/entries/{d['id']}",
                                 {"answers": {**s["answers"], "registration_no": "DL2"},
                                  "row_version": s["row_version"]}, format="json")
    assert r.status_code == 200, r.json()


def test_a_dropped_questions_files_stay_with_its_archived_answer(fenv, settings):
    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    s = _submit(fenv, d, photo).json()
    _version(fenv.form, 2, [f for f in FIELDS if f[0] != "report_photo"])
    s = fenv.client("ops").patch(f"/api/v1/entries/{d['id']}",
                                 {"answers": s["answers"], "row_version": s["row_version"]},
                                 format="json").json()
    assert MediaAsset.objects.get(pk=photo).replaced_at is None
    _version(fenv.form, 3, FIELDS)                                       # the question is back
    r = fenv.client("ops").patch(f"/api/v1/entries/{d['id']}",
                                 {"answers": {"registration_no": "DL9"},
                                  "row_version": s["row_version"]}, format="json")
    assert r.status_code == 200 and r.json()["answers"]["report_photo"] == [photo]


def test_an_entrys_zip_holds_only_its_saved_files_and_goes_with_a_purge(fenv, settings):
    import io
    import zipfile

    from apps.media import zips
    from apps.media.models import MediaZip
    from apps.media.tasks import purge_expired

    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    _upload(fenv, d["id"], settings)                    # uploaded, never saved into the answer
    _submit(fenv, d, photo)
    z = zips.request_entry_zip(Entry.objects.get(pk=d["id"]), "photo")
    z.refresh_from_db()
    names = zipfile.ZipFile(io.BytesIO(storage.client().get_object(
        Bucket=settings.S3_BUCKET, Key=z.key)["Body"].read())).namelist()
    assert len(names) == 1
    Entry.objects.filter(pk=d["id"]).update(submitted_at=timezone.now() - timedelta(days=40))
    with mock.patch("apps.core.app_settings.get", return_value={"photo_days": 30,
                                                                  "video_days": 0}):
        purge_expired()
    assert MediaZip.objects.get(pk=z.pk).status == "expired"


def test_a_file_change_drops_the_entrys_cached_zip_a_text_change_keeps_it(fenv, settings):
    from apps.media import zips
    from apps.media.models import MediaZip

    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    s = _submit(fenv, d, photo).json()
    z = zips.request_entry_zip(Entry.objects.get(pk=d["id"]), "photo")

    def save(answers, row_version):
        r = fenv.client("ops").patch(f"/api/v1/entries/{d['id']}",
                                     {"answers": answers, "row_version": row_version},
                                     format="json")
        assert r.status_code == 200, r.json()
        return r.json()

    s = save({"registration_no": "DL2"}, s["row_version"])            # text only: kept
    assert MediaZip.objects.filter(pk=z.pk).exists()
    save({"report_photo": []}, s["row_version"])                      # photo removed: dropped
    assert not MediaZip.objects.filter(pk=z.pk).exists()
    assert zips.request_entry_zip(Entry.objects.get(pk=d["id"]), "photo").pk != z.pk


def test_an_entrys_file_is_saved_by_the_entry_never_attached_and_taken_back_only_unsaved(
        fenv, settings):
    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    assert fenv.client("ops").post(f"/api/v1/media/{photo}/attach", {},
                                   format="json").json()["code"] == "UNKNOWN_MEDIA"
    loose = _upload(fenv, d["id"], settings)
    _submit(fenv, d, photo)
    assert fenv.client("ops").delete(f"/api/v1/media/{photo}").status_code == 403   # in use
    assert fenv.client("admin").delete(f"/api/v1/media/{loose}").status_code == 403  # not theirs
    assert fenv.client("ops").delete(f"/api/v1/media/{loose}").status_code == 204
    assert not MediaAsset.objects.filter(pk=loose).exists()


def test_an_entry_upload_is_checked_against_its_question(fenv, settings):
    d = _draft(fenv)
    c = fenv.client("ops")

    def init(**over):
        body = {**initiate_body(None, jpeg(), field_key="report_photo"), "entry": d["id"],
                **over}
        body.pop("booking")
        return c.post("/api/v1/media/initiate", body, format="json")

    first = init()
    retry = init(client_uuid=MediaAsset.objects.get(pk=first.json()["id"]).client_uuid.hex)
    assert retry.status_code == 200 and retry.json()["id"] == first.json()["id"]   # same request
    assert init(field_key="nope").json()["code"] == "UNKNOWN_FIELD"
    assert init(replaces=str(first.json()["id"])).json()["code"] == "UNKNOWN_MEDIA"  # not saved
    s = c.patch(f"/api/v1/entries/{d['id']}", {"answers": {"report_photo": [first.json()["id"]]},
                                               "row_version": d["row_version"]}, format="json")
    assert s.status_code == 200, s.json()
    assert init().json()["code"] == "TOO_MANY"                    # one photo, and it is saved
    with mock.patch("apps.media.services.uploads.LOOSE_LIMIT", 0):
        assert init(replaces=first.json()["id"]).json()["code"] == "TOO_MANY"


def test_signed_file_and_entry_zip_links(fenv, settings):
    from apps.core import links
    from apps.media import zips
    from apps.media.models import MediaZip

    d = _draft(fenv)
    photo = _upload(fenv, d["id"], settings)
    _submit(fenv, d, photo)
    anon = APIClient()

    def door(kind, value):
        return "/api/v1/" + links.url(kind, value).split("/api/v1/", 1)[1]

    assert anon.get(door("file", photo)).status_code == 302
    assert anon.get("/api/v1/l/file/forged").status_code == 404
    MediaAsset.objects.filter(pk=photo).update(status="pending")
    assert anon.get(door("file", photo)).json()["code"] == "NOT_READY"
    MediaAsset.objects.filter(pk=photo).update(status="purged")
    assert anon.get(door("file", photo)).status_code == 410
    MediaAsset.objects.filter(pk=photo).update(status="verified")
    r = anon.get(door("entry-zip", f"{d['id']}:photo"))
    assert r.status_code == 302 and "/zip/" in r["Location"]
    assert anon.get(door("entry-zip", f"{d['id']}:map")).status_code == 404
    entry = Entry.objects.get(pk=d["id"])
    z = zips.request_entry_zip(entry, "photo")
    assert zips.request_entry_zip(entry, "photo").pk == z.pk       # a fresh one is reused
    MediaZip.objects.filter(pk=z.pk).update(status="expired", key="")
    assert anon.get(f"/api/v1/zips/{zips.token_for(z.id)}").status_code == 302   # built again
    # a question set to "Hide from customer" afterwards: the same link leaves it out
    from apps.forms.models import Field

    ready = zips.request_entry_zip(entry, "photo")                 # the one just built
    assert ready.status == "ready"

    Field.objects.filter(version__form=fenv.form, key="report_photo").update(
        config={"hide_from_customer": True})
    got = anon.get(f"/api/v1/zips/{zips.token_for(ready.id)}?format=json")
    assert got.json()["code"] == "NO_MEDIA"            # its only photo is now left out
