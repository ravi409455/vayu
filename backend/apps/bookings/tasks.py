"""Celery jobs for bookings: the check-in event (checkin.py) and Review Calculations after a new
Review form. All are safe to run twice."""
from celery import shared_task
from django.utils import timezone

from . import checkin
from .models import Inspection


@shared_task(soft_time_limit=30, time_limit=60)
def checkin_check(insp_id: str, arrived: bool = False) -> bool:
    return checkin.maybe_fire(insp_id, arrived=arrived)


@shared_task(soft_time_limit=30, time_limit=60)
def submitted_check(insp_id: str) -> bool:
    return checkin.maybe_send_submitted(insp_id)


@shared_task(soft_time_limit=30, time_limit=60)
def checkin_due() -> int:
    """Every minute: check-ins whose wait is over. Each is its own task, so one that fails (and is
    reported) never holds up the others; it is tried again the next minute."""
    due = list(Inspection.objects.filter(
        checkin_sent_at__isnull=True, checkin_due_at__lte=timezone.now())
        .order_by("checkin_due_at").values_list("pk", flat=True)[:checkin.BATCH])
    for pk in due:
        checkin_check.delay(str(pk))
    # sent inspections whose wait for their files is over (the same minute, the same batch)
    sent = list(Inspection.objects.filter(
        submitted_sent_at__isnull=True, submitted_due_at__lte=timezone.now())
        .order_by("submitted_due_at").values_list("pk", flat=True)[:checkin.BATCH])
    for pk in sent:
        submitted_check.delay(str(pk))
    return len(due) + len(sent)


@shared_task(soft_time_limit=600, time_limit=660)
def recalc_reviews(expert: int | None = None) -> int:
    """A new Review form was published, or [expert]'s ₹ per km changed: every Review not yet
    approved (that expert's only) is worked out again (each booking in its own transaction)."""
    from . import review
    from .models import Booking

    approved = {review.APPROVED: True}
    qs = Booking.objects.filter(review__isnull=False, stage__in=review.OPEN_STAGES)
    if expert is not None:
        qs = qs.filter(assigned_expert_id=expert)
    ids = list(qs.exclude(review__answers__contains=approved).values_list("pk", flat=True))
    for pk in ids:
        review.recalc(Booking.objects.get(pk=pk))
    return len(ids)
