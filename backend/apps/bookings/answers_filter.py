"""Filter bookings by an answer in their inspection (owner, 2026-11-24): generic, for any choice or
yes/no field the person may see, e.g. "Payment verified?: not filled" or "Pay later". Nothing here
knows about payments; payments are ordinary wrap-up fields."""
import json
from typing import Any

from django.db.models import Exists, OuterRef, Q
from rest_framework.exceptions import ValidationError

from apps.forms.access import STAGES, hidden_inspection_forms, levels_for
from apps.forms.models import Field, Form, FormType, FormVersion

from .models import BookingReview, Inspection
from .submissions import latest_published

TYPES = ("single_choice", "multi_choice", "yes_no")
NOT_FILLED = "__none__"
TYPED = "__typed__"                        # any answer the expert typed (not one of the choices)
MAX_ANSWERS = 10                           # answer filters in one request: each is a sub-query
PARTS: dict[str, str] = {FormType.START: "start", FormType.CUSTOM: "inspection",
                         FormType.END: "end", FormType.REVIEW: "review"}
FORM_WORD: dict[str, str] = {FormType.START: "Check-in", FormType.END: "Wrap-up",
                             FormType.REVIEW: "Review"}


def fields_for(user, inspection_type: str | None = None) -> list[dict]:
    """The fields this person may filter by: in the forms in use now, not hidden from them once a
    job is done. A key used by several inspection forms is one row (its choices joined).
    [inspection_type]: only that type's inspection questions (plus the check-in and wrap-up,
    which every type shares), as Ops pick a type first."""
    return [{k: v for k, v in r.items() if k != "forms"} for r in _rows(user, inspection_type)]


def _rows(user, inspection_type: str | None = None) -> list[dict]:
    """fields_for, plus per row the forms where the field is visible to this person ("forms"):
    the filter looks only at inspections made with those, never at a form that hides it."""
    from apps.accounts.permissions import scope_for

    hidden_forms = set(hidden_inspection_forms(user))
    types = [t for t in PARTS if t != FormType.REVIEW or scope_for(user, "review.fill")]
    rows: dict[str, dict[str, Any]] = {}
    for form in Form.objects.filter(is_active=True, type__in=types).order_by("type", "name"):
        if form.id in hidden_forms:
            continue
        other_type = form.type == FormType.CUSTOM and form.inspection_type != inspection_type
        if inspection_type and other_type:
            continue
        version = latest_published(form)
        if version is None:
            continue
        levels = {} if user.role == "admin" else levels_for(version, user.role, "completed")
        part = PARTS[form.type]
        for f in Field.objects.filter(version=version, type__in=TYPES).order_by(
                "section__page__order", "section__order", "order", "id"):
            if user.role != "admin" and levels.get(f.key, "hidden") == "hidden":
                continue
            choices = [o for o in f.config.get("options") or []
                       if isinstance(o, dict) and "key" in o]
            options: list[dict[str, Any]] = (
                [{"value": "true", "label": "Yes"}, {"value": "false", "label": "No"}]
                       if f.type == "yes_no" else
                       [{"value": o["key"], "label": o.get("label", o["key"])} for o in choices])
            new: dict[str, Any] = {
                "field": f"{part}.{f.key}", "label": f.label, "type": f.type, "options": [],
                "form": FORM_WORD.get(form.type, form.name), "forms": []}
            row = rows.setdefault(f"{part}.{f.key}", new)
            row["forms"].append(form.id)
            known = {o["value"] for o in row["options"]}
            row["options"] += [o for o in options if o["value"] not in known]
            if f.config.get("allow_typed") is True and TYPED not in known:
                row["options"].append({"value": TYPED, "label": "Typed answer"})
            if form.name not in row["form"] and form.type == FormType.CUSTOM:
                row["form"] += f", {form.name}"
    return list(rows.values())


def apply(qs, user, field: str, value: str, own: bool = False):
    """Bookings whose submitted inspection has this answer (or, NOT_FILLED, has none). Only an
    inspection where this person could see the field counts: its own form version, at the
    booking's stage now; [own]: only their own inspections (submissions.view "own")."""
    return qs.filter(_rule(_rows(user), user, field, value, own))


def apply_many(qs, user, raw: str, match: str, own: bool = False):
    """Several answer filters at once (owner, 2026-11-30): `raw` is JSON, a list of
    [field, "value,value"] pairs; each pair matches any of its values; `match` "all" needs every
    pair to match, "any" just one. e.g. [["inspection.tyres", "critical,major"],
    ["end.payment_verified", "mismatch"]]."""
    try:
        pairs = json.loads(raw)
        if not (isinstance(pairs, list) and 0 < len(pairs) <= MAX_ANSWERS and all(
                isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x)
                for x in pairs)):
            raise ValueError
    except (ValueError, RecursionError) as e:              # RecursionError: absurdly nested JSON
        raise ValidationError({"answers": f"Send 1 to {MAX_ANSWERS} [field, values] pairs."}) from e
    if match not in ("all", "any"):
        raise ValidationError({"match": "Use all or any."})
    rows = _rows(user)
    rules = [_rule(rows, user, field, value, own) for field, value in pairs]
    combined = rules[0]
    for r in rules[1:]:
        combined = combined & r if match == "all" else combined | r
    return qs.filter(combined)


def _rule(rows: list[dict], user, field: str, value: str, own: bool) -> Q:
    row = next((r for r in rows if r["field"] == field), None)
    if row is None:
        raise ValidationError({"answer": "Choose a field from the list."})
    part, key = field.split(".", 1)
    done: Any
    if part == "review":                  # Ops' Review: its own answers, never an expert's
        pinned, prefix = "version", "answers"
        done = BookingReview.objects.filter(booking=OuterRef("pk"),
                                            version__form_id__in=row["forms"])
    else:
        pinned = {"inspection": "form_version", "start": "start_version",
                  "end": "end_version"}[part]
        prefix = f"answers__{part}"
        done = Inspection.objects.filter(booking=OuterRef("pk"), status="submitted",
                                         **{f"{pinned}__form_id__in": row["forms"]})
        if own:
            done = done.filter(expert=user)
    path = f"{prefix}__{key}"
    done = done.filter(_visible(user, pinned, row["forms"], key))
    # one answer or several (any of them): Critical,Major; each once, and each must be a real
    # choice, so a value list is never longer than the field's own choices
    values = list(dict.fromkeys(value.split(",")))
    if set(values) - {o["value"] for o in row["options"]} - {NOT_FILLED}:
        raise ValidationError({"value": "Choose one of the field's answers."})
    rule = Q(pk__in=[])
    picked = [v for v in values if v not in (NOT_FILLED, TYPED)]
    if TYPED in values:
        choices = [o["value"] for o in row["options"] if o["value"] != TYPED]
        filled = done.filter(**{f"{prefix}__has_key": key}).exclude(**{path: None})
        typed = (filled.exclude(**{path: []}).exclude(**{f"{path}__contained_by": choices})
                 if row["type"] == "multi_choice" else filled.exclude(**{f"{path}__in": choices}))
        rule |= Q(Exists(typed))
    if picked:
        said = Q(pk__in=[])
        for v in picked:
            if row["type"] == "yes_no":
                said |= Q(**{path: v == "true"})
            elif row["type"] == "multi_choice":
                said |= Q(**{f"{path}__contains": [v]})
            else:
                said |= Q(**{path: v})
        rule |= Q(Exists(done.filter(said)))
    if NOT_FILLED in values:
        filled = done.filter(**{f"{prefix}__has_key": key}).exclude(**{path: None}) \
            .exclude(**{path: []})
        rule |= Q(Exists(done)) & ~Q(Exists(filled))
    return rule


def _visible(user, pinned: str, forms: list[int], key: str) -> Q:
    """Inspections (or Reviews) whose own form version shows `key` to this person at the
    booking's stage now.
    Fails closed: a version or stage where it is hidden (or absent) never matches."""
    if user.role == "admin":
        return Q()
    allowed = Q(pk__in=[])
    for version in FormVersion.objects.filter(form_id__in=forms, status="published"):
        stages = [st for st in STAGES
                  if levels_for(version, user.role, st).get(key, "hidden") != "hidden"]
        if stages:
            allowed |= Q(**{f"{pinned}_id": version.id}, booking__stage__in=stages)
    return allowed
