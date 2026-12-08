from django.db import migrations


def grant(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    RolePermission.objects.get_or_create(role="ops", permission="review.fill",
                                         defaults={"scope": "all"})


class Migration(migrations.Migration):
    dependencies = [("accounts", "0018_notices")]
    # Ops fill the Review of completed bookings (owner, 2026-12-02); never experts (catalog)
    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
