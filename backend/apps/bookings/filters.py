"""The bookings list's filters as one function: the list itself (views.BookingViewSet) and a
Reports template's saved filters (apps.exports) apply exactly the same rules."""
import re
from datetime import date

from django.db.models import Q
from django.db.models.fields.json import KT
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.permissions import scope_for

from . import submissions, timing
from .stages import Stage


def filtered(qs, user, p, request=None):
    """The bookings list's filters (stage, type, city, expert, mine, problem, upcoming, timing,
    answers, dates, search, order) on [qs] for [user]; [p]: the query parameters. Also the saved
    filters of a Reports template (apps.exports)."""
    qs = _columns(qs, p)
    if p.get("mine") == "1":             # Lead owner is me: a dashboard's Mine (beta #9)
        qs = qs.filter(answers__lead_owner=user.pk)
    qs = _problem(qs, p.get("problem"))
    if p.get("upcoming"):
        qs = _upcoming(qs, p["upcoming"])
    if p.get("timing") or p.get("reviewed"):
        qs = _timing(qs, user, p, request)
    if p.get("answer") or p.get("answers"):
        qs = _answers(qs, user, p, request)
    qs = _dates(qs, p)
    term = (p.get("search") or "").strip()
    if term:
        qs = _search(qs, user, term)
    if p.get("order") == "schedule":                 # Today / Upcoming: soonest first
        qs = qs.order_by("inspection_date", "answers__inspection_time", "booking_id")
    elif p.get("order"):
        raise ValidationError({"order": "Use schedule."})
    return qs


def _columns(qs, p):
    """stage, type, city, expert: one value or several, comma-joined (city=a,b)."""
    if p.get("expert"):
        ids = p["expert"].split(",")
        if not all(i.isdigit() for i in ids):
            raise ValidationError({"expert": "Use user ids, separated by commas."})
        qs = qs.filter(assigned_expert_id__in=ids)
    if p.get("stage"):
        wanted = set(p["stage"].split(","))
        if not wanted <= {*Stage.values, "checked_in"}:
            raise ValidationError({"stage": "Use stage words, separated by commas."})
        # checked_in: "Start inspection" not tapped yet; in_progress: tapped
        rule = Q(stage__in=wanted - {"in_progress", "checked_in"})
        if "in_progress" in wanted:
            rule |= Q(stage="in_progress", began_at__isnull=False)
        if "checked_in" in wanted:
            rule |= Q(stage="in_progress", began_at__isnull=True)
        qs = qs.filter(rule)
    for param, column in (("type", "inspection_type"), ("city", "city")):
        if p.get(param):
            qs = qs.filter(**{f"{column}__in": p[param].split(",")})
    return qs


def _problem(qs, problem):
    """The Ops problem queue."""
    if problem == "conflict":
        return qs.exclude(conflict="")
    if problem == "type_change":
        return qs.filter(alerts__contains=[{"code": "TYPE_CHANGE_REJECTED"}])
    if problem == "unverified_time":            # stamped on an unchecked phone clock
        return qs.filter(unverified_time=True)
    if problem:
        raise ValidationError({"problem": "Use conflict, type_change or unverified_time."})
    return qs


def _upcoming(qs, value):
    """Not started yet and booked for later than now."""
    if value != "1":
        raise ValidationError({"upcoming": "Use 1."})
    now = timezone.localtime()
    slot = KT("answers__inspection_time")       # "HH:MM"; none yet counts as later today
    later_today = Q(inspection_date=now.date()) & (
        Q(slot__isnull=True) | Q(slot="") | Q(slot__gt=now.strftime("%H:%M")))
    return qs.annotate(slot=slot).filter(
        Q(stage__in=[Stage.DRAFT, Stage.ASSIGNED])
        & (Q(inspection_date__gt=now.date()) | later_today))


def _timing(qs, user, p, request):
    """Started late / finished too quickly, and whether Ops marked it reviewed."""
    if scope_for(user, "bookings.review_timing", request) is None:
        raise PermissionDenied("You may not see timing flags.")
    cfg = timing.config()
    flag = p.get("timing")
    if flag not in ("late", "quick"):
        raise ValidationError({"timing": "Use late or quick."})
    qs = qs.filter(timing.late_q(cfg) if flag == "late" else timing.quick_q(cfg))
    if p.get("reviewed") in ("0", "1"):
        return qs.filter(**{f"{flag}_reviewed_at__isnull": p["reviewed"] == "0"})
    if p.get("reviewed"):
        raise ValidationError({"reviewed": "Use 0 or 1."})
    return qs


def _answers(qs, user, p, request):
    """Choice and yes/no answers (answers_filter)."""
    from . import answers_filter

    scope = scope_for(user, "submissions.view", request)
    if scope is None:
        raise PermissionDenied("You may not see inspection answers.")
    if p.get("answer"):                       # one question (older links)
        qs = answers_filter.apply(qs, user, p["answer"], p.get("value", ""), own=scope == "own")
    if p.get("answers"):                      # several, all or any of them
        qs = answers_filter.apply_many(qs, user, p["answers"], p.get("match", "all"),
                                       own=scope == "own")
    return qs


def _dates(qs, p):
    for param, lookup in (("date_from", "inspection_date__gte"),
                          ("date_to", "inspection_date__lte")):
        if p.get(param):
            try:
                qs = qs.filter(**{lookup: date.fromisoformat(p[param])})
            except ValueError as e:
                raise ValidationError({param: "Use YYYY-MM-DD."}) from e
    return qs


def _search(qs, user, term: str):
    """A booking ID, customer, car or chassis; a phone by 4+ digits. Only in the columns this
    role may see at each stage."""
    stages = submissions.searchable_stages(getattr(user, "role", ""))
    q = Q(pk__in=[])
    for column in ("booking_id", "customer_name", "car_make_model", "chassis_no"):
        q |= Q(**{f"{column}__icontains": term}, stage__in=stages.get(column, []))
    digits = re.sub(r"\D", "", term)
    if len(digits) >= 4:
        q |= Q(customer_phone__contains=digits, stage__in=stages.get("customer_phone", []))
    return qs.filter(q)
