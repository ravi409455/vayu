"""The outside API's read-only part (docs/plan-expert-day-api.md): the forms a key may read, a
form's submissions by date, and the user list with experts' home and travel rate. The key's scope
decides the forms and fields, as everywhere in ext/."""
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Max, QuerySet
from django.db.models.functions import TruncDate
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response

from apps.accounts.models import Role, User
from apps.bookings.models import Booking, BookingReview, Inspection
from apps.core import links
from apps.core.errors import CodedError, fail
from apps.core.pagination import Pages
from apps.forms.models import Field, Form, FormType
from apps.media.models import KINDS, MediaAsset

from .apikeys import SERVICE_USERNAME
from .ext_views import ExtView, need_form, only, permitted

MAX_DAYS = 31
LAST_HOUR = 21        # after 9 PM an expert's latest check-in that day is their last (owner)
DONE = ("submitted", "superseded")
IST = ZoneInfo(settings.TIME_ZONE)


def _range(params: Any) -> tuple[datetime, datetime]:
    """[from, to] as IST dates → the moments [start of from, start of the day after to)."""
    try:
        first, last = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
    except (KeyError, ValueError, TypeError):
        raise fail("INVALID_RANGE", "Give from and to as YYYY-MM-DD.") from None
    if last < first or (last - first).days >= MAX_DAYS:
        raise fail("INVALID_RANGE", f"to must be on or after from, at most {MAX_DAYS} days.")
    return (datetime.combine(first, time(), IST),
            datetime.combine(last + timedelta(days=1), time(), IST))


def _expert(params: Any) -> int | None:
    raw = params.get("expert")
    if raw in (None, ""):
        return None
    if not str(raw).isdigit():
        raise fail("INVALID_EXPERT", "expert is a user id.")
    return int(raw)


def _rows(form: Form, start: datetime, end: datetime, expert: int | None) -> QuerySet[Any]:
    if form.type == FormType.BOOKING:
        qs: QuerySet[Any] = Booking.objects.filter(created_at__gte=start, created_at__lt=end) \
            .select_related("assigned_expert").order_by("created_at", "id")
        return qs.filter(assigned_expert_id=expert) if expert else qs
    if form.type == FormType.ENTRY:     # filled on its own: by when it was submitted
        from apps.entries.models import Entry, EntryStatus

        qs = Entry.objects.filter(form=form, submitted_at__gte=start, submitted_at__lt=end,
                                  status__in=(EntryStatus.SUBMITTED, EntryStatus.ARCHIVED)) \
            .select_related("created_by", "version").order_by("submitted_at", "id")
        return qs.filter(created_by_id=expert) if expert else qs
    if form.type == FormType.REVIEW:    # Ops' Review: by its booking's inspection date
        qs = BookingReview.objects.filter(
            version__form=form, booking__inspection_date__gte=start.date(),
            booking__inspection_date__lt=end.date()) \
            .select_related("booking__assigned_expert", "version") \
            .order_by("booking__inspection_date", "booking__booking_id")
        return qs.filter(booking__assigned_expert_id=expert) if expert else qs
    insp = Inspection.objects.select_related("booking", "expert", "form_version",
                                             "start_version", "end_version")
    if form.type == FormType.START:     # every check-in, whatever happened to it afterwards
        qs = insp.filter(start_version__form=form, checked_in_at__gte=start,
                         checked_in_at__lt=end).order_by("checked_in_at", "id")
    else:
        link = "form_version__form" if form.type == FormType.CUSTOM else "end_version__form"
        qs = insp.filter(**{link: form}, status__in=DONE, submitted_at__gte=start,
                         submitted_at__lt=end).order_by("submitted_at", "id")
    return qs.filter(expert_id=expert) if expert else qs


# each inspection form type: the part its answers are stored under, and its version field
PART: dict[str, tuple[str, str]] = {FormType.START: ("start", "start_version"),
                                    FormType.CUSTOM: ("inspection", "form_version"),
                                    FormType.END: ("end", "end_version")}


def _answers(form: Form, row: Any) -> tuple[dict[str, Any], Any]:
    if form.type == FormType.BOOKING:
        return row.answers, None
    if form.type in (FormType.REVIEW, FormType.ENTRY):
        return row.answers, row.version
    part, version = PART[form.type]
    return row.answers.get(part) or {}, getattr(row, version)


def _links(form: Form, rows: list[Any], allowed: list[str]) -> dict[int, dict[str, list[str]]]:
    """{row index: {field: [7-day links]}} for the file answers the key may read. Two queries for
    the page: the file fields of the versions involved, then the files."""
    pairs = [_answers(form, r) for r in rows]
    if form.type == FormType.BOOKING:           # booking answers carry no version: any of them
        fields = Field.objects.filter(version__form=form, type__in=KINDS)
    else:
        fields = Field.objects.filter(version_id__in={v.id for _, v in pairs if v is not None},
                                      type__in=KINDS)
    kinds = {(None if form.type == FormType.BOOKING else f.version_id, f.key) for f in fields}
    wanted: dict[int, dict[str, list[str]]] = {}
    for i, (answers, v) in enumerate(pairs):
        vid = None if form.type == FormType.BOOKING or v is None else v.id
        for key, value in answers.items():
            if (vid, key) in kinds and permitted(allowed, key):
                wanted.setdefault(i, {})[key] = [str(x) for x in (
                    [value] if isinstance(value, str) else value or [])]
    ids = {x for f in wanted.values() for xs in f.values() for x in xs}
    ready = {str(pk) for pk in MediaAsset.objects.filter(
        pk__in=ids, status="verified").values_list("id", flat=True)} if ids else set()
    return {i: {k: [links.url("file", x) for x in xs if x in ready]
                for k, xs in f.items()} for i, f in wanted.items()}


def _last_of_day(rows: list[Inspection]) -> dict[Any, bool | None]:
    """{inspection id: last of its expert's day?}: None until 9 PM of that day. One query: the
    latest check-in of each expert and IST day the page touches."""
    if not rows:
        return {}
    days = {(r.expert_id, timezone.localtime(r.checked_in_at, IST).date()) for r in rows}
    lo = datetime.combine(min(d for _, d in days), time(), IST)
    hi = datetime.combine(max(d for _, d in days) + timedelta(days=1), time(), IST)
    latest = {(x["expert_id"], x["day"]): x["last"] for x in Inspection.objects.filter(
        start_version__isnull=False, expert_id__in={e for e, _ in days},
        checked_in_at__gte=lo, checked_in_at__lt=hi)
        .annotate(day=TruncDate("checked_in_at", tzinfo=IST))
        .values("expert_id", "day").annotate(last=Max("checked_in_at"))}
    now = timezone.now()
    out: dict[Any, bool | None] = {}
    for r in rows:
        day = timezone.localtime(r.checked_in_at, IST).date()
        closed = now >= datetime.combine(day, time(LAST_HOUR), IST)
        out[r.id] = (r.checked_in_at == latest.get((r.expert_id, day))) if closed else None
    return out


def _person(u: Any) -> dict[str, Any] | None:
    return {"id": u.id, "name": u.shown_name} if u is not None else None


def _body(form: Form, row: Any, allowed: list[str], files: dict[str, list[str]],
          last: dict[Any, bool | None]) -> dict[str, Any]:
    answers, version = _answers(form, row)
    if form.type == FormType.BOOKING:
        return {"booking": {"id": str(row.id), "booking_id": row.booking_id, "stage": row.stage,
                            "inspection_type": row.inspection_type},
                "expert": _person(row.assigned_expert), "created_at": row.created_at,
                "data": only(answers, allowed), "files": files}
    if form.type == FormType.ENTRY:
        return {"entry": {"id": str(row.id), "entry_id": row.entry_id, "status": row.status},
                "filled_by": _person(row.created_by), "submitted_at": row.submitted_at,
                "form_version": version.number, "data": only(answers, allowed), "files": files}
    b = row.booking
    if form.type == FormType.REVIEW:
        return {"booking": {"id": str(b.id), "booking_id": b.booking_id, "stage": b.stage,
                            "inspection_type": b.inspection_type},
                "expert": _person(b.assigned_expert), "inspection_date": b.inspection_date,
                "last_edited_at": row.last_edited_at, "form_version": version.number,
                "data": only(answers, allowed), "files": files}
    out = {"booking": {"id": str(b.id), "booking_id": b.booking_id, "stage": b.stage,
                       "inspection_type": b.inspection_type},
           "expert": _person(row.expert),
           "inspection": {"id": str(row.id), "status": row.status},
           "submitted_at": row.submitted_at, "unverified_time": row.unverified_time,
           "form_version": version.number if version is not None else None,
           "data": only(answers, allowed), "files": files}
    if form.type == FormType.START:
        out["client_time"], out["server_time"] = row.client_started_at, row.created_at
        out["checked_in_at"] = row.checked_in_at
        out["day"] = timezone.localtime(row.checked_in_at, IST).date().isoformat()
        out["last_of_day"] = last.get(row.id)
    return out


class Forms(ExtView):
    """The forms this key may read (to find, say, the Check-in form's id)."""

    def get(self, request: Any) -> Response:
        rows = Form.objects.filter(key__in=list(request.auth.scope.get("forms", {}))) \
            .order_by("id")
        return Response([{"id": f.id, "key": f.key, "name": f.name, "type": f.type,
                          "inspection_type": f.inspection_type, "is_active": f.is_active}
                         for f in rows])


class FormDetail(ExtView):
    """One form's questions in the key's scope, as its latest published version has them, so
    another system knows each question's key and type and, for a choice, the options' keys
    (writes take the key or the option's word, in any case)."""

    # its own name: the list above keeps "ext_forms_retrieve" (no change for its callers)
    @extend_schema(operation_id="ext_forms_detail")
    def get(self, request: Any, pk: int) -> Response:
        from apps.bookings.submissions import latest_published
        from apps.forms.fieldtypes import TYPES
        from apps.forms.models import MasterListItem, VersionStatus

        form = Form.objects.filter(pk=pk).first()
        allowed = need_form(request, form)
        assert form is not None  # noqa: S101 - need_form refused a missing form
        version = latest_published(form)
        fields = [f for f in Field.objects.filter(version=version).select_related("section")
                  .order_by("section__page__order", "section__order", "order", "id")
                  if permitted(allowed, f.key)] if version else []
        lists = {f.config.get("list") for f in fields if f.type == "master_list"}
        items: dict[str, list[dict[str, str]]] = {}
        for i in MasterListItem.objects.filter(list__key__in=lists, archived=False) \
                .select_related("list").order_by("order", "id"):
            items.setdefault(i.list.key, []).append({"key": i.key, "label": i.label})
        types = [{"key": t, "label": n} for t, n in Form.objects.filter(
            type=FormType.CUSTOM, is_active=True, versions__status=VersionStatus.PUBLISHED)
            .distinct().order_by("id").values_list("inspection_type", "name")] \
            if any(f.type == "form_choice" for f in fields) else []

        def options(f: Field) -> list[dict[str, str]] | None:
            if f.type in ("single_choice", "multi_choice"):
                return [{"key": o["key"], "label": o.get("label", "")}
                        for o in f.config.get("options") or []]
            if f.type == "master_list":
                return items.get(f.config.get("list"), [])
            return types if f.type == "form_choice" else None

        return Response({
            "id": form.id, "key": form.key, "name": form.name, "type": form.type,
            "version": version.number if version else None,
            "questions": [{"key": f.key, "label": f.label, "type": f.type,
                           "section": f.section.title, "required": f.required,
                           "writable": TYPES[f.type].writable,
                           **({"options": o} if (o := options(f)) is not None else {})}
                          for f in fields]})


class Submissions(ExtView):
    def get(self, request: Any, pk: int) -> Response:
        form = Form.objects.filter(pk=pk).first()
        allowed = need_form(request, form)
        assert form is not None  # noqa: S101 - need_form refused a missing form
        start, end = _range(request.query_params)
        qs = _rows(form, start, end, _expert(request.query_params))
        paginator = Pages()
        page = list(paginator.paginate_queryset(qs, request, view=self) or [])
        files = _links(form, page, allowed)
        last = _last_of_day(page) if form.type == FormType.START else {}
        return paginator.get_paginated_response(
            [_body(form, r, allowed, files.get(i, {}), last) for i, r in enumerate(page)])


class Users(ExtView):
    """Every person, deactivated ones too (last month's check-ins still name them); experts with
    their home and travel rate."""

    def get(self, request: Any) -> Response:
        if request.auth.scope.get("users") is not True:
            raise CodedError("OUT_OF_SCOPE", "This key may not read the user list.", 403)
        qs = User.objects.exclude(username=SERVICE_USERNAME).order_by("id")
        role = request.query_params.get("role")
        if role:
            qs = qs.filter(role=role)
        paginator = Pages()
        page = paginator.paginate_queryset(qs, request, view=self) or []
        return paginator.get_paginated_response([_user(u) for u in page])


def _user(u: User) -> dict[str, Any]:
    out: dict[str, Any] = {"id": u.id, "name": u.shown_name, "role": u.role,
                           "phone": u.phone or None, "is_active": u.is_active}
    if u.role == Role.EXPERT:
        out["home"] = ({"lat": float(u.home_lat), "lng": float(u.home_lng)}
                       if u.home_lat is not None and u.home_lng is not None else None)
        out["travel_rate"] = float(u.travel_rate) if u.travel_rate is not None else None
    return out
