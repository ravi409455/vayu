"""PUT ext/bookings/{ref}/inspection/files/{key}: an API key puts a photo into a photo question of
the submitted inspection (rockwell's report cover photo)."""
import io
import os

import pytest
from PIL import Image

from apps.bookings.models import Inspection
from apps.bookings.tests.test_submissions import assign, start, submit
from apps.media import storage
from apps.media.models import MediaAsset
from apps.media.tests.conftest import s3  # noqa: F401  (autouse: in-memory S3)

from .test_apikeys import client, new_key

pytestmark = pytest.mark.django_db

def image(fmt: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(out, fmt)
    return out.getvalue()


JPEG, PNG = image("JPEG"), image("PNG")


def put(c, ref, key, data=JPEG, ctype="image/jpeg"):
    return c.put(f"/api/v1/ext/bookings/{ref}/inspection/files/{key}", data=data,
                 content_type=ctype)


def test_a_key_puts_a_photo_in_and_a_full_question_has_its_last_one_replaced(ienv, booking):
    c = client(new_key(ienv, {"forms": {"pdi": ["door_photo"]}}))
    assert put(c, "SA37926", "door_photo").status_code == 409         # not submitted yet
    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    first = put(c, "SA37926", "door_photo")
    assert first.status_code == 201, first.json()
    assert first.json()["status"] == "verified"           # checked before the answer
    second = put(c, "SA37926", "door_photo", PNG, "image/png")
    assert second.status_code == 201 and second.json()["replaced"] is None    # takes 2
    third = put(c, "SA37926", "door_photo")
    assert third.json()["replaced"] == second.json()["id"]                     # full: replaced
    ids = Inspection.objects.get().answers["inspection"]["door_photo"]
    assert ids == [first.json()["id"], third.json()["id"]]
    a = MediaAsset.objects.get(pk=third.json()["id"])
    assert a.kind == "photo" and a.content_type == "image/jpeg" and a.size == len(JPEG)
    assert a.status == "verified" and storage.read(a.key) == JPEG      # checked like any upload
    assert MediaAsset.objects.get(pk=second.json()["id"]).replaced_at is not None


def test_a_file_that_is_not_a_picture_never_pushes_out_a_good_one(ienv, booking):
    c = client(new_key(ienv, {"forms": {"pdi": ["door_photo"]}}))
    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    good = [put(c, "SA37926", "door_photo").json()["id"] for _ in range(2)]      # full now
    r = put(c, "SA37926", "door_photo", b"not a picture at all")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_MEDIA"
    assert Inspection.objects.get().answers["inspection"]["door_photo"] == good
    assert MediaAsset.objects.count() == 2                # the bad one left nothing behind


def test_what_the_key_cannot_put(ienv, booking):
    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    c = client(new_key(ienv, {"forms": {"pdi": ["door_photo", "odometer"]}}))
    assert put(c, "SA37926", "chassis_no").json()["code"] == "OUT_OF_SCOPE"
    assert put(c, "SA37926", "odometer").json()["code"] == "WRONG_KIND"
    assert put(c, "SA37926", "door_photo", ctype="application/pdf").json()["code"] == \
        "INVALID_CONTENT_TYPE"
    assert put(c, "SA37926", "door_photo", data=b"").status_code == 400
    assert put(c, "NOPE1", "door_photo").status_code == 404
    assert MediaAsset.objects.count() == 0 and Inspection.objects.get().answers[
        "inspection"].get("door_photo") in (None, [])


def test_a_real_size_phone_photo_goes_in(ienv, booking):
    """Above Django's 2.5 MB request-body limit: the endpoint reads the stream itself."""
    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    out = io.BytesIO()
    Image.frombytes("RGB", (1700, 1700), os.urandom(1700 * 1700 * 3)).save(out, "JPEG", quality=95)
    big = out.getvalue()
    assert len(big) > 2.5 * 1024 * 1024
    c = client(new_key(ienv, {"forms": {"pdi": ["door_photo"]}}))
    r = put(c, "SA37926", "door_photo", big)
    assert r.status_code == 201, r.json()
    assert MediaAsset.objects.get(pk=r.json()["id"]).size == len(big)


def test_a_key_asks_for_the_report_again_once_the_booking_is_completed(ienv, booking, monkeypatch):
    from apps.bookings.models import Booking
    from apps.reports import tasks

    made = []
    monkeypatch.setattr(tasks.render_report, "delay", lambda bid: made.append(bid))
    c = client(new_key(ienv, {"forms": {"pdi": ["door_photo"]}}))
    r = c.post("/api/v1/ext/bookings/SA37926/report")
    assert r.status_code == 409 and r.json()["code"] == "CANNOT_REGENERATE"   # not completed
    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    assert Booking.objects.get(pk=booking["id"]).stage == "completed"
    made.clear()                                    # the first report, made at completion
    r = c.post("/api/v1/ext/bookings/SA37926/report")
    assert r.status_code == 202 and made == [booking["id"]]
    from apps.accounts.models import AuditLog
    assert AuditLog.objects.filter(action="api.report.regenerate").count() == 1
    assert AuditLog.objects.filter(action="api.inspection.photo").count() == 0
    other = client(new_key(ienv, {"forms": {"booking": ["*"]}}))
    assert other.post("/api/v1/ext/bookings/SA37926/report").json()["code"] == "OUT_OF_SCOPE"
