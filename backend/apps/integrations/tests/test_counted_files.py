"""Integrations get the files of the inspection that counts, the same ones the customer report
uses: never a force-released or overruled attempt's photos, nor a replaced one."""
import uuid
from types import SimpleNamespace
from unittest import mock

import pytest
from django.utils import timezone

from apps.bookings.models import Booking
from apps.media.models import MediaAsset, MediaZip
from apps.media.tests.test_hide_from_customer import done
from apps.media.tests.test_upload import job, menv  # noqa: F401

pytestmark = pytest.mark.django_db


def _stray(b, ids) -> str:
    """A verified photo of the same question that the counted answers never name (an attempt
    that did not count)."""
    a = MediaAsset.objects.get(pk=ids["photo_a"])
    a.pk, a.key, a.client_uuid = None, "stray.jpg", uuid.uuid4()
    a.save()
    return str(a.pk)


def _delivery(b, **flags):
    integ = SimpleNamespace(**{"event": "inspection.completed", "include_data": False,
                               "include_pdf": False, "include_image_zip": False,
                               "include_video_zip": False, "fields": [], **flags})
    return SimpleNamespace(id="d1", event="inspection.completed", created_at=timezone.now(),
                           booking_uuid=b["id"], booking_ref="MD1", context={},
                           integration=integ)


def test_photo_links_hold_only_the_counted_inspections_photos(job):
    from apps.integrations.values import Resolver

    env, b = job
    ids = done(env, b)
    stray = _stray(b, ids)
    links = Resolver(_delivery(b))._link("photos.photo_a")
    assert len(links) == 1 and ids["photo_a"] in links[0] and stray not in links[0]


def test_integration_zips_hold_only_the_counted_inspections_files(job):
    from apps.integrations import values, webhooks

    env, b = job
    ids = done(env, b)
    _stray(b, ids)
    with mock.patch("apps.media.zips.build_zip.delay"):
        assert "/zip/" in webhooks.build_payload(_delivery(b, include_image_zip=True))[
            "image_zip_url"]
        assert "/zip/" in values.Resolver(_delivery(b))._link("image_zip")
    assert {tuple(z.only) for z in MediaZip.objects.filter(booking_id=b["id"])} == {
        tuple(sorted(ids.values()))}                                   # the stray one left out


def test_while_a_conflict_is_open_no_files_leave(job):
    from apps.integrations import values, webhooks

    env, b = job
    done(env, b)
    Booking.objects.filter(pk=b["id"]).update(conflict="TWO_EXPERTS")
    with mock.patch("apps.media.zips.build_zip.delay"):
        assert webhooks.build_payload(_delivery(b, include_image_zip=True))["image_zip_url"] is None
        assert values.Resolver(_delivery(b))._link("image_zip") is None
    assert values.Resolver(_delivery(b))._link("photos.photo_a") == []
    assert not MediaZip.objects.filter(booking_id=b["id"]).exists()
