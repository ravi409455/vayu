"""`manage.py ask_open_leads`: once, at the Accept / Deny launch (docs/plan-booking-
acknowledgement.md, rollout): every lead assigned before asking existed, not checked in and booked
for today or later now needs its expert's answer, and he gets the "New lead" push again (with
Accept · Deny). Older ones stay as they are (counted as accepted): nobody is pushed about a day
gone by. Safe to run twice: a lead already asked is left alone.
ponytail: delete this command (and its test) once the launch has run it on production."""
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts import audit
from apps.bookings import lead_answers
from apps.bookings.models import Booking
from apps.bookings.stages import AskedWhy
from apps.core import log
from apps.notify.handlers import new_lead


class Command(BaseCommand):
    help = "Ask the experts of assigned, not started leads (today or later) to Accept or Deny."

    def handle(self, **_: object) -> None:
        asked = 0
        for pk in Booking.objects.filter(stage="assigned", asked_at__isnull=True,
                                         inspection_date__gte=timezone.localdate()) \
                .values_list("pk", flat=True):
            with transaction.atomic():
                b = Booking.objects.select_for_update().get(pk=pk)
                lead_answers.ask(b, AskedWhy.NEW)
                b.save(update_fields=["asked_at", "asked_why", "accepted_at", "reminded_at",
                                      "last_deny"])
                new_lead(b.assigned_expert_id, b)
                asked += 1
        audit.record(None, "leads.ask_open", "booking", "",
                     f"Asked the experts of {asked} open leads to Accept or Deny")
        log.event("leads.asked_open", count=asked)
        self.stdout.write(f"Asked the experts of {asked} lead{'' if asked == 1 else 's'}.")
