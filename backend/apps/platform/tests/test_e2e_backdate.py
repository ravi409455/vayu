"""e2e_backdate: the day test's one shortcut (scripts/e2e_day.py). Never on production, only
bookings whose ID starts with E2E."""
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.bookings.models import Booking
from apps.bookings.tests.conftest import booking, create, env  # noqa: F401

pytestmark = pytest.mark.django_db
AT = "2026-12-09T07:00+05:30"


def test_it_dates_e2e_bookings(env):  # noqa: F811
    b = create(env.ops, booking_id="E2EAB01").json()
    call_command("e2e_backdate", "E2EAB01", "--at", AT)
    assert Booking.objects.get(pk=b["id"]).created_at.isoformat() == "2026-12-09T01:30:00+00:00"


def test_it_refuses_production_other_bookings_and_a_time_without_offset(env, settings):  # noqa: F811
    create(env.ops, booking_id="E2EAB02")
    real = create(env.ops, booking_id="AA30001").json()
    made = Booking.objects.get(pk=real["id"]).created_at
    with pytest.raises(CommandError, match="E2E"):
        call_command("e2e_backdate", "E2EAB02", "AA30001", "--at", AT)
    with pytest.raises(CommandError, match="offset"):
        call_command("e2e_backdate", "E2EAB02", "--at", "2026-12-09T07:00")
    settings.SERVER_KIND = "production"
    with pytest.raises(CommandError, match="never production"):
        call_command("e2e_backdate", "E2EAB02", "--at", AT)
    assert Booking.objects.get(pk=real["id"]).created_at == made     # a real booking: untouched
