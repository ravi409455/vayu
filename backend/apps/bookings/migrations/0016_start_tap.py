from django.db import migrations, models


def backfill(apps, schema_editor):
    """Bookings started before the Start tap existed: arrival and start were one moment."""
    Booking = apps.get_model("bookings", "Booking")
    Booking.objects.filter(started_at__isnull=False).update(
        arrived_at=models.F("started_at"), began_at=models.F("started_at"))


class Migration(migrations.Migration):
    dependencies = [("bookings", "0015_checkin_event")]

    operations = [
        migrations.AddField("booking", "arrived_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("booking", "began_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("booking", "ended_at", models.DateTimeField(blank=True, null=True)),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
