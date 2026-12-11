"""Lookup questions (docs/plan-lookup-field.md): pick an earlier check-in, inspection or wrap-up
and copy chosen answers from it. Asked only on those parts (the phone builds the list from its
own leads, offline); a source is the check-in, the wrap-up or an inspection form. Here: where a
source's entries come from, the one check the list and a pick share, and the copy."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.utils import timezone

from .labels import IST, WHEN_FORMAT
from .models import Field, Form, FormType

OPS = ("same_person", "same_day", "before", "equals", "equals_field")
ORDERS = ("newest", "oldest")
MAX_SHOW, MAX_COPY = 4, 8
# the forms a Lookup may be asked on and read from (owner, 2026-12-09: where the list works)
PLACES = (FormType.START, FormType.CUSTOM, FormType.END)
PARTS = ("booking", "start", "inspection", "end")
# ponytail: the newest entries of a source only (one person's when the rules say so); a source
# with more entries than this that someone must pick from needs a search box and a DB filter
SCAN = 500
# why a pick is refused, by the rule it broke (words for the expert and Ops)
WHY = {"same_person": "Only your own check-ins can be picked.",
       "same_day": "Only one from the same day can be picked.",
       "before": "Only one earlier than this check-in can be picked.",
       "equals": "That one doesn't match what this list shows.",
       "equals_field": "That one doesn't match what this list shows."}


@dataclass
class Here:
    """The entry being filled: whose it is and its time (the rules compare with them), what it
    answered so far (equals_field), and its booking (never listed)."""

    by: int | None
    at: datetime = field(default_factory=timezone.now)
    booking: str | None = None
    answers: dict = field(default_factory=dict)


@dataclass
class Row:
    """One entry of a source, known by its booking's id (the phone always has it)."""

    id: str
    by: int | None
    at: datetime | None
    parts: dict


def source_form(key: Any) -> Form | None:
    """The form a Lookup reads: the check-in, the wrap-up or an inspection form."""
    if not isinstance(key, str):
        return None
    return Form.objects.filter(key=key, is_active=True, type__in=PLACES).first()


def when(v: Any) -> datetime | None:
    """A stored date and time; one saved without a zone is India time."""
    if not isinstance(v, str):
        return None
    try:
        at = datetime.fromisoformat(v)
    except ValueError:
        return None
    return at if timezone.is_aware(at) else at.replace(tzinfo=IST)


def _rows(form: Form, by: int | None) -> Iterable[Row]:
    """The source's entries, newest first, one per booking (its newest inspection); only [by]'s
    when given (a same_person rule)."""
    from apps.bookings.models import Inspection
    from apps.bookings.stages import InspectionStatus

    iq = Inspection.objects.select_related("booking").exclude(status=InspectionStatus.RELEASED)
    if form.type == FormType.START:
        iq = iq.filter(start_version__isnull=False)
    elif form.type == FormType.END:
        iq = iq.filter(status=InspectionStatus.SUBMITTED, end_version__isnull=False)
    else:
        iq = iq.filter(status=InspectionStatus.SUBMITTED, form_version__form=form)
    seen: set[str] = set()
    for i in (iq.filter(expert_id=by) if by else iq).order_by("-created_at")[:SCAN]:
        if str(i.booking_id) in seen:
            continue
        seen.add(str(i.booking_id))
        at = (when((i.answers.get("start") or {}).get("checkin_time"))
              if form.type == FormType.START else i.submitted_at)
        yield Row(str(i.booking_id), i.expert_id, at or i.created_at,
                  {"booking": i.booking.answers, **{p: i.answers.get(p) or {} for p in PARTS[1:]}})


def _value(row: Row, ref: str) -> Any:
    part, _, key = ref.partition(".")
    return (row.parts.get(part) or {}).get(key)


def _holds(rule: dict, row: Row, here: Here) -> bool:
    op = rule.get("op")
    if op == "same_person":
        return here.by is not None and row.by == here.by
    if op in ("same_day", "before"):
        if row.at is None:
            return False
        day = timezone.localtime(row.at, IST).date() == timezone.localtime(here.at, IST).date()
        return day if op == "same_day" else row.at < here.at
    if op == "equals":
        return _value(row, rule.get("ref", "")) == rule.get("value")
    if op == "equals_field":
        return _value(row, rule.get("ref", "")) == here.answers.get(rule.get("field"))
    return False


def why_not(config: dict, row: Row, here: Here) -> str | None:
    """The one check the list and a pick share: None when [row] may be picked here, else the
    words of the first rule it breaks. Never this entry's own booking."""
    if row.id == here.booking:
        return "This booking can't be picked for itself."
    broken = next((r for r in config.get("rules") or [] if not _holds(r, row, here)), None)
    return WHY.get(broken.get("op"), WHY["equals"]) if broken else None


def listed(config: dict, rows: Iterable[Row], here: Here, taken: set[str],
           current: str | None) -> list[Row]:
    """What the list shows, in order: entries that pass, without those another answer already
    picked when `once` (the current answer always listed). The phone runs the same rules
    (shared/rule-vectors/lookup_vectors.json)."""
    out = [r for r in rows if r.id == current or (
        why_not(config, r, here) is None and not (config.get("once") and r.id in taken))]
    newest = config.get("order") != "oldest"
    return sorted(out, key=lambda r: r.at or timezone.now(), reverse=newest)


def shown(v: Any) -> str:
    """A value as a row reads it (the phone writes the same): Yes / No, whole numbers without
    .0, a date and time as people write it, India time."""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    at = when(v) if isinstance(v, str) and "T" in v else None
    return timezone.localtime(at, IST).strftime(WHEN_FORMAT) if at else str(v)


def answer(config: dict, row: Row) -> dict:
    """The stored answer for picking [row]: its words and the copied answers, by part."""
    values = (_value(row, r) for r in config.get("show") or [])
    # text only: a list (photos' ids, several choices) never goes in the row's words
    words = [shown(v) for v in values if v not in (None, "") and not isinstance(v, list)]
    copied: dict[str, dict] = {}
    for r in config.get("copy") or []:          # by part, so rules reach them: x.copied.booking.km
        part, _, key = r.partition(".")
        copied.setdefault(part, {})[key] = _value(row, r)
    return {"id": row.id, "label": " · ".join(words), "copied": copied}


def _taken(f: Field) -> set[str]:
    """Bookings another answer of this question already picked (the `once` switch).
    ponytail: reads every answer holding this key; a day filter in the query once forms with a
    `once` Lookup reach tens of thousands of entries."""
    from apps.bookings.models import Inspection

    key, part = f.key, f.version.form.ns
    held = ((a.get(part) or {}).get(key) for a in Inspection.objects.filter(
        **{f"answers__{part}__{key}__isnull": False}).values_list("answers", flat=True))
    return {str(h["id"]) for h in held if isinstance(h, dict) and h.get("id")}


def _source_rows(f: Field, here: Here, own: bool = False) -> list[Row]:
    src = source_form(f.config.get("source"))
    mine = own or any(r.get("op") == "same_person" for r in f.config.get("rules") or [])
    return list(_rows(src, here.by if mine else None)) if src else []


def options(f: Field, here: Here, current: str | None = None, own: bool = False) -> list[dict]:
    """What a person may pick, as the web's picker shows it. [own]: only [here.by]'s entries,
    whatever the rules (an expert filling in sees what their phone would: their own jobs)."""
    taken = _taken(f) if f.config.get("once") else set()
    return [{**answer(f.config, r), "at": r.at.isoformat() if r.at else None}
            for r in listed(f.config, _source_rows(f, here, own), here, taken, current)]


def pick(f: Field, value: dict, here: Here) -> dict:
    """A new or changed answer: the picked entry must pass the rules (not `once`: two offline
    check-ins may pick the same one; rockwell checks the day) for this entry's person and time,
    so nobody copies an entry they could not see. Label and copied answers come from it."""
    from .fieldtypes import AnswerError

    row = next((r for r in _source_rows(f, here) if r.id == value["id"]), None)
    if row is None:
        raise AnswerError("INVALID_OPTION", "That one isn't in the list: not sent yet, or not "
                                            "one this check-in can pick.")
    why = why_not(f.config, row, here)
    if why:
        raise AnswerError("INVALID_OPTION", why)
    return answer(f.config, row)


ROW_STAGES = ("in_progress", "submitted", "completed")   # the stages a Lookup row's booking is in


def hidden_refs(config: dict, version: Any, key: str) -> list[str]:
    """The `show` / `copy` answers hidden from experts (at a stage a row's booking is in), when
    experts see this Lookup ([key] of [version]) at some stage: both questions' own access
    decides (owner, 2026-12-09/10). A Lookup experts never see may show and copy anything; one
    they see never carries an answer hidden from them onto their phone."""
    from apps.bookings.submissions import latest_published

    from .access import levels_by_stage

    seen = [stage for stage, levels in levels_by_stage(version, "expert").items()
            if levels.get(key, "hidden") != "hidden"]
    if not seen:
        return []
    src = source_form(config.get("source"))
    # a check-in or wrap-up row carries its booking's inspection too, of any inspection form
    inspections: list[Form | None] = [src] if src is not None and src.type == FormType.CUSTOM \
        else list(Form.objects.filter(type=FormType.CUSTOM, is_active=True))

    def first(kind: str) -> list[Form | None]:
        return [Form.objects.filter(type=kind).first()]

    forms = {"booking": first(FormType.BOOKING), "start": first(FormType.START),
             "end": first(FormType.END), "inspection": inspections}
    hidden: set[str] = set()
    for part, group in forms.items():
        for form in group:
            # the form being published reads as it will be
            published = version if form and form.id == version.form_id else \
                latest_published(form) if form else None
            if published is None:
                continue
            # a row is another of the expert's bookings, from its check-in to completed: hidden
            # at any of those stages counts
            by_stage = levels_by_stage(published, "expert")
            hidden |= {f"{part}.{k}" for stage in ROW_STAGES
                       for k, level in by_stage.get(stage, {}).items() if level == "hidden"}
    refs = [*(config.get("show") or []), *(config.get("copy") or [])]
    return sorted(set(refs) & hidden)
