"""Test-only: the end-to-end day test's bookings existed since yesterday morning.

    python manage.py e2e_backdate E2E0001 E2E0002 --at 2026-12-09T07:00+05:30

The one step of the on-demand day test (e2e/) that the real app never does (owner, 2026-12-10):
Vayu never dates a check-in before its booking was made, so a test that plays yesterday needs
its bookings made yesterday. Refused on production, and for any booking whose ID does not start
with E2E."""

from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.bookings.models import Booking
from apps.platform.setup.testdata import WIPEABLE, stored_kind

ALLOWED = WIPEABLE           # local and test (staging is a test server); never production
PREFIX = "E2E"


class Command(BaseCommand):
    help = ("Test-only: set E2E bookings' created time (local and test servers, staging "
            "included; never production).")

    def add_arguments(self, parser):
        parser.add_argument("refs", nargs="+", help="booking IDs, each starting with E2E")
        parser.add_argument("--at", required=True, help="ISO time with offset")

    def handle(self, *args, refs, at, **options):
        kind = stored_kind()
        if settings.SERVER_KIND not in ALLOWED or (kind is not None and kind not in ALLOWED):
            raise CommandError("e2e_backdate runs only on local and test servers (staging "
                               "included), never production.")
        bad = [r for r in refs if not r.upper().startswith(PREFIX)]
        if bad:
            raise CommandError(f"Only bookings whose ID starts with {PREFIX}: {', '.join(bad)}")
        when = datetime.fromisoformat(at)
        if when.tzinfo is None:
            raise CommandError("--at needs an offset, e.g. +05:30.")
        n = Booking.objects.filter(booking_id__in=refs).update(created_at=when)
        if n != len(set(refs)):
            raise CommandError(f"Found {n} of {len(set(refs))} bookings.")
        self.stdout.write(f"{n} bookings now made at {when.isoformat()}")
