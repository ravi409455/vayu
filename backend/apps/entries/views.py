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

from . import filters, services
from .models import Entry, EntryStatus

ACTIONS = [a.value for a in EntryAction]
MAX_PEOPLE = 50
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
        # ponytail: two queries per form; there are a handful of these forms, not hundreds
        for f in forms:
            mine = Q(status=EntryStatus.DRAFT, created_by=request.user)
            counts[f.pk] = services.visible(request.user, f).aggregate(
                n=Count("pk", filter=Q(status=EntryStatus.SUBMITTED)),
                mine=Count("pk", filter=mine), last=Max("submitted_at"))
            live = latest_published(f)          # what a new entry is filled on
            counts[f.pk]["live"] = live.pk if live else None
        return Response([_form_body(request.user, f, counts) for f in forms])


class FormEntries(APIView):
    """GET: one form's entries (?status=submitted|draft|archived, ?q=, ?from=, ?to=, ?by=1,2,
    ?answers=[[question, "answer,answer"]]&match=all|any, as on the bookings list).
    POST {answers, submit}: a new entry (a draft unless submit)."""

    def get(self, request: Any, pk: Any) -> Response:
        form = _form(pk)
        p = request.query_params
        want = LIST_STATUSES.get(p.get("status", "submitted"))
        if want is None:
            raise fail("BAD_FILTER", "status is one of submitted, draft, archived.")
        qs = services.visible(request.user, form).filter(status=want) \
            .select_related("version", "created_by", "form")
        if q := p.get("q", "").strip().lower():
            # ponytail: a scan of one form's entries; a trigram index if lists get slow
            qs = qs.filter(search_text__contains=q)
        when = "created_at" if want == EntryStatus.DRAFT else "submitted_at"   # as the list shows
        for key, op in (("from", "gte"), ("to", "lte")):
            if p.get(key):
                try:
                    day = date.fromisoformat(p[key])
                except ValueError:
                    raise fail("BAD_FILTER", f"{key} must be a date (YYYY-MM-DD).") from None
                qs = qs.filter(**{f"{when}__date__{op}": day})
        if by := [x for x in p.get("by", "").split(",") if x]:
            if len(by) > MAX_PEOPLE or not all(x.isascii() and x.isdigit() for x in by):
                raise fail("BAD_FILTER", f"by is up to {MAX_PEOPLE} people's ids.")
            qs = qs.filter(created_by_id__in=[int(x) for x in by])
        if p.get("answers"):
            qs = filters.by_answers(qs, services.live_version(form), p["answers"],
                                    p.get("match", "all"))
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
        return Response(_entry_body(request.user, services.readable(request.user, pk)))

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
        return Response(services.activity(request.user, services.readable(request.user, pk)))


class FormFilters(APIView):
    """What the entries list can be filtered by: the questions with set answers, and the people
    who filled entries this person may see."""

    def get(self, request: Any, pk: Any) -> Response:
        form = _form(pk)
        seen = services.visible(request.user, form).exclude(status=EntryStatus.DRAFT)
        people = seen.values_list("created_by_id", "created_by__name",
                                  "created_by__username").distinct()
        return Response({
            "answers": filters.answer_fields(services.live_version(form)),
            "people": sorted(({"id": i, "name": n or u} for i, n, u in people),
                             key=lambda x: x["name"].lower())})
