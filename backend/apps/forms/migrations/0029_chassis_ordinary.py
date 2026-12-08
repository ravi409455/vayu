"""The chassis number is an ordinary question (owner, 2026-12-08): every inspection form already
holding one keeps it, but it is no longer a locked system field, so Admin may change or remove it
like any other question. Published versions too: the flag only says what the builder locks."""
from django.db import migrations


def ordinary(apps, schema_editor):
    Field = apps.get_model("forms", "Field")
    Field.objects.filter(key="chassis_no", version__form__type="custom", is_system=True) \
        .update(is_system=False)


class Migration(migrations.Migration):
    dependencies = [("forms", "0028_plain_defaults")]
    operations = [migrations.RunPython(ordinary, migrations.RunPython.noop)]
