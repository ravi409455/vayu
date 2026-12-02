"""Expert payouts (owner, 2026-12-02): what each expert is owed for a span of inspection dates,
read from the Review Ops fill. Nothing here knows the fee: Admin picks which Review question is
the pay and which yes/no question says a booking counts (normally "Approved?")."""
import csv
from typing import Any

from django.http import HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import perm
from apps.forms.access import levels_for
from apps.forms.fieldtypes import TYPES
from apps.forms.models import Field, FormType

from .dashboards import _bounds, csv_safe
from .models import Booking, BookingReview
from .submissions import system_version

PAY_TYPES = ("number", "currency", "calc")
EVERY = "all"                    # when=all: every reviewed booking counts


def _questions(user) -> list[Field]:
    """The live Review form's questions that hold an answer of their own (not Show answer) and
    that this person may see."""
    version = system_version(FormType.REVIEW)
    if version is None:
        return []
    levels = levels_for(version, user.role, "completed")
    return [f for f in Field.objects.filter(version=version).order_by(
        "section__page__order", "section__order", "order", "id")
        if TYPES[f.type].value and levels.get(f.key, "hidden") != "hidden"]


def _pick(asked: str | None, options: list[Field], fallback: Field | None) -> Field | None:
    """The question asked for when it is one of [options]; else the [fallback]."""
    return next((f for f in options if f.key == asked), fallback) if asked else fallback


def _shown(f: Field, v: Any) -> str:
    """An answer as a person reads it in the CSV."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    labels = {o.get("key"): o.get("label") for o in f.config.get("options") or []
              if isinstance(o, dict)}
    if isinstance(v, list):
        return ", ".join(str(labels.get(x) or x) for x in v)
    return str(labels.get(v) or v)


def _number(v: Any) -> float:
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else 0.0


def payouts(user, q) -> dict[str, Any]:
    """Every completed booking inspected between the dates, with its Review: per booking its pay
    and whether it counts; per expert the totals of those that count."""
    start, end = _bounds(q)
    questions = _questions(user)
    pay_options = [f for f in questions if f.type in PAY_TYPES]
    when_options = [f for f in questions if f.type == "yes_no"]
    # by default the Review's last money Calculation (else its last number) and its last
    # yes/no ("Approved?")
    pay = _pick(q.get("pay"), pay_options, next(
        (f for f in reversed(pay_options) if f.config.get("money")),
        pay_options[-1] if pay_options else None))
    when = None if q.get("when") == EVERY else _pick(
        q.get("when"), when_options, when_options[-1] if when_options else None)
    reviews = {r.booking_id: r.answers for r in BookingReview.objects.filter(
        booking__stage="completed", booking__inspection_date__range=(start, end))}
    rows: list[dict[str, Any]] = []
    experts: dict[int | None, dict[str, Any]] = {}
    for b in Booking.objects.filter(stage="completed", inspection_date__range=(start, end)) \
            .select_related("assigned_expert").order_by("inspection_date", "booking_id"):
        answers = reviews.get(b.id)
        counts = answers is not None and (when is None or answers.get(when.key) is True)
        amount = _number((answers or {}).get(pay.key)) if pay and counts else 0.0
        who = b.assigned_expert
        row = {"id": str(b.id), "booking_id": b.booking_id, "date": str(b.inspection_date),
               "expert": who.id if who else None, "reviewed": answers is not None,
               "counts": counts, "pay": amount, "answers": answers or {}}
        rows.append(row)
        e = experts.setdefault(who.id if who else None, {
            "expert": row["expert"], "name": (who.name or who.username) if who else "No expert",
            "approved": 0, "waiting": 0, "pay": 0.0})
        e["approved" if counts else "waiting"] += 1
        e["pay"] += amount
    return {"date_from": start.isoformat(), "date_to": end.isoformat(),
            "pay": pay.key if pay else None, "when": when.key if when else None,
            "options": {"pay": [{"key": f.key, "label": f.label} for f in pay_options],
                        "when": [{"key": f.key, "label": f.label} for f in when_options]},
            "questions": questions, "rows": rows,
            "experts": sorted(experts.values(), key=lambda e: (-e["pay"], e["name"]))}


def _csv(data: dict, start: str, end: str) -> HttpResponse:
    """One row per booking: who, when, whether it counts, the pay, then every Review answer."""
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="payouts_{start}_to_{end}.csv"'
    names = {e["expert"]: e["name"] for e in data["experts"]}
    questions: list[Field] = data["questions"]
    writer = csv.writer(response)
    writer.writerow(["Booking", "Inspection date", "Expert", "Counts", "Pay",
                     *(f.label for f in questions)])
    for r in data["rows"]:
        writer.writerow([csv_safe(r["booking_id"]), r["date"], csv_safe(names[r["expert"]]),
                         "Yes" if r["counts"] else "No", f"{r['pay']:g}",
                         *(csv_safe(_shown(f, r["answers"].get(f.key))) for f in questions)])
    return response


class Payouts(APIView):
    """GET payouts?date_from&date_to&pay=<question>&when=<question, or "all": every review>
    [&export=csv]."""
    permission_classes = [perm("payouts.view")]

    def get(self, request):
        data = payouts(request.user, request.query_params)
        if request.query_params.get("export") == "csv":
            return _csv(data, data["date_from"], data["date_to"])
        rows = [{k: v for k, v in r.items() if k != "answers"} for r in data["rows"]]
        return Response({**{k: v for k, v in data.items() if k != "questions"}, "rows": rows})
