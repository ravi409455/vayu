"""Lookup questions (docs/plan-lookup-field.md): pick an entry already submitted in a form (this
one too) and copy chosen answers from it. Here: where a source form's entries come from, the list a
person may pick from, and the check of a pick. The phone builds the same list from its own data."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from django.utils import timezone

from .models import Field, Form, FormType

IST = ZoneInfo("Asia/Kolkata")
OPS = ("same_person", "same_day", "before", "equals", "equals_field")
ORDERS = ("newest", "oldest")
MAX_SHOW, MAX_COPY = 4, 8
# ponytail: the newest entries of a source only (one person's when the rules say so); a source
# with more entries than this that someone must pick from needs a search box and a DB filter
SCAN = 500
INSPECTION_PARTS = ("booking", "start", "inspection", "end")


@dataclass
class Here:
    """The entry being filled: whose it is and its time (the rules compare with them), what it
    answered so far (equals_field), and itself (never listed): its booking or entry id."""

    by: int | None
    at: datetime = field(default_factory=timezone.now)
    booking: str | None = None
    entry: str | None = None
    answers: dict = field(default_factory=dict)


@dataclass
class Row:
    """One entry of a source form, as a Lookup reads it."""

    id: str
    by: int | None
    at: datetime | None
    parts: dict
    booking: str | None = None


def source_form(key: Any) -> Form | None:
    """The form a Lookup reads: any live form but the Review (Ops' own judgement)."""
    if not isinstance(key, str):
        return None
    return Form.objects.filter(key=key, is_active=True).exclude(type=FormType.REVIEW).first()


def parts_of(form: Form) -> tuple[str, ...]:
    """The parts an entry of [form] answers, so the refs `show` and `copy` may name."""
    if form.type == FormType.ENTRY:
        return ("entry",)
    return ("booking",) if form.type == FormType.BOOKING else INSPECTION_PARTS


def when(v: Any) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        at = datetime.fromisoformat(v)
    except ValueError:
        return None
    return at if timezone.is_aware(at) else at.replace(tzinfo=IST)


def _rows(form: Form, by: int | None) -> Iterable[Row]:
    """The source's entries, newest first; only [by]'s when given (a same_person rule)."""
    from apps.bookings.models import Booking, Inspection
    from apps.bookings.stages import InspectionStatus
    from apps.entries.models import Entry, EntryStatus

    if form.type == FormType.ENTRY:
        qs = Entry.objects.filter(form=form, status=EntryStatus.SUBMITTED)
        for e in (qs.filter(created_by_id=by) if by else qs).order_by("-submitted_at")[:SCAN]:
            yield Row(str(e.id), e.created_by_id, e.submitted_at, {"entry": e.answers})
        return
    if form.type == FormType.BOOKING:
        bq = Booking.objects.all()
        for b in (bq.filter(created_by_id=by) if by else bq).order_by("-created_at")[:SCAN]:
            yield Row(str(b.id), b.created_by_id, b.created_at, {"booking": b.answers}, str(b.id))
        return
    iq = Inspection.objects.select_related("booking").exclude(status=InspectionStatus.RELEASED)
    if form.type == FormType.START:
        iq = iq.filter(start_version__isnull=False)
    elif form.type == FormType.END:
        iq = iq.filter(status=InspectionStatus.SUBMITTED, end_version__isnull=False)
    else:
        iq = iq.filter(status=InspectionStatus.SUBMITTED, form_version__form=form)
    seen: set[str] = set()
    for i in (iq.filter(expert_id=by) if by else iq).order_by("-created_at")[:SCAN]:
        # one entry per booking, its newest inspection; known by the booking's id, which the
        # phone always has (an inspection's id it may not)
        if str(i.booking_id) in seen:
            continue
        seen.add(str(i.booking_id))
        at = (when((i.answers.get("start") or {}).get("checkin_time"))
              if form.type == FormType.START else i.submitted_at)
        yield Row(str(i.booking_id), i.expert_id, at or i.created_at,
                  {"booking": i.booking.answers, **{p: i.answers.get(p) or {}
                                                    for p in INSPECTION_PARTS[1:]}},
                  str(i.booking_id))


def _value(row: Row, ref: str) -> Any:
    part, _, key = ref.partition(".")
    return (row.parts.get(part) or {}).get(key)


def _day(at: datetime) -> Any:
    return timezone.localtime(at, IST).date()


def _holds(rule: dict, row: Row, here: Here) -> bool:
    op = rule.get("op")
    if op == "same_person":
        return here.by is not None and row.by == here.by
    if op in ("same_day", "before"):
        if row.at is None:
            return False
        return _day(row.at) == _day(here.at) if op == "same_day" else row.at < here.at
    if op == "equals":
        return _value(row, rule.get("ref", "")) == rule.get("value")
    if op == "equals_field":
        return _value(row, rule.get("ref", "")) == here.answers.get(rule.get("field"))
    return False


def _shown(v: Any) -> str:
    """A value as the row reads it: a date and time as people write it, India time."""
    at = when(v) if isinstance(v, str) and "T" in v else None
    return timezone.localtime(at, IST).strftime("%d-%m-%Y %I:%M %p") if at else str(v)


def _answer(f: Field, row: Row) -> dict:
    c = f.config
    values = (_value(row, r) for r in c.get("show") or [])
    # text only: a list (photos' ids, several choices) never goes in the row's words
    shown = [_shown(v) for v in values if v not in (None, "") and not isinstance(v, list)]
    copied: dict[str, dict] = {}
    for r in c.get("copy") or []:                # by part, so rules reach them: x.copied.booking.km
        part, _, key = r.partition(".")
        copied.setdefault(part, {})[key] = _value(row, r)
    return {"id": row.id, "label": " · ".join(shown), "copied": copied}


def _taken(f: Field, form: Form) -> set[str]:
    """Entries another answer of this question already picked (the `once` switch).
    ponytail: reads every answer holding this key; a day filter in the query once forms with a
    `once` Lookup reach tens of thousands of entries."""
    from apps.bookings.models import Booking, Inspection
    from apps.entries.models import Entry

    key, part = f.key, form.ns
    held: Iterable[Any]
    if form.type == FormType.ENTRY:
        held = (a.get(key) for a in Entry.objects.filter(form=form)
                .values_list("answers", flat=True))
    elif form.type == FormType.BOOKING:
        held = (a.get(key) for a in Booking.objects.filter(**{f"answers__{key}__isnull": False})
                .values_list("answers", flat=True))
    else:
        held = ((a.get(part) or {}).get(key) for a in Inspection.objects.filter(
            **{f"answers__{part}__{key}__isnull": False}).values_list("answers", flat=True))
    return {str(h["id"]) for h in held if isinstance(h, dict) and h.get("id")}


def _listed(f: Field, here: Here, current: str | None = None) -> list[tuple[Row, bool]]:
    """(entry, may be picked) for the rules and `once`; the current answer always listed."""
    c = f.config
    src = source_form(c.get("source"))
    if src is None:
        return []
    rules = c.get("rules") or []
    mine = any(r.get("op") == "same_person" for r in rules)
    taken = _taken(f, f.version.form) if c.get("once") else set()
    out = []
    for row in _rows(src, here.by if mine else None):
        if row.id == here.entry or (row.booking is not None and row.booking == here.booking):
            continue
        ok = all(_holds(r, row, here) for r in rules)
        if row.id == current or (ok and row.id not in taken):
            out.append((row, ok))
    out.sort(key=lambda x: x[0].at or timezone.now(), reverse=c.get("order") != "oldest")
    return out


def options(f: Field, here: Here, current: str | None = None) -> list[dict]:
    """What a person may pick, as the web's picker shows it."""
    return [{**_answer(f, row), "at": row.at.isoformat() if row.at else None}
            for row, _ in _listed(f, here, current)]


def pick(f: Field, value: Any, here: Here) -> dict:
    """A new or changed answer: the picked entry must pass the rules (not `once`: two offline
    check-ins may pick the same one; rockwell checks the day) for this entry's person and time,
    so nobody copies an entry they could not see. Label and copied answers come from it."""
    from .fieldtypes import AnswerError

    wanted = value.get("id") if isinstance(value, dict) else None
    if not isinstance(wanted, str) or not wanted:
        raise AnswerError("INVALID_TYPE", "Pick one from the list.")
    src = source_form(f.config.get("source"))
    rules = f.config.get("rules") or []
    mine = any(r.get("op") == "same_person" for r in rules)
    for row in (_rows(src, here.by if mine else None) if src else []):
        if row.id == wanted and all(_holds(r, row, here) for r in rules) \
                and row.id != here.entry and not (row.booking and row.booking == here.booking):
            return _answer(f, row)
    raise AnswerError("INVALID_OPTION", "Not one of the options.")
