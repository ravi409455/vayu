"""The entries list's answer filter: the same chips and format as the bookings list
([[question, "answer,answer"]...], match all / any; apps.bookings.answers_filter), read straight
from each entry's own answers."""
import json
from typing import Any

from django.db.models import Q, QuerySet

from apps.bookings.answers_filter import MAX_ANSWERS, NOT_FILLED, TYPED, TYPES
from apps.core.errors import fail
from apps.forms.models import Field, FormVersion


def answer_fields(version: FormVersion) -> list[dict[str, Any]]:
    """The questions the list can filter by: the live version's choices and yes/no."""
    out = []
    for f in Field.objects.filter(version=version, type__in=TYPES).order_by(
            "section__page__order", "section__order", "order", "id"):
        if "__" in f.key:      # would read as a lookup in answers__<key>: never filterable
            continue
        options: list[dict[str, Any]] = (
            [{"value": "true", "label": "Yes"}, {"value": "false", "label": "No"}]
            if f.type == "yes_no" else
            [{"value": o["key"], "label": o.get("label", o["key"])}
             for o in f.config.get("options") or [] if isinstance(o, dict) and "key" in o])
        if f.config.get("allow_typed") is True:
            options.append({"value": TYPED, "label": "Typed answer"})
        out.append({"field": f.key, "label": f.label, "type": f.type, "form": "",
                    "options": options})
    return out


def _pairs(raw: str) -> list[list[str]]:
    try:
        pairs = json.loads(raw)
        if not (isinstance(pairs, list) and 0 < len(pairs) <= MAX_ANSWERS and all(
                isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x)
                for x in pairs)):
            raise ValueError
    except (ValueError, RecursionError):
        raise fail("BAD_FILTER", f"Send 1 to {MAX_ANSWERS} [question, answers] pairs.") from None
    return pairs


def _rule(row: dict[str, Any], value: str) -> Q:
    path = f"answers__{row['field']}"
    values = list(dict.fromkeys(value.split(",")))
    choices = [o["value"] for o in row["options"] if o["value"] != TYPED]
    if set(values) - set(choices) - {NOT_FILLED, TYPED}:
        raise fail("BAD_FILTER", "Choose one of the question's answers.")
    rule = Q(pk__in=[])
    filled = Q(**{"answers__has_key": row["field"]}) & ~Q(**{path: None}) & ~Q(**{path: []})
    for v in values:
        if v == NOT_FILLED:
            rule |= ~filled
        elif v == TYPED:
            rule |= filled & ~Q(**({f"{path}__contained_by": choices}
                                   if row["type"] == "multi_choice" else {f"{path}__in": choices}))
        elif row["type"] == "yes_no":
            rule |= Q(**{path: v == "true"})
        elif row["type"] == "multi_choice":
            rule |= Q(**{f"{path}__contains": [v]})
        else:
            rule |= Q(**{path: v})
    return rule


def by_answers(qs: QuerySet[Any], version: FormVersion, raw: str, match: str) -> QuerySet[Any]:
    """Entries with these answers; each pair matches any of its answers, [match] "all" needs
    every pair, "any" one."""
    if match not in ("all", "any"):
        raise fail("BAD_FILTER", "match is all or any.")
    rows = {r["field"]: r for r in answer_fields(version)}
    rules = []
    for field, value in _pairs(raw):
        if field not in rows:
            raise fail("BAD_FILTER", "Choose a question from the list.")
        rules.append(_rule(rows[field], value))
    combined = rules[0]
    for r in rules[1:]:
        combined = combined & r if match == "all" else combined | r
    return qs.filter(combined)
