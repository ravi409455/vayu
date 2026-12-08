"""Green is now only what Admin marks green (owner, 2026-12-08): a fine answer without a colour is
plain. Answers that printed green before, only because of the old automatic rule, get green written
down once, in every version and the Library, so reports look the same. "Not able to check" stays
plain."""
from django.db import migrations

CHOICE = ("single_choice", "multi_choice")
NOT_CHECKED = ("not_checked", "not_able_to_check")


def _marked(options):
    if not isinstance(options, list) or not any(
            isinstance(o, dict) and (o.get("tone") or o.get("is_defect")) for o in options):
        return None
    out = [{**o, "tone": "ok"} if isinstance(o, dict) and not o.get("tone")
           and not o.get("is_defect") and o.get("key") not in NOT_CHECKED else o for o in options]
    return out if out != options else None


def _field_def(d):
    """A field definition (a Library field, or one in a Library section) with its options marked."""
    if not isinstance(d, dict) or d.get("type") not in CHOICE:
        return d
    options = _marked((d.get("config") or {}).get("options"))
    return d if options is None else {**d, "config": {**d["config"], "options": options}}


def forward(apps, schema_editor):
    Field = apps.get_model("forms", "Field")
    LibraryItem = apps.get_model("forms", "LibraryItem")
    for f in Field.objects.filter(type__in=CHOICE).only("id", "config"):
        options = _marked((f.config or {}).get("options"))
        if options is not None:     # update(): published versions too (their look stays the same)
            Field.objects.filter(pk=f.pk).update(config={**f.config, "options": options})
    LibraryRevision = apps.get_model("forms", "LibraryRevision")
    for model in (LibraryItem, LibraryRevision):     # past revisions too: no change shows
        for row in model.objects.select_related(*(("item",) if model is LibraryRevision else ())):
            kind = row.item.kind if model is LibraryRevision else row.kind
            d = row.definition
            new = ({**d, "fields": [_field_def(x) for x in d.get("fields", [])]}
                   if kind == "section" and isinstance(d, dict) else _field_def(d))
            if new != d:
                model.objects.filter(pk=row.pk).update(definition=new)


class Migration(migrations.Migration):
    dependencies = [("forms", "0031_drop_entry_columns")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
