"""API keys hold per-form operations (create, read, update, delete) instead of field lists,
a delete switch and booking action switches (owner, 2026-12-10)."""
from django.db import migrations

OPS = ("create", "read", "update", "delete")


def to_operations(apps, schema_editor):
    """A form with fields becomes read + update; the delete switch, delete on the booking form;
    a booking action, update on the booking form; the user list, read."""
    ApiKey = apps.get_model("integrations", "ApiKey")
    for k in ApiKey.objects.all():
        old = k.scope or {}
        forms = {}
        for key, fields in (old.get("forms") or {}).items():
            forms[key] = list(fields) if set(fields) <= set(OPS) else ["read", "update"]
        if k.allow_delete or k.allowed_actions:
            booking = set(forms.get("booking", [])) | {"read", "update"}
            forms["booking"] = [o for o in OPS if o in booking | ({"delete"} if k.allow_delete
                                                                  else set())]
        users = old.get("users")
        k.scope = {"forms": forms, **({"users": ["read"]} if users is True else
                                      {"users": users} if isinstance(users, list) else {})}
        k.save(update_fields=["scope"])


class Migration(migrations.Migration):
    dependencies = [("integrations", "0005_api_key_actions")]

    operations = [
        migrations.RunPython(to_operations, migrations.RunPython.noop),
        migrations.RemoveField(model_name="apikey", name="allow_delete"),
        migrations.RemoveField(model_name="apikey", name="allowed_actions"),
    ]
