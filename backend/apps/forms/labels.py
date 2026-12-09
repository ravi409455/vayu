"""Answers as people read them: a choice's label, a list item's or a person's name, an
inspection type's form name, a date as dd-mm-yyyy. Shared by the Excel reports, the entries page
and webhooks' `| label` values, so all three say the same words."""
from datetime import datetime
from typing import Any

from django.utils import timezone

from apps.accounts.models import User

from .fieldtypes import IST
from .models import Field, Form, FormType, MasterListItem

WHEN_FORMAT = "%d-%m-%Y %I:%M %p"         # a date and time as people write it (reports, Lookups)
__all__ = ["IST", "WHEN_FORMAT", "Names"]


class Names:
    """Words for stored keys (a city, a car, a person, an inspection type), loaded once."""

    def __init__(self) -> None:
        self.lists = {(i.list.key, i.key): i.label
                      for i in MasterListItem.objects.select_related("list")}
        self.people = {str(u.pk): u.name or u.username for u in User.objects.all()}
        self.types = dict(Form.objects.filter(type=FormType.CUSTOM)
                          .values_list("inspection_type", "name"))

    def text(self, f: Field | None, v: Any) -> str:
        """An answer as people read it."""
        if v is None or v == "" or v == []:
            return ""
        if isinstance(v, bool):
            return "Yes" if v else "No"
        if isinstance(v, datetime):           # India time; one saved without a zone as it is
            return (timezone.localtime(v) if timezone.is_aware(v) else v).strftime(
                WHEN_FORMAT)
        named = self._named(f, v) if f is not None else None
        if named is not None:
            return named
        if isinstance(v, list):
            return ", ".join(str(x) for x in v)
        return _number(v) if isinstance(v, float) else str(v)

    def _named(self, f: Field, v: Any) -> str | None:
        """The words for a stored key or format, by question type; None: plain text will do."""
        if f.type in ("single_choice", "multi_choice"):
            labels = {o.get("key"): o.get("label") for o in f.config.get("options") or []
                      if isinstance(o, dict)}
            return ", ".join(str(labels.get(x) or x) for x in (v if isinstance(v, list) else [v]))
        if f.type == "master_list":
            return self.lists.get((f.config.get("list"), v), str(v))
        if f.type == "user_picker":
            return self.people.get(str(v), str(v))
        if f.type == "lookup" and isinstance(v, dict):   # the picked entry, as its row read
            return str(v.get("label") or "")
        if f.type == "form_choice":
            return self.types.get(v, str(v))
        if f.type == "gps" and isinstance(v, dict):
            return f"{v.get('lat')}, {v.get('lng')}"
        if f.type in ("date", "datetime") and isinstance(v, str):
            try:
                when = datetime.fromisoformat(v)
            except ValueError:
                return v
            return when.strftime("%d-%m-%Y") if f.type == "date" else self.text(None, when)
        return None


def _number(v: float) -> str:
    """12.50 -> "12.5", 3.0 -> "3", 123456.7 -> "123456.7": every digit, never 1.2e+05."""
    return f"{v:.6f}".rstrip("0").rstrip(".")
