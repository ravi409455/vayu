"""A question's default becomes a plain answer of its own kind, no longer a formula (owner,
2026-12-03): "TRUE" -> true, "200" -> 200, "\"petrol\"" -> "petrol" (a multi-choice ["petrol"]).
A default worked out from other answers ("NOT({timing.late})") has no plain value: it is dropped."""
from django.db import migrations

from apps.forms.formula import FormulaError, parse

NUMBERS = {"number", "currency", "user_picker"}
TEXTS = {"short_text", "long_text", "phone", "single_choice", "multi_choice", "master_list",
         "form_choice", "date", "time", "datetime"}


def plain(type_: str, text):
    """The answer a stored default formula holds for a question of [type_]; None if none."""
    if not isinstance(text, str):
        return text                                    # already plain
    try:
        t = parse(text)
    except FormulaError:
        return None
    if t.get("op") == "neg" and "num" in t["args"][0]:
        t = {"num": -t["args"][0]["num"]}
    if type_ == "yes_no" and "bool" in t:
        return t["bool"]
    if type_ in NUMBERS and "num" in t and (type_ != "user_picker" or float(t["num"]).is_integer()):
        return int(t["num"]) if type_ == "user_picker" else t["num"]
    if type_ in TEXTS and ("text" in t or ("num" in t and type_ in ("short_text", "long_text"))):
        v = t["text"] if "text" in t else str(t["num"])
        return [v] if type_ == "multi_choice" else v
    return None


def _fixed(d: dict) -> dict:
    """A field definition (or a field's config holder) with its default made plain."""
    config = dict(d.get("config") or {})
    if "default" not in config:
        return d
    v = plain(d.get("type", ""), config.pop("default"))
    if v is not None:
        config["default"] = v
    return {**d, "config": config}


def forwards(apps, schema_editor):
    Field = apps.get_model("forms", "Field")
    for f in Field.objects.filter(config__has_key="default"):
        f.config = _fixed({"type": f.type, "config": f.config})["config"]
        f.save(update_fields=["config"])
    LibraryItem = apps.get_model("forms", "LibraryItem")
    for item in LibraryItem.objects.all():
        d = item.definition
        new = ({**d, "fields": [_fixed(x) for x in d["fields"]]} if isinstance(d.get("fields"), list)
               else _fixed(d))
        if new != d:
            item.definition = new
            item.save(update_fields=["definition"])


class Migration(migrations.Migration):
    dependencies = [("forms", "0027_alter_field_type_alter_fieldkey_type")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
