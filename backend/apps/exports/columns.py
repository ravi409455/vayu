"""The columns a report can hold and each booking's value in them.

A column is a question of a form ("booking.city", "start.selfie", "inspection.odometer",
"end.payment_amount", "review.total_fee") or a fact about the booking ("sys.stage"). Every cell
is text, as the app shows the answer (owner, 2026-12-02: converting is done in the sheet);
photos, videos and files are download links.
A person only ever gets what they may see: a question hidden from them, a form whose answers
they may not see, or the Review without "Fill review" is never offered and comes out blank."""
from dataclasses import dataclass
from datetime import datetime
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

PARTS: dict[str, str] = {FormType.BOOKING: "booking", FormType.START: "start",
                         FormType.CUSTOM: "inspection", FormType.END: "end",
                         FormType.REVIEW: "review"}
FORM_WORDS = {"booking": "Booking", "start": "Check-in", "inspection": "Inspection",
              "end": "Wrap-up", "review": "Review", "sys": "Booking facts"}
# facts about a booking: ref -> name; timing ones need permission to see timing
FACTS: dict[str, str] = {
    "sys.stage": "Stage",
    "sys.created_at": "Created at",
    "sys.expert_username": "Expert username",
    "sys.arrived_at": "Checked in at",
    "sys.finished_at": "Submitted at",
    "sys.late_minutes": "Minutes late",
    "sys.duration_minutes": "Inspection minutes",
}
TIMING = {"sys.late_minutes", "sys.duration_minutes"}


@dataclass
class Choice:
    """A column one may add, where it sits in its form (page, section) for the picker."""
    ref: str
    label: str
    form: str
    page: str = ""
    section: str = ""
    field: Field | None = None

    @property
    def files(self) -> bool:
        return self.field is not None and self.field.type in KINDS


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
        for f in Field.objects.filter(version=version).select_related("section__page").order_by(
                "section__page__order", "section__order", "order", "id"):
            ref = f"{part}.{f.key}"
            wanted = FIELD_TYPES[f.type].value or f.type in KINDS
            if ref in out or not wanted or (
                    user.role != "admin" and levels.get(f.key, "hidden") == "hidden"):
                continue
            out[ref] = Choice(ref, f.label or f.key, FORM_WORDS[part], f.section.page.title,
                              f.section.title, f)
    timing = _may(user, "bookings.review_timing")
    for ref, label in FACTS.items():
        if ref not in TIMING or timing:
            out[ref] = Choice(ref, label, FORM_WORDS["sys"])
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
        if isinstance(v, datetime):           # India time; one saved without a zone as it is
            return (timezone.localtime(v) if timezone.is_aware(v) else v).strftime(
                "%d-%m-%Y %I:%M %p")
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


def cell(files: bool, f: Field | None, v: Any, names: Names, links: dict[str, str]) -> str | None:
    """One cell: the answer as text, or for a photo, video or file question its download links."""
    if files:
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
