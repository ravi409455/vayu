from datetime import timedelta

from django.db import migrations, models


def backfill(apps, schema_editor):
    """Bookings started before the Start tap existed: arrival and start were one moment, and a
    finished one ended its minutes later (else it would read "not yet" next to "took 1 h")."""
    Booking = apps.get_model("bookings", "Booking")
    Booking.objects.filter(started_at__isnull=False).update(
        arrived_at=models.F("started_at"), began_at=models.F("started_at"))
    done = Booking.objects.filter(started_at__isnull=False, duration_minutes__isnull=False)
    for b in done.only("id", "started_at", "duration_minutes").iterator():
        Booking.objects.filter(pk=b.pk).update(
            ended_at=b.started_at + timedelta(minutes=b.duration_minutes))


class Migration(migrations.Migration):
    dependencies = [("bookings", "0015_checkin_event")]

    operations = [
        migrations.AddField("booking", "arrived_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("booking", "began_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("booking", "ended_at", models.DateTimeField(blank=True, null=True)),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
