"""Clone (owner, 2026-12-10): on for the booking form, off for every other form."""
from django.db import migrations, models


def booking_on(apps, schema_editor):
    apps.get_model("forms", "Form").objects.filter(type="booking").update(allow_clone=True)


class Migration(migrations.Migration):
    dependencies = [("forms", "0032_mark_fine_green")]

    operations = [
        migrations.AddField("form", "allow_clone", models.BooleanField(default=False)),
        migrations.RunPython(booking_on, migrations.RunPython.noop),
    ]
