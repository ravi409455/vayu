"""inspection.submitted waits for the inspection's files, as checkin.completed does (owner,
2026-12-10): an offline phone sends them all at Submit, and the Slack card's car photo and
rockwell's report cover need them checked. Once, when all are verified or 5 minutes after Submit."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.bookings import checkin, tasks
from apps.bookings.models import Inspection
from apps.bookings.tests.test_checkin_event import cenv, check_in, register, upload  # noqa: F401
from apps.bookings.tests.test_submissions import assign, ienv, submit  # noqa: F401
from apps.core import events
from apps.media.tests.conftest import s3  # noqa: F401

pytestmark = pytest.mark.django_db


def sent(seen):
    return [p for n, p in seen if n == "inspection.submitted"]


def offline_day(env, booking):
    """Checked in and sent in one go: the selfie is still on its way."""
    assign(env, booking)
    init, data = register(env, booking)
    insp = check_in(env, booking, init["id"])
    with events.capture() as seen:
        r = submit(env.expert, booking)
    assert r.status_code == 200, r.json()
    return Inspection.objects.get(pk=insp.pk), init, data, seen


def test_it_waits_for_the_files_and_is_sent_once_they_are_verified(cenv, booking, settings):
    insp, init, data, seen = offline_day(cenv, booking)
    assert sent(seen) == []
    assert insp.submitted_due_at - timezone.now() > timedelta(minutes=4, seconds=50)
    assert checkin.maybe_send_submitted(insp.id) is False         # still waiting
    with events.capture() as seen:
        upload(cenv, init, data, settings)
        tasks.checkin_due()                                        # never twice
    assert sent(seen) == [{"booking": booking["id"], "inspection": str(insp.id)}]
    assert Inspection.objects.get(pk=insp.pk).submitted_sent_at is not None


def test_after_five_minutes_it_is_sent_without_the_files(cenv, booking, settings, logged):
    insp, *_ = offline_day(cenv, booking)
    with events.capture() as seen:
        tasks.checkin_due()                                        # not due yet
    assert sent(seen) == []
    Inspection.objects.filter(pk=insp.pk).update(submitted_due_at=timezone.now())
    with events.capture() as seen:
        tasks.checkin_due()
        tasks.checkin_due()
    assert len(sent(seen)) == 1
    assert logged("submitted.fired")[-1]["timed_out"] is True


def test_files_already_verified_send_it_at_once(cenv, booking, settings):
    assign(cenv, booking)
    init, data = register(cenv, booking)
    upload(cenv, init, data, settings)
    check_in(cenv, booking, init["id"])
    with events.capture() as seen:
        assert submit(cenv.expert, booking).status_code == 200
    assert len(sent(seen)) == 1


def test_inspections_sent_before_this_change_are_never_sent_again(cenv, booking, settings):
    insp, *_ = offline_day(cenv, booking)
    Inspection.objects.filter(pk=insp.pk).update(submitted_due_at=None)
    with events.capture() as seen:
        assert checkin.maybe_send_submitted(insp.id) is False
        tasks.checkin_due()
    assert sent(seen) == []
