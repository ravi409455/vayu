"""`manage.py ask_open_leads`: once, at the Accept / Deny launch (docs/plan-booking-
acknowledgement.md, rollout): every lead assigned before asking existed and not checked in now
needs its expert's answer, and he gets the "New lead" push again (with Accept · Deny). Safe to run
twice: a lead already asked is left alone."""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.bookings import lead_answers
from apps.bookings.models import Booking
from apps.notify.handlers import WHEN, _when, new_lead


class Command(BaseCommand):
    help = "Ask the experts of assigned, not started leads to Accept or Deny them."

    def handle(self, **_):
        asked = 0
        for pk in Booking.objects.filter(stage="assigned", asked_at__isnull=True) \
                .values_list("pk", flat=True):
            with transaction.atomic():
                b = Booking.objects.select_for_update().get(pk=pk)
                lead_answers.ask(b, lead_answers.Why.NEW)
                b.save(update_fields=["asked_at", "asked_why", "accepted_at", "reminded_at",
                                      "last_deny"])
                new_lead(b.assigned_expert_id, b, _when(*(b.answers.get(k) for k in WHEN)))
                asked += 1
        self.stdout.write(f"Asked the experts of {asked} lead{'' if asked == 1 else 's'}.")
