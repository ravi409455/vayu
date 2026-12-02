"""Reports API: templates (Admin by default), the columns one may hold, and the Excel download."""
from datetime import date
from typing import Any

from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.http import content_disposition_header
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import audit
from apps.accounts.permissions import perm, scope_for
from apps.bookings.filters import filtered
from apps.bookings.models import Booking
from apps.core import log
from apps.core.concurrency import check_row_version
from apps.core.errors import fail

from . import build
from .columns import TYPES, catalog
from .models import ReportTemplate

MANAGE, DOWNLOAD = "exports.manage", "exports.download"
MAX_COLUMNS = 100
# the bookings list's filters a template may save (never dates: those are chosen per download)
FILTERS = ("stage", "type", "city", "expert", "problem", "upcoming", "timing", "reviewed",
           "answers", "match", "search")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _row(t: ReportTemplate) -> dict[str, Any]:
    def who(u):
        return u.name or u.username if u else None

    return {"id": t.id, "name": t.name, "columns": t.columns, "filters": t.filters,
            "sort": t.sort, "created_by": who(t.created_by), "created_at": t.created_at,
            "last_download_at": t.last_download_at, "last_download_by": who(t.last_download_by),
            "row_version": t.row_version}


def _clean(user, body: Any, own: ReportTemplate | None = None) -> dict[str, Any]:
    """A template as sent, checked: a unique name, known columns this person may use with a type
    that fits, saved filters the bookings list accepts, a sort on its own columns."""
    if not isinstance(body, dict):
        raise fail("INVALID_TEMPLATE", "Send the template as an object.")
    name = body.get("name")
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 120:
        raise fail("INVALID_TEMPLATE", "Give the report a name of up to 120 characters.")
    same = ReportTemplate.objects.filter(name__iexact=name.strip())
    if (same.exclude(pk=own.pk) if own else same).exists():
        raise fail("NAME_TAKEN", "Another report has this name.", 409)
    choices = catalog(user)
    columns = body.get("columns")
    if not isinstance(columns, list) or not 0 < len(columns) <= MAX_COLUMNS:
        raise fail("INVALID_TEMPLATE", f"Pick 1 to {MAX_COLUMNS} columns.")
    out_cols, seen = [], set()
    for c in columns:
        ref = c.get("ref") if isinstance(c, dict) else None
        if ref not in choices or ref in seen:
            raise fail("INVALID_COLUMN", f"'{ref}' is not a column you can add, or is twice.")
        seen.add(ref)
        kind = c.get("type") or choices[ref].type
        files = choices[ref].type == "links"
        if kind not in TYPES or (kind == "links") != files:
            raise fail("INVALID_COLUMN", f"'{ref}' cannot be of type '{kind}'.")
        header = c.get("header") or choices[ref].label
        if not isinstance(header, str) or len(header) > 100:
            raise fail("INVALID_COLUMN", "A header is up to 100 characters.")
        out_cols.append({"ref": ref, "header": header.strip() or choices[ref].label,
                         "type": kind})
    filters = body.get("filters", {})
    if not isinstance(filters, dict) or set(filters) - set(FILTERS) or not all(
            isinstance(v, str) for v in filters.values()):
        raise fail("INVALID_FILTERS", f"Filters are text values of: {', '.join(FILTERS)}.")
    try:
        filtered(Booking.objects.none(), user, filters)       # refused just as the list does
    except ValidationError as e:
        raise fail("INVALID_FILTERS", "These filters are not valid.", errors=e.detail) from e
    sort = body.get("sort", [])
    if not isinstance(sort, list) or len(sort) > 2 or set(sort) - seen:
        raise fail("INVALID_SORT", "Sort by up to two of the report's columns.")
    return {"name": name.strip(), "columns": out_cols, "filters": filters, "sort": sort}


class Either(BasePermission):
    """Read the reports with either permission: who builds them and who downloads them."""

    perm_keys = (MANAGE, DOWNLOAD)

    def has_permission(self, request, view):
        return request.user.is_authenticated and any(
            scope_for(request.user, k, request) for k in self.perm_keys)


class TemplateList(APIView):
    """GET: every report (to download or edit). POST: a new one."""

    declared_permissions = (MANAGE, DOWNLOAD)

    def get_permissions(self):
        return [perm(MANAGE)()] if self.request.method == "POST" else [Either()]

    @extend_schema(operation_id="report_templates_list")
    def get(self, request):
        rows = ReportTemplate.objects.select_related("created_by", "last_download_by")
        return Response([_row(t) for t in rows])

    def post(self, request):
        body = _clean(request.user, request.data)
        try:
            with transaction.atomic():
                t = ReportTemplate.objects.create(created_by=request.user, **body)
        except IntegrityError as e:              # another save took the name meanwhile
            raise fail("NAME_TAKEN", "Another report has this name.", 409) from e
        audit.record(request.user, "report_template.created", "report_template", t.id, t.name)
        return Response(_row(t), status=201)


class TemplateDetail(APIView):
    declared_permissions = (MANAGE, DOWNLOAD)

    def get_permissions(self):
        return [Either()] if self.request.method == "GET" else [perm(MANAGE)()]

    def get(self, request, pk):
        return Response(_row(get_object_or_404(ReportTemplate, pk=pk)))

    @transaction.atomic
    def patch(self, request, pk):
        t = get_object_or_404(ReportTemplate.objects.select_for_update(), pk=pk)
        check_row_version(t, request.data.get("row_version"), "STALE_TEMPLATE",
                          "Someone changed this report since you opened it.")
        for k, v in _clean(request.user, request.data, t).items():
            setattr(t, k, v)
        t.row_version += 1
        try:
            with transaction.atomic():
                t.save()
        except IntegrityError as e:
            raise fail("NAME_TAKEN", "Another report has this name.", 409) from e
        audit.record(request.user, "report_template.changed", "report_template", t.id, t.name)
        return Response(_row(t))

    def delete(self, request, pk):
        t = get_object_or_404(ReportTemplate, pk=pk)
        audit.record(request.user, "report_template.deleted", "report_template", t.id, t.name)
        t.delete()
        return Response(status=204)


class Columns(APIView):
    """The columns this person may put in a report, grouped by form, in form order."""

    permission_classes = [perm(MANAGE)]

    def get(self, request):
        return Response([{"ref": c.ref, "label": c.label, "form": c.form, "type": c.type,
                          "question_type": c.field.type if c.field else None}
                         for c in catalog(request.user).values()])


def _span(q) -> tuple[date, date]:
    try:
        start, end = date.fromisoformat(q["date_from"]), date.fromisoformat(q["date_to"])
    except (KeyError, ValueError) as e:
        raise fail("INVALID_RANGE", "Give date_from and date_to as YYYY-MM-DD.") from e
    if end < start or (end - start).days >= build.MAX_DAYS:
        raise fail("INVALID_RANGE", "Choose up to one year, ending on or after it starts.")
    return start, end


class Download(APIView):
    """GET ?date_from&date_to: the Excel file of the template's bookings inspected on those
    days; &count=1: only how many bookings it would hold."""

    permission_classes = [perm("bookings.view"), perm(DOWNLOAD)]

    def get(self, request, pk):
        t = get_object_or_404(ReportTemplate, pk=pk)
        start, end = _span(request.query_params)
        try:
            found = build.bookings(request.user, t, start, end)
        except ValidationError as e:              # a saved filter this person may not use
            raise fail("INVALID_FILTERS", "This report filters on something you may not see; "
                       "ask whoever manages reports.", errors=e.detail) from e
        if request.query_params.get("count") == "1":
            return Response({"bookings": len(found)})
        cols, out = build.rows(request.user, t, found)
        data = build.workbook(t.name, cols, out)
        ReportTemplate.objects.filter(pk=t.pk).update(last_download_at=timezone.now(),
                                                      last_download_by=request.user)
        # customer data leaves Vayu in this file: who took which report, for which days
        audit.record(request.user, "report.downloaded", "report_template", t.id,
                     f"{t.name}: {start} to {end}, {len(out)} bookings")
        log.event("report.downloaded", user=request.user, template=t.id, rows=len(out))
        response = HttpResponse(data, content_type=XLSX)
        response["Content-Disposition"] = content_disposition_header(
            True, f"{t.name}_{start:%d-%m-%Y}_to_{end:%d-%m-%Y}.xlsx") or "attachment"
        return response
