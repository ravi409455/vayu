"""PUT ext/bookings/{ref}/inspection/files/{key}: an API key puts a photo into a photo question of
the submitted inspection (rockwell's report cover photo)."""
import io
import os
import time

import pytest
from django.utils import timezone
from PIL import Image

from apps.bookings.models import Inspection
from apps.bookings.tests.test_checkin_event import cenv, check_in, register, upload  # noqa: F401
from apps.bookings.tests.test_submissions import assign, start, submit
from apps.media import storage
from apps.media.models import MediaAsset
from apps.media.tests.conftest import s3  # noqa: F401  (autouse: in-memory S3)

from .test_apikeys import OPS, RU, client, new_key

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
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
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
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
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
    ro = client(new_key(ienv, {"forms": {"pdi": ["read"]}}))
    assert put(ro, "SA37926", "door_photo").json()["code"] == "OUT_OF_SCOPE"     # Read only
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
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
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
    r = put(c, "SA37926", "door_photo", big)
    assert r.status_code == 201, r.json()
    assert MediaAsset.objects.get(pk=r.json()["id"]).size == len(big)


@pytest.fixture
def report_api(ienv, booking, monkeypatch):
    """A completed booking with a PDF out of date, the worker replaced: (client, renders asked,
    set the report row)."""
    from django.core.cache import cache

    from apps.integrations import ext_views
    from apps.reports import tasks
    from apps.reports.models import Report

    cache.clear()
    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    made: list[str] = []
    monkeypatch.setattr(tasks.render_report, "delay", lambda bid: made.append(bid))
    monkeypatch.setattr(ext_views, "REPORT_WAIT", 0)
    monkeypatch.setattr(ext_views, "REPORT_POLL", 0)

    def row(**kw):
        Report.objects.update_or_create(booking_id=booking["id"], defaults={
            "status": "ready", "stale": False, "revision": 1, "render_started_at": None, **kw})

    row(stale=True)
    return client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}})), made, row


def test_the_report_call_refuses_a_booking_not_completed(ienv, booking):
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
    r = c.post("/api/v1/ext/bookings/SA37926/report")
    assert r.status_code == 409 and r.json()["code"] == "CANNOT_REGENERATE"
    assert r.json()["stage"] != "completed"
    other = client(new_key(ienv, {"forms": {"booking": OPS}}))
    assert other.post("/api/v1/ext/bookings/SA37926/report").json()["code"] == "OUT_OF_SCOPE"
    read_only = client(new_key(ienv, {"forms": {"pdi": ["read"]}}))      # the report needs Update
    assert read_only.post("/api/v1/ext/bookings/SA37926/report").json()["code"] == "OUT_OF_SCOPE"


def test_an_out_of_date_report_is_asked_for_once_however_often_the_call_comes(report_api):
    from apps.accounts.models import AuditLog

    c, made, _ = report_api
    for _ in range(3):
        r = c.post("/api/v1/ext/bookings/SA37926/report")
        assert r.status_code == 202 and r.json() == {"status": "making"}
    assert len(made) == 1 and AuditLog.objects.filter(action="api.report.regenerate").count() == 1


def test_a_current_report_comes_back_with_its_link_and_nothing_is_made(report_api):
    c, made, row = report_api
    row(revision=2)
    r = c.post("/api/v1/ext/bookings/SA37926/report")
    assert r.status_code == 200 and r.json()["revision"] == 2 and made == []
    assert "/api/v1/l/pdf/" in r.json()["pdf_url"]


def test_after_its_render_a_new_change_asks_again(report_api):
    c, made, row = report_api
    c.post("/api/v1/ext/bookings/SA37926/report")
    row(revision=2, stale=True)                  # made, then Ops changed something again
    c.post("/api/v1/ext/bookings/SA37926/report")
    assert len(made) == 2


def test_a_render_being_made_is_waited_for_not_asked_again(report_api):
    c, made, row = report_api
    row(stale=True, render_started_at=timezone.now())
    assert c.post("/api/v1/ext/bookings/SA37926/report").status_code == 202 and made == []


def test_a_failed_render_is_said_at_once(report_api):
    from apps.reports.models import Report, ReportRender

    c, made, _ = report_api
    c.post("/api/v1/ext/bookings/SA37926/report")
    ReportRender.objects.create(report=Report.objects.get(), revision=2, ok=False,
                                started_at=timezone.now(), error="render_failed")
    r = c.post("/api/v1/ext/bookings/SA37926/report")
    assert r.status_code == 502 and r.json()["code"] == "REPORT_FAILED" and len(made) == 1


def test_callers_past_the_cap_get_making_without_waiting(report_api, monkeypatch):
    from apps.integrations import ext_views

    c, _, _ = report_api
    monkeypatch.setattr(ext_views, "REPORT_WAIT", 30)
    monkeypatch.setattr(ext_views, "REPORT_WAITERS", 0)
    began = time.monotonic()
    assert c.post("/api/v1/ext/bookings/SA37926/report").status_code == 202
    assert time.monotonic() - began < 5


def test_a_report_that_cannot_be_made_again_is_refused(report_api, monkeypatch):
    from apps.reports import views

    c, made, _ = report_api
    monkeypatch.setattr(views, "regenerate_blocked", lambda b, r: "kept as it is")
    r = c.post("/api/v1/ext/bookings/SA37926/report")
    assert r.status_code == 409 and r.json()["detail"] == "kept as it is" and made == []


def test_of_two_callers_at_once_only_the_first_asks(report_api, monkeypatch):
    from django.core.cache import cache

    c, made, _ = report_api
    real_add = cache.add
    monkeypatch.setattr(cache, "add", lambda key, *a, **kw: (
        False if key.startswith("ext-report-asked") else real_add(key, *a, **kw)))
    assert c.post("/api/v1/ext/bookings/SA37926/report").status_code == 202 and made == []


def test_the_call_waits_until_the_pdf_is_made(report_api, monkeypatch):
    from apps.integrations import ext_views

    c, made, row = report_api
    monkeypatch.setattr(ext_views, "REPORT_WAIT", 30)
    monkeypatch.setattr(ext_views.time, "sleep", lambda s: row(revision=2))   # the worker
    r = c.post("/api/v1/ext/bookings/SA37926/report")
    assert r.status_code == 200 and r.json()["revision"] == 2 and len(made) == 1


def test_the_waiting_count_running_out_is_harmless(report_api, monkeypatch):
    from django.core.cache import cache

    c, _, _ = report_api

    def gone(key, *a, **kw):
        raise ValueError(key)

    monkeypatch.setattr(cache, "incr", gone)
    monkeypatch.setattr(cache, "decr", gone)
    assert c.post("/api/v1/ext/bookings/SA37926/report").status_code == 202


def test_a_photo_over_the_limit_is_refused(ienv, booking, monkeypatch):
    from apps.media.services import uploads

    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    monkeypatch.setitem(uploads.LIMITS, "photo", (10, uploads.LIMITS["photo"][1]))
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
    r = put(c, "SA37926", "door_photo", image("JPEG"))
    assert r.status_code == 400 and r.json()["code"] == "TOO_LARGE"


def test_a_photo_already_named_in_the_answers_is_kept_when_a_later_step_fails(
        ienv, booking, monkeypatch):
    from apps.media.services import ops

    assign(ienv, booking)
    start(ienv.expert, booking)
    submit(ienv.expert, booking)
    real = ops.attach

    def attach_then_fail(*a, **kw):
        real(*a, **kw)
        raise RuntimeError("after the answers were saved")

    monkeypatch.setattr(ops, "attach", attach_then_fail)
    c = client(new_key(ienv, {"forms": {"pdi": ["read", "update"]}}))
    with pytest.raises(RuntimeError):
        put(c, "SA37926", "door_photo", image("JPEG"))
    assert MediaAsset.objects.filter(field_key="door_photo", source="gallery").exists()


def test_a_key_scoped_to_the_inspection_never_reaches_the_check_in_photos(cenv, booking, settings):
    """The check-in selfie and the wrap-up's payment proof belong to other forms: an "all PDI
    questions" key can't replace them."""
    assign(cenv, booking)
    init, data = register(cenv, booking)
    upload(cenv, init, data, settings)
    check_in(cenv, booking, init["id"])
    submit(cenv.expert, booking)
    before = Inspection.objects.get().answers["start"]["selfie"]
    r = put(client(new_key(cenv, {"forms": {"pdi": RU}})), "SA37926", "selfie")
    assert r.status_code == 403 and r.json()["code"] == "OUT_OF_SCOPE", r.json()
    assert Inspection.objects.get().answers["start"]["selfie"] == before
