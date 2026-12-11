"""Celery jobs: push new bell rows to phones, and warn Ops about late arrivals (not checked in)."""
import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from . import push as fcm
from .models import Notification

KEEP_DAYS = 30


@shared_task
def push(ids: list[int]) -> int:
    """Wake each new bell row's person's signed-in phone. A push carries no content, only the
    row's id: the phone reads the text with its own sign-in (GET notifications returns only that
    person's rows), so a push that reaches the wrong phone reveals nothing."""
    from apps.accounts.models import Device

    if fcm.credential() is None:
        return 0
    sent = 0
    for n in Notification.objects.filter(pk__in=ids).only("id", "user_id"):
        ok = failed = 0
        for d in Device.objects.filter(user_id=n.user_id, revoked_at__isnull=True).exclude(
                push_token=""):
            # the same phone, signed in by someone else since: only the newest holder (F-141)
            if d.push_token_at and Device.objects.filter(
                    push_token=d.push_token, push_token_at__gt=d.push_token_at).exists():
                continue
            if fcm.send(d.push_token, {"id": str(n.id)}):
                ok += 1
            else:
                failed += 1
                Device.objects.filter(pk=d.pk).update(push_token="")
        Notification.objects.filter(pk=n.pk).update(pushed=ok, push_failed=failed)
        sent += ok
    logging.getLogger(__name__).info("pushes sent", extra={"notifications": len(ids),
                                                           "sent": sent})
    return sent


@shared_task
def late_starts() -> int:
    """Every 5 min: jobs past their time by more than the Settings late-start limit and not
    started → Ops hear once per job. Also drops bell rows older than 30 days."""
    from apps.bookings import timing
    from apps.bookings.models import Booking

    from .handlers import _when, to_ops

    now = timezone.now()
    Notification.objects.filter(created_at__lt=now - timedelta(days=KEEP_DAYS)).delete()
    grace = timedelta(minutes=timing.config()["late_grace_minutes"])
    told = Notification.objects.filter(kind="late").values("booking_id")
    today = timezone.localdate(now)
    count = 0
    # ponytail: a rescheduled job that was already reported late isn't reported again
    for b in Booking.objects.filter(stage__in=("draft", "assigned"), started_at__isnull=True,
                                    inspection_date__range=(today - timedelta(days=1), today)
                                    ).exclude(pk__in=told):
        booked = timing.slot(b)
        if booked is None or now <= booked + grace:
            continue
        mins = round((now - booked).total_seconds() / 60)
        to_ops(b, "late", f"Not checked in · {b.booking_id}",
               f"{mins} min past {_when(None, b.answers.get('inspection_time'))}")
        count += 1
    return count


@shared_task(soft_time_limit=60, time_limit=120)
def answer_reminders(batch: int = 200) -> int:
    """Every 5 min: a lead still waiting for the expert's Accept / Deny 1 h before its slot →
    one reminder to him (never to Ops: owner, 2026-12-11). Not when he was asked inside that last
    hour: the ask's own push just told him. Safe to run twice: the row lock and reminded_at
    decide."""
    from django.db import transaction

    from apps.bookings import timing
    from apps.bookings.lead_answers import REMIND_BEFORE, waiting
    from apps.bookings.models import Booking
    from apps.core import log

    from .handlers import _expert_view, _join, _when, to_user, what

    now = timezone.now()
    today = timezone.localdate(now)
    sent = 0
    # ponytail: the first [batch] waiting leads of today and tomorrow by date, not by time; past
    # 200 waiting in two days a due one can wait a run or more (then order by slot time in SQL)
    ids = list(Booking.objects.filter(
        stage="assigned", asked_at__isnull=False, accepted_at__isnull=True,
        reminded_at__isnull=True, inspection_date__range=(today, today + timedelta(days=1)),
    ).order_by("inspection_date").values_list("pk", flat=True)[:batch])
    for pk in ids:
        with transaction.atomic():
            b = Booking.objects.select_for_update().get(pk=pk)
            booked = timing.slot(b)
            if not waiting(b) or b.reminded_at or booked is None \
                    or not booked - REMIND_BEFORE <= now < booked \
                    or (b.asked_at and b.asked_at >= booked - REMIND_BEFORE):
                continue
            b.reminded_at = now
            b.save(update_fields=["reminded_at"])
            to_user(b.assigned_expert_id, b, "answer_remind",
                    f"Lead needs your answer · {_when(None, b.answers.get('inspection_time'))}",
                    f"{_join(b.booking_id, what(b, _expert_view(b)[1]))}\n"
                    "Accept or deny to check in.")
            log.event("lead.reminded", booking=str(b.pk))
            sent += 1
    return sent


@shared_task
def notice_pushes() -> int:
    """Every minute: the push of a notice set to start later goes out when it starts."""
    from .notices import push_due

    return push_due()


@shared_task
def refresh_notices(user_ids: list[int]) -> int:
    """A silent push to these people's phones: an open app reloads its notices (nothing shows)."""
    from apps.accounts.models import Device

    if fcm.credential() is None:
        return 0
    sent = 0
    for token in set(Device.objects.filter(user_id__in=user_ids, revoked_at__isnull=True)
                     .exclude(push_token="").values_list("push_token", flat=True)):
        sent += fcm.send(token, {"refresh": "notices"}, priority="NORMAL")
    return sent
