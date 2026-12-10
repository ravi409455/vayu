"""API keys hold per-form operations (create, read, update, delete) instead of field lists,
a delete switch and booking action switches (owner, 2026-12-10)."""
from django.db import migrations, models

OPS = ("create", "read", "update", "delete")
# what each kind of form has an API for (as apps/integrations/ext_views.ALLOWED, copied: a
# migration imports no app code)
# rockwell's key (apps/platform/setup/rockwell.py): never more than it needs, and what setup gave
# it before this change, so setup adds only what is new (Booking read) and never gives back what
# an Admin removed
ROCKWELL = {"pdi": ("read", "update"), "used_car": ("read", "update"), "ev": ("read", "update"),
            "review": ("read", "update"), "start": ("read",), "booking": ("read",)}
ROCKWELL_GIVEN = ["ev", "pdi", "review", "start", "used_car", "users"]
ALLOWED = {"booking": OPS, "entry": ("create", "read", "update"), "custom": ("read", "update"),
           "review": ("read", "update"), "start": ("read",), "end": ("read",)}


def operations_of(fields: list, kind: str, may_delete: bool) -> list:
    """An old form entry as operations: field keys meant read and write, so create, read and
    update, within what the form has an API for; the delete switch counted on the booking form
    only. A list already in the new shape is kept (with read)."""
    got = set(fields) if set(fields) <= set(OPS) else {"create", "read", "update"}
    if kind == "booking" and may_delete:
        got.add("delete")
    got = (got | {"read"}) & set(ALLOWED.get(kind, ()))
    return [o for o in OPS if o in got]


def to_operations(apps, schema_editor):
    ApiKey, Form = apps.get_model("integrations", "ApiKey"), apps.get_model("forms", "Form")
    kinds = dict(Form.objects.values_list("key", "type"))
    for k in ApiKey.objects.all():
        old = k.scope or {}
        forms = {key: operations_of(fields, kinds[key], k.allow_delete)
                 for key, fields in (old.get("forms") or {}).items() if key in kinds}
        # a booking action needed the booking form in the key already: update is in its list
        if k.name == "Rockwell":
            forms = {f: [o for o in ops if o in ROCKWELL.get(f, ())] for f, ops in forms.items()}
            k.setup_grants = ROCKWELL_GIVEN
        users = old.get("users")
        k.scope = {"forms": {f: ops for f, ops in forms.items() if ops},
                   **({"users": ["read"]} if users else {})}
        k.save(update_fields=["scope", "setup_grants"])


class Migration(migrations.Migration):
    dependencies = [("integrations", "0005_api_key_actions"), ("forms", "0033_lookup_type")]

    operations = [
        migrations.AddField(model_name="apikey", name="setup_grants",
                            field=models.JSONField(blank=True, default=list)),
        # one way: the old field lists are not kept, so a step back leaves keys as they are now
        migrations.RunPython(to_operations, migrations.RunPython.noop),
        migrations.RemoveField(model_name="apikey", name="allow_delete"),
        migrations.RemoveField(model_name="apikey", name="allowed_actions"),
    ]
