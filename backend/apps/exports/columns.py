"""The columns a report can hold and each booking's value in them.

A column is a question of a form ("booking.city", "start.selfie", "inspection.odometer",
"end.payment_amount", "review.total_fee") or a fact about the booking ("sys.stage"). Its type
(Text, Number, Money, Date, Date and time, Yes/No; Links for files) says how a cell is written.
A person only ever gets what they may see: a question hidden from them, a form whose answers
they may not see, or the Review without "Fill review" is never offered and comes out blank."""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from django.conf import settings
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.permissions import scope_for
from apps.bookings.dashboards import STAGE_LABELS
from apps.bookings.models import Booking, BookingReview, Inspection
from apps.bookings.submissions import latest_published
from apps.forms.access import hidden_inspection_forms, levels_for
from apps.forms.fieldtypes import TYPES as FIELD_TYPES
from apps.forms.models import Field, Form, FormType, MasterListItem
from apps.media import storage as media_storage
from apps.media.models import KINDS, MediaAsset

TYPES = ("text", "number", "money", "date", "datetime", "yes_no", "links")
PARTS: dict[str, str] = {FormType.BOOKING: "booking", FormType.START: "start",
                         FormType.CUSTOM: "inspection", FormType.END: "end",
                         FormType.REVIEW: "review"}
FORM_WORDS = {"booking": "Booking", "start": "Check-in", "inspection": "Inspection",
              "end": "Wrap-up", "review": "Review", "sys": "Booking facts"}
# facts about a booking: ref -> (name, type); timing ones need permission to see timing
FACTS: dict[str, tuple[str, str]] = {
    "sys.stage": ("Stage", "text"),
    "sys.created_at": ("Created at", "datetime"),
    "sys.expert_username": ("Expert username", "text"),
    "sys.arrived_at": ("Checked in at", "datetime"),
    "sys.finished_at": ("Submitted at", "datetime"),
    "sys.late_minutes": ("Minutes late", "number"),
    "sys.duration_minutes": ("Inspection minutes", "number"),
}
TIMING = {"sys.late_minutes", "sys.duration_minutes"}


def default_type(f: Field) -> str:
    """The column type a question starts with."""
    if f.type in KINDS:
        return "links"
    if f.type == "currency" or (f.type == "calc" and f.config.get("money")):
        return "money"
    return {"number": "number", "calc": "number", "date": "date", "datetime": "datetime",
            "yes_no": "yes_no"}.get(f.type, "text")


@dataclass
class Choice:
    ref: str
    label: str
    form: str
    type: str                    # the column type it starts with
    field: Field | None = None


def _may(user, key: str) -> bool:
    return scope_for(user, key) is not None


def catalog(user) -> dict[str, Choice]:
    """ref -> Choice: every column this person may put in a report, in form order. The forms in
    use now; an inspection question several inspection forms share is one column."""
    out: dict[str, Choice] = {}
    hidden_forms = set(hidden_inspection_forms(user))
    see_answers = _may(user, "submissions.view")
    for form in Form.objects.filter(is_active=True).order_by("type", "name"):
        part = PARTS.get(form.type)
        if part is None or (part in ("start", "inspection", "end") and not see_answers) \
                or (part == "review" and not _may(user, "review.fill")) or form.id in hidden_forms:
            continue
        version = latest_published(form)
        if version is None:
            continue
        levels = {} if user.role == "admin" else levels_for(version, user.role, "completed")
        for f in Field.objects.filter(version=version).order_by(
                "section__page__order", "section__order", "order", "id"):
            ref = f"{part}.{f.key}"
            wanted = FIELD_TYPES[f.type].value or f.type in KINDS
            if ref in out or not wanted or (
                    user.role != "admin" and levels.get(f.key, "hidden") == "hidden"):
                continue
            out[ref] = Choice(ref, f.label or f.key, FORM_WORDS[part], default_type(f), f)
    timing = _may(user, "bookings.review_timing")
    for ref, (label, kind) in FACTS.items():
        if ref not in TIMING or timing:
            out[ref] = Choice(ref, label, FORM_WORDS["sys"], kind)
    return out


def _counted(done: list[Inspection], b: Booking) -> Inspection | None:
    """Booking.counted_inspection over its already-loaded submitted rows, oldest first."""
    if b.conflict:
        return done[0] if len(done) > 1 else None
    return done[-1] if done else None


class Values:
    """Each booking's raw answers per part, blank where this person may not see them."""

    def __init__(self, user, bookings: list[Booking]):
        self.user = user
        ids = [b.id for b in bookings]
        by_booking: dict[Any, list[Inspection]] = {}
        for i in (Inspection.objects.filter(booking_id__in=ids, status="submitted")
                  .select_related("form_version", "start_version", "end_version")
                  .order_by("submitted_at", "id")):
            by_booking.setdefault(i.booking_id, []).append(i)
        self.insp = {b.id: _counted(by_booking.get(b.id, []), b) for b in bookings}
        self.review = {r.booking_id: r for r in BookingReview.objects.filter(booking_id__in=ids)
                       .select_related("version")}
        self.hidden_forms = set(hidden_inspection_forms(user))
        self.see_answers = _may(user, "submissions.view")
        self.see_review = _may(user, "review.fill")
        self._levels: dict[tuple[int, str], dict[str, str]] = {}
        from apps.bookings.services import booking_form_version

        self.booking_version = booking_form_version()       # once, not per cell

    def _level(self, version, stage: str, key: str) -> str:
        if self.user.role == "admin":
            return "edit"
        if version is None:
            return "hidden"
        if (version.id, stage) not in self._levels:
            self._levels[(version.id, stage)] = levels_for(version, self.user.role, stage)
        return self._levels[(version.id, stage)].get(key, "hidden")

    def raw(self, b: Booking, ref: str) -> Any:
        part, _, key = ref.partition(".")
        if part == "sys":
            return _fact(b, key, self.insp.get(b.id))
        if part == "booking":
            if self._level(self.booking_version, b.stage, key) == "hidden":
                return None
            return b.answers.get(key)
        if part == "review":
            r = self.review.get(b.id)
            if not self.see_review or r is None or \
                    self._level(r.version, b.stage, key) == "hidden":
                return None
            return r.answers.get(key)
        insp = self.insp.get(b.id)
        if insp is None or not self.see_answers or insp.form_version.form_id in self.hidden_forms:
            return None
        version = insp.pinned().get(part)
        if self._level(version, b.stage, key) == "hidden":
            return None
        return (insp.answers.get(part) or {}).get(key)


def _fact(b: Booking, key: str, insp: Inspection | None) -> Any:
    if key == "stage":
        return STAGE_LABELS.get(b.stage, b.stage)
    if key == "created_at":
        return b.created_at
    if key == "expert_username":
        return b.assigned_expert.username if b.assigned_expert else None
    if key == "arrived_at":
        return b.arrived_at
    if key == "finished_at":
        return insp.submitted_at if insp else None
    return getattr(b, key)                                 # late_minutes, duration_minutes


class Names:
    """Words for stored keys (a city, a car, a person, an inspection type), loaded once."""

    def __init__(self):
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
        if isinstance(v, datetime):
            return timezone.localtime(v).strftime("%d-%m-%Y %I:%M %p")
        if f is None:
            return str(v)
        if f.type in ("single_choice", "multi_choice"):
            labels = {o.get("key"): o.get("label") for o in f.config.get("options") or []
                      if isinstance(o, dict)}
            return ", ".join(str(labels.get(x) or x) for x in (v if isinstance(v, list) else [v]))
        if f.type == "master_list":
            return self.lists.get((f.config.get("list"), v), str(v))
        if f.type == "user_picker":
            return self.people.get(str(v), str(v))
        if f.type == "form_choice":
            return self.types.get(v, str(v))
        if f.type == "gps" and isinstance(v, dict):
            return f"{v.get('lat')}, {v.get('lng')}"
        if f.type == "date" and isinstance(v, str):
            d = _date(v)
            return d.strftime("%d-%m-%Y") if d else v
        if isinstance(v, list):
            return ", ".join(str(x) for x in v)
        return f"{v:g}" if isinstance(v, float) else str(v)


def _date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return timezone.localtime(v).date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _when(v: Any) -> datetime | None:
    """A moment as India time without a zone (what Excel shows)."""
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v)
        except ValueError:
            return None
    if not isinstance(v, datetime):
        return None
    return timezone.localtime(v).replace(tzinfo=None) if timezone.is_aware(v) else v


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int | float):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None


def cell(kind: str, f: Field | None, v: Any, names: Names, links: dict[str, str]) -> Any:
    """One cell's value for Excel, by the column's type: a number, a date, a moment or text."""
    if kind in ("number", "money"):
        return _number(v)
    if kind == "date":
        return _date(v) if v not in (None, "") else None
    if kind == "datetime":
        return _when(v)
    if kind == "yes_no":
        if v in (None, "", []):
            return None
        return "Yes" if v is True or str(v).lower() in ("true", "yes", "1") else "No"
    if kind == "links":
        ids = [str(x) for x in (v if isinstance(v, list) else [v] if v else [])]
        return "\n".join(links[i] for i in ids if i in links) or None
    return names.text(f, v) or None


def file_links(raws: list[Any]) -> dict[str, str]:
    """media id -> a download link valid for 7 days, for the files in these cells."""
    ids = {str(x) for v in raws for x in (v if isinstance(v, list) else [v] if v else [])}
    if not ids:
        return {}
    ttl = settings.WEBHOOK_LINK_DAYS * 86400
    return {str(pk): media_storage.presign_get(key, None, ttl) for pk, key in
            MediaAsset.objects.filter(pk__in=_uuids(ids), status="verified")
            .values_list("id", "key")}


def _uuids(ids: set[str]) -> list[str]:
    import uuid

    out = []
    for i in ids:
        try:
            out.append(str(uuid.UUID(i)))
        except ValueError:
            continue
    return out
