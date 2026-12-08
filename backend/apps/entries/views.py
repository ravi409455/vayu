"""Entries API: the forms a person may use, each form's entries, one entry and its log.
Signed-in staff only (the default permission); every form and entry is checked by
services.may, so experts get nothing."""
from datetime import date
from typing import Any

from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.bookings.submissions import latest_published
from apps.core.errors import fail
from apps.core.pagination import Pages
from apps.forms.models import EntryAction, Form, FormType

from . import services
from .models import Entry, EntryStatus

ACTIONS = [a.value for a in EntryAction]
LIST_STATUSES = {"submitted": EntryStatus.SUBMITTED, "draft": EntryStatus.DRAFT,
                 "archived": EntryStatus.ARCHIVED}


def _form(pk: Any) -> Form:
    return get_object_or_404(Form, pk=pk, type=FormType.ENTRY)


def _entry(pk: Any) -> Entry:
    return get_object_or_404(Entry.objects.select_related("form", "version", "created_by"), pk=pk)


def _can(user: Any, form: Form, entry: Entry | None = None) -> dict[str, bool]:
    return {a: services.may(user, form, a, entry) for a in ACTIONS}


def _form_body(user: Any, form: Form, counts: dict) -> dict[str, Any]:
    c = counts.get(form.pk, {})
    return {"id": form.pk, "key": form.key, "name": form.name, "is_active": form.is_active,
            "entry_prefix": form.entry_prefix, "entry_columns": form.entry_columns,
            "can": _can(user, form), "entries": c.get("n", 0), "my_drafts": c.get("mine", 0),
            "last_at": c.get("last"), "version": c.get("live")}


def _entry_body(user: Any, e: Entry) -> dict[str, Any]:
    return {"id": str(e.id), "form": e.form_id, "version": e.version_id,
            "version_number": e.version.number, "entry_id": e.entry_id, "status": e.status,
            "answers": e.answers, "row_version": e.row_version,
            "created_by": {"id": e.created_by_id, "name": e.created_by.shown_name},
            "created_at": e.created_at, "submitted_at": e.submitted_at,
            "last_change": e.last_change, "can": _can(user, e.form, e)}


class EntryForms(APIView):
    """The entry forms this person may fill or see, with their counts."""

    def get(self, request: Any) -> Response:
        forms = list(services.usable_forms(request.user))
        counts = {}
        for f in forms:
            mine = Q(status=EntryStatus.DRAFT, created_by=request.user)
            counts[f.pk] = services.visible(request.user, f).aggregate(
                n=Count("pk", filter=Q(status=EntryStatus.SUBMITTED)),
                mine=Count("pk", filter=mine), last=Max("submitted_at"))
            live = latest_published(f)          # what a new entry is filled on
            counts[f.pk]["live"] = live.pk if live else None
        return Response([_form_body(request.user, f, counts) for f in forms])


class FormEntries(APIView):
    """GET: one form's entries (?status=submitted|draft|archived, ?q=, ?from=, ?to=, ?by=).
    POST {answers, submit}: a new entry (a draft unless submit)."""

    def get(self, request: Any, pk: Any) -> Response:
        form = _form(pk)
        p = request.query_params
        want = LIST_STATUSES.get(p.get("status", "submitted"))
        if want is None:
            raise fail("BAD_FILTER", "status is one of submitted, draft, archived.")
        qs = services.visible(request.user, form).filter(status=want) \
            .select_related("version", "created_by", "form")
        if want == EntryStatus.DRAFT:
            qs = qs.filter(created_by=request.user)
        if q := p.get("q", "").strip().lower():
            qs = qs.filter(search_text__contains=q)
        for key, op in (("from", "gte"), ("to", "lte")):
            if p.get(key):
                try:
                    day = date.fromisoformat(p[key])
                except ValueError:
                    raise fail("BAD_FILTER", f"{key} must be a date (YYYY-MM-DD).") from None
                qs = qs.filter(**{f"created_at__date__{op}": day})
        if p.get("by", "").isdigit():
            qs = qs.filter(created_by_id=int(p["by"]))
        pages = Pages()
        page = pages.paginate_queryset(qs, request, view=self)
        return pages.get_paginated_response([_entry_body(request.user, e) for e in page or []])

    def post(self, request: Any, pk: Any) -> Response:
        d = request.data if isinstance(request.data, dict) else {}
        e = services.save(request.user, _form(pk), None, d.get("answers", {}),
                          submit=d.get("submit") is True)
        return Response(_entry_body(request.user, _entry(e.pk)), status=status.HTTP_201_CREATED)


class EntryDetail(APIView):
    def get(self, request: Any, pk: Any) -> Response:
        e = _entry(pk)
        if not services.may(request.user, e.form, EntryAction.SEE, e):
            raise fail("ENTRY_NOT_ALLOWED", "You can't see this entry.", 403)
        return Response(_entry_body(request.user, e))

    def patch(self, request: Any, pk: Any) -> Response:
        e = _entry(pk)
        d = request.data if isinstance(request.data, dict) else {}
        e = services.save(request.user, e.form, e, d.get("answers", {}), d.get("row_version"),
                          submit=d.get("submit") is True)
        return Response(_entry_body(request.user, _entry(e.pk)))

    def delete(self, request: Any, pk: Any) -> Response:
        services.delete(request.user, _entry(pk))
        return Response(status=status.HTTP_204_NO_CONTENT)


class EntryArchive(APIView):
    """POST {row_version}: archive (or, on .../restore, bring back)."""
    archived = True

    def post(self, request: Any, pk: Any) -> Response:
        d = request.data if isinstance(request.data, dict) else {}
        e = services.set_archived(request.user, _entry(pk), self.archived, d.get("row_version"))
        return Response(_entry_body(request.user, _entry(e.pk)))


class EntryRestore(EntryArchive):
    archived = False


class EntryLog(APIView):
    def get(self, request: Any, pk: Any) -> Response:
        e = _entry(pk)
        if not services.may(request.user, e.form, EntryAction.SEE, e):
            raise fail("ENTRY_NOT_ALLOWED", "You can't see this entry.", 403)
        return Response(services.activity(request.user, e))
