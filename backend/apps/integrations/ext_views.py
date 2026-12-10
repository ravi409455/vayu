"""The REST API for other systems (API key auth). A key sees and writes only the forms and fields
in its scope; DELETE needs the key to have been given it explicitly."""
import contextlib
import logging
import time
import uuid
from typing import Any, cast

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import audit
from apps.bookings import review as review_service
from apps.bookings import services, submissions
from apps.bookings.models import Booking, BookingReview, Inspection
from apps.core import log
from apps.core.errors import CodedError
from apps.core.pagination import Pages
from apps.forms.models import Form, FormType

from .apikeys import ApiKeyAuthentication
from .models import ApiKey

BULK_LIMIT = 100


class HasApiKey(BasePermission):
    def has_permission(self, request: Any, view: Any) -> Any:
        return isinstance(request.auth, ApiKey)


def scope_of(request: Any, form: Form | None) -> list[str] | None:
    """The field keys this key may use on a form (["*"] = all); None = form not in scope."""
    if form is None:
        return None
    return cast(list[str] | None, request.auth.scope.get("forms", {}).get(form.key))


def permitted(allowed: list[str] | None, key: str) -> bool:
    return allowed is not None and (allowed == ["*"] or key in allowed)


def need_form(request: Any, form: Form | None) -> list[str]:
    allowed = scope_of(request, form)
    if allowed is None:
        raise CodedError("OUT_OF_SCOPE", "This key may not use that form.", 403)
    return allowed


def need_keys(allowed: list[str], keys: Any) -> None:
    bad = sorted(k for k in keys if not permitted(allowed, k))
    if bad:
        raise CodedError("OUT_OF_SCOPE", "This key may not write these fields.", 403, keys=bad)


def only(answers: dict[str, Any], allowed: list[str]) -> dict[str, Any]:
    return {k: v for k, v in (answers or {}).items() if permitted(allowed, k)}


def booking_form() -> Form | None:
    return Form.objects.filter(type=FormType.BOOKING, is_active=True).first()


def inspection_form(b: Booking) -> Form | None:
    return Form.objects.filter(type=FormType.CUSTOM, is_active=True,
                               inspection_type=b.inspection_type).first()


def find(ref: str) -> Booking:
    """A booking by internal ID (primary) or by Booking ID."""
    try:
        b = Booking.objects.filter(pk=uuid.UUID(ref)).first()
    except ValueError:
        b = Booking.objects.filter(booking_id__iexact=ref).first()
    if b is None:
        raise CodedError("NOT_FOUND", "Booking not found.", 404)
    return b


def booking_body(request: Any, b: Booking, allowed: list[str] | None = None) -> dict[str, Any]:
    """[allowed]: the key's booking fields when the caller already looked them up (a list)."""
    allowed = need_form(request, booking_form()) if allowed is None else allowed
    return {"id": str(b.id), "booking_id": b.booking_id, "stage": b.stage,
            "inspection_type": b.inspection_type, "assigned_expert": b.assigned_expert_id,
            "row_version": b.row_version, "created_at": b.created_at,
            "data": only(b.answers, allowed)}


class ExtView(APIView):
    authentication_classes = [ApiKeyAuthentication]
    permission_classes = [HasApiKey]


class Bookings(ExtView):
    @extend_schema(operation_id="ext_bookings_list")
    def get(self, request: Any) -> Response:
        allowed = need_form(request, booking_form())
        qs = Booking.objects.all()
        p = request.query_params
        for param, column in (("stage", "stage"), ("type", "inspection_type"),
                              ("city", "city")):
            if p.get(param):
                qs = qs.filter(**{column: p[param]})
        if p.get("search"):
            qs = qs.filter(booking_id__icontains=p["search"].strip())
        paginator = Pages()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([booking_body(request, b, allowed)
                                                 for b in page or []])

    def post(self, request: Any) -> Response:
        allowed = need_form(request, booking_form())
        answers = request.data.get("answers")
        if not isinstance(answers, dict):
            raise ValidationError({"answers": "An object of field keys and values is required."})
        need_keys(allowed, answers)
        if answers.get("assigned_expert"):          # choosing the expert is the assign action
            need_action(request, "assign")
        b = services.create(request.user, answers)
        audit.record(request.user, "api.booking.create", "booking", b.id,
                     f"Created booking {b.booking_id} via API key {request.auth.prefix}")
        return Response(booking_body(request, b), status=201)


def update_booking(request: Any, ref: str, answers: Any, row_version: Any=None) -> Booking:
    allowed = need_form(request, booking_form())
    if not isinstance(answers, dict):
        raise ValidationError({"answers": "An object of field keys and values is required."})
    need_keys(allowed, answers)
    if {"inspection_date", "inspection_time"} & set(answers):   # moving it is a reschedule
        need_action(request, "reschedule")
    b = find(ref)
    # an API write is last-write-wins unless the caller sends the row_version it read
    b = services.edit(request.user, b, answers, b.row_version if row_version is None
                      else row_version)
    return b


class BookingDetail(ExtView):
    def get(self, request: Any, ref: Any) -> Response:
        return Response(booking_body(request, find(ref)))

    def patch(self, request: Any, ref: Any) -> Response:
        b = update_booking(request, ref, request.data.get("answers"),
                           request.data.get("row_version"))
        return Response(booking_body(request, b))

    def delete(self, request: Any, ref: Any) -> Response:
        need_form(request, booking_form())
        if not request.auth.allow_delete:
            raise CodedError("DELETE_NOT_ALLOWED",
                             "This key may not delete. Ask an Admin to allow it.", 403)
        b = find(ref)
        audit.record(request.user, "api.booking.delete", "booking", b.id,
                     f"Deleted booking {b.booking_id} via API key {request.auth.prefix}")
        services.delete(request.user, b)
        return Response(status=204)


def need_action(request: Any, action: str) -> None:
    if action not in (request.auth.allowed_actions or []):
        log.event("api_key.refused", level=logging.WARNING, reason="action_not_allowed",
                  key_prefix=request.auth.prefix, action=action)
        raise CodedError("ACTION_NOT_ALLOWED", f"This key may not {action.replace('_', ' ')}. "
                         "Ask an Admin to allow it.", 403)


class BookingAction(ExtView):
    """POST ext/bookings/<ref>/<action>: assign (or reassign) {"expert"}, cancel {"reason"},
    reschedule {"date", "time", "reason"}, change-type {"inspection_type"}. Each one is a flag on
    the key, off by default (F-228); audited; the same rules and webhooks as on the web."""

    ACTIONS = {
        "assign": lambda u, b, d: services.assign(u, b, d.get("expert")),
        "cancel": lambda u, b, d: services.cancel(u, b, d.get("reason")),
        "reschedule": lambda u, b, d: services.reschedule(u, b, d.get("date"), d.get("time"),
                                                          d.get("reason")),
        "change_type": lambda u, b, d: services.change_type(u, b, d.get("inspection_type")),
    }

    # the booking fields each action writes: the key's field scope must cover them too
    WRITES = {"assign": ["assigned_expert"], "cancel": [],
              "reschedule": ["inspection_date", "inspection_time"],
              "change_type": ["inspection_type"]}

    @extend_schema(operation_id="ext_bookings_action")
    def post(self, request: Any, ref: Any, action: Any) -> Response:
        name = action.replace("-", "_")
        if name not in self.ACTIONS:
            raise CodedError("UNKNOWN_ACTION", "Use assign, cancel, reschedule or change-type.",
                             404)
        need_keys(need_form(request, booking_form()), self.WRITES[name])
        need_action(request, name)
        b = self.ACTIONS[name](request.user, find(ref), request.data)
        audit.record(request.user, f"api.booking.{name}", "booking", b.id,
                     f"{name.replace('_', ' ').capitalize()} {b.booking_id} via API key "
                     f"{request.auth.prefix}")
        return Response(booking_body(request, Booking.objects.get(pk=b.pk)))


def _error(e: APIException) -> dict[str, Any]:
    if isinstance(e, CodedError):
        return dict(cast(dict[str, Any], e.detail))
    return {"code": e.default_code, "detail": e.detail}


class BulkBookings(ExtView):
    """PATCH many bookings. Each item succeeds or fails on its own; the reply lists both."""

    def post(self, request: Any) -> Response:
        items = request.data.get("items")
        if not isinstance(items, list) or not items or len(items) > BULK_LIMIT:
            raise ValidationError({"items": f"Send 1 to {BULK_LIMIT} items."})
        results = []
        for item in items:
            ref = item.get("ref") if isinstance(item, dict) else None
            try:
                if not isinstance(ref, str):
                    raise ValidationError({"ref": "A booking id or Booking ID is required."})
                with transaction.atomic():
                    b = update_booking(request, ref, item.get("answers"), item.get("row_version"))
                results.append({"ref": ref, "ok": True, "booking": booking_body(request, b)})
            except APIException as e:
                results.append({"ref": ref, "ok": False, "error": _error(e)})
        return Response({"results": results,
                         "failed": sum(1 for r in results if not r["ok"])})


def latest_inspection(b: Booking) -> Inspection:
    """The same inspection a PATCH writes to (the counted one); before any submission, the
    running draft; never past a conflict, where nothing counts until Ops choose."""
    insp = b.counted_inspection() or (
        None if b.conflict else b.inspections.filter(status="draft").order_by("-created_at")
        .first())
    if insp is None:
        raise CodedError("NO_INSPECTION", "This booking has no inspection yet.", 404)
    return insp


class BookingInspection(ExtView):
    def get(self, request: Any, ref: Any) -> Response:
        b = find(ref)
        allowed = need_form(request, inspection_form(b))
        insp = latest_inspection(b)
        return Response({"id": str(insp.id), "status": insp.status,
                         "row_version": insp.row_version,
                         "data": only(insp.answers.get("inspection") or {}, allowed)})

    def patch(self, request: Any, ref: Any) -> Response:
        b = find(ref)
        allowed = need_form(request, inspection_form(b))
        answers = request.data.get("answers")
        if not isinstance(answers, dict):
            raise ValidationError({"answers": "An object of field keys and values is required."})
        need_keys(allowed, answers)
        # only the inspection that counts: a draft is overwritten by the expert's submit, a
        # superseded one never reaches the report
        insp = b.counted_inspection()
        if insp is None:
            raise CodedError("NOT_SUBMITTED", "This booking has no submitted inspection yet.", 409)
        rv = request.data.get("row_version")
        insp = submissions.edit_inspection(request.user, insp, {"inspection": answers},
                                           insp.row_version if rv is None else rv)
        return Response({"id": str(insp.id), "status": insp.status,
                         "row_version": insp.row_version,
                         "data": only(insp.answers.get("inspection") or {}, allowed)})


def review_form() -> Form | None:
    return Form.objects.filter(type=FormType.REVIEW, is_active=True).first()


class BookingReviewAnswers(ExtView):
    """Ops' Review of a booking, for a key with the Review form in its scope: read its answers
    (Approved? among them) and write those in scope, as the Review tab saves them (checked,
    Calculations worked out again, logged). Rockwell writes the conveyance km from the
    check-ins and reads Approved? before it posts an expert's day (docs/plan-rockwell-
    integration.md, P3.4). The Review opens at the check-in: before it, 409 REVIEW_NOT_OPEN."""

    def _body(self, b: Booking, review: Any, allowed: list[str]) -> Response:
        return Response({"open": review_service.is_open(b),
                         "row_version": review.row_version if review else 0,
                         "data": only(review.answers if review else {}, allowed)})

    def get(self, request: Any, ref: Any) -> Response:
        b = find(ref)
        allowed = need_form(request, review_form())
        return self._body(b, BookingReview.objects.filter(booking=b).first(), allowed)

    def patch(self, request: Any, ref: Any) -> Response:
        b = find(ref)
        allowed = need_form(request, review_form())
        answers = request.data.get("answers")
        if not isinstance(answers, dict):
            raise ValidationError({"answers": "An object of field keys and values is required."})
        need_keys(allowed, answers)
        # without row_version: the latest Review, read under its lock (two writers at once, e.g.
        # rockwell working one expert's day out twice, never refuse each other)
        review = review_service.save(request.user, b, answers, None,
                                     request.data.get("row_version"))
        return self._body(b, review, allowed)


class BookingInspectionFile(ExtView):
    """A photo put straight into a photo question of the submitted inspection: the request body
    is the image itself (JPEG, PNG, WebP or HEIC). A full question has its last photo replaced
    (kept as history), as Ops' Replace does; the report goes out of date. Rockwell's cover
    photo (docs/plan-rockwell-integration.md). The key's scope is the gate: it may fill any
    photo question in it, also one Ops may only view (the key acts as the service Admin)."""

    @extend_schema(operation_id="ext_bookings_inspection_file_update",
                   request={t: {"type": "string", "format": "binary"}
                            for t in ("image/jpeg", "image/png", "image/webp", "image/heic")},
                   responses={201: {"type": "object", "additionalProperties": {}}})
    def put(self, request: Any, ref: Any, key: str) -> Response:
        from apps.bookings.submissions import current_versions
        from apps.media.services import ops as media_ops
        from apps.media.services.access import field_for
        from apps.media.services.uploads import LIMITS

        b = find(ref)
        need_keys(need_form(request, inspection_form(b)), [key])
        field = field_for(b, key)
        # the inspection's own question (its pinned form, also an older one), not the check-in's
        # or wrap-up's
        if field.version_id != current_versions(b)["inspection"].id:
            raise CodedError("OUT_OF_SCOPE", "This key may not write these fields.", 403,
                             keys=[key])
        if field.type != "photo":
            raise CodedError("WRONG_KIND", f"'{key}' takes {field.type}, not a photo.", 400)
        limit, types = LIMITS["photo"]
        ctype = (request.content_type or "").split(";")[0].strip()
        if ctype not in types:
            raise CodedError("INVALID_CONTENT_TYPE", f"Send the photo as one of: "
                             f"{', '.join(sorted(types))}.", 400)
        # read from the stream with our own cap: request.body stops at Django's 2.5 MB
        # (DATA_UPLOAD_MAX_MEMORY_SIZE), far below a phone photo's 25 MB
        data = request._request.read(limit + 1)
        if not data:
            raise CodedError("INVALID_MEDIA", "The request body is the photo itself.", 400)
        if len(data) > limit:
            raise CodedError("TOO_LARGE", f"A photo may be at most {limit // (1024 * 1024)} MB.",
                             400)
        asset, replaces = media_ops.put_photo(request, b, field, data, ctype)
        audit.record(request.user, "api.inspection.photo", "booking", b.id,
                     f"Photo put into '{key}' of {b.booking_id} via API key {request.auth.prefix}")
        return Response({"id": str(asset.id), "field_key": key, "replaced": replaces,
                         "status": asset.status}, status=201)


REPORT_WAIT, REPORT_POLL = 60, 2      # seconds: a PDF takes ~20 s on a cloud core, ~60 s at worst
REPORT_WAITERS = 2                     # callers waiting at once; more get "making" at once


class BookingReportAgain(ExtView):
    """Make the report from today's answers and wait for it (as Ops' Regenerate makes it: one
    new PDF, one pdf.ready). For a key with the booking's inspection form in its scope: rockwell
    asks once after it filled the inspection in, then posts the PDF (P4).
    200 {status: ready, revision, pdf_url}: a PDF with today's answers. A current PDF is
    returned as it is, and a render already asked for is waited for, never asked again.
    202 {status: making}: not done yet (busy, or past the wait); ask again a little later.
    409 CANNOT_REGENERATE: not completed yet (the report is made at completion).
    502 REPORT_FAILED: the render asked for failed; Vayu tries it again by itself."""

    @extend_schema(operation_id="ext_bookings_report_regenerate", request=None,
                   responses={200: {"type": "object", "additionalProperties": {}},
                              202: {"type": "object", "additionalProperties": {}}})
    def post(self, request: Any, ref: Any) -> Response:
        from django.core.cache import cache

        b = find(ref)
        need_form(request, inspection_form(b))
        began = time.monotonic()
        # ponytail: a counter in Redis caps the web threads held; a callback (pdf.ready) when
        # many callers wait at once
        cache.add(WAITING, 0, timeout=WAITING_TTL)   # a crash's leftover count runs out
        try:
            waiting = cache.incr(WAITING)
        except ValueError:                           # ran out just now
            cache.add(WAITING, 1, timeout=WAITING_TTL)
            waiting = 1
        try:
            outcome, body = _report_wait(request, b, began + (
                REPORT_WAIT if waiting <= REPORT_WAITERS else 0))
        finally:
            with contextlib.suppress(ValueError):    # the count ran out while waiting
                cache.decr(WAITING)
        log.event("api.report.wait", booking=str(b.id), outcome=outcome,
                  waited_ms=round((time.monotonic() - began) * 1000))
        if outcome == "failed":
            raise CodedError("REPORT_FAILED", "The report could not be made; Vayu tries again "
                             "by itself within 30 minutes.", 502)
        return Response(body, status=200 if outcome == "ready" else 202)


WAITING, WAITING_TTL = "ext-report-waiting", 600


def _report_wait(request: Any, b: Booking, deadline: float) -> tuple[str, dict[str, Any]]:
    """(ready | making | failed, the answer). The render this booking was last asked for is
    kept in Redis (its revision and time) so a second caller, or the same one asking again,
    waits for it instead of asking for another."""
    from django.core.cache import cache

    from apps.core import links
    from apps.core import tasks as core_tasks
    from apps.reports import tasks as report_tasks
    from apps.reports.models import Report, ReportStatus
    from apps.reports.views import regenerate_blocked

    key = f"ext-report-asked:{b.id}"
    if b.stage != "completed" or b.conflict:      # no PDF to give or wait for yet
        raise CodedError("CANNOT_REGENERATE", regenerate_blocked(b, None) or "", 409,
                         stage=b.stage)
    while True:
        r = Report.objects.filter(booking=b).first()
        running = report_tasks.rendering(r)
        if r is not None and r.status == ReportStatus.READY and not r.stale and not running:
            return "ready", {"status": "ready", "revision": r.revision,
                             "pdf_url": links.url("pdf", f"booking:{b.id}")}
        asked = cache.get(key)               # [revision then, time asked] of the last ask
        # none yet: the completion render is on its way (the sweep makes a lost one)
        if r is not None and not running:
            if asked and r.revision <= asked[0] and r.renders.filter(
                    started_at__gte=asked[1], ok=False).exists():
                return "failed", {}
            if not asked or r.revision > asked[0]:
                blocked = regenerate_blocked(b, r)
                if blocked:
                    raise CodedError("CANNOT_REGENERATE", blocked, 409, stage=b.stage)
                mark, ttl = [r.revision, timezone.now()], report_tasks.STUCK_AFTER.seconds
                if asked:                    # our render is done, but the data changed again
                    cache.set(key, mark, timeout=ttl)
                # first ask: only one of two callers at once wins
                if asked or cache.add(key, mark, timeout=ttl):
                    audit.record(request.user, "api.report.regenerate", "booking", b.id,
                                 f"Report made again for {b.booking_id} via API key "
                                 f"{request.auth.prefix}")
                    core_tasks.after_commit(
                        lambda: report_tasks.render_report.delay(str(b.id)))
        if time.monotonic() >= deadline:
            return "making", {"status": "making"}
        time.sleep(REPORT_POLL)


def _entry_body(request: Any, e: Any) -> dict[str, Any]:
    allowed = need_form(request, e.form)
    return {"entry": {"id": str(e.id), "entry_id": e.entry_id, "status": e.status},
            "form": e.form.key, "row_version": e.row_version, "submitted_at": e.submitted_at,
            "data": only(e.answers, allowed)}


class FormEntries(ExtView):
    """POST ext/forms/<id>/entries {answers}: a new entry of a form filled on its own,
    submitted and checked like a submit on the web (a required answer missing: 400)."""

    def post(self, request: Any, pk: int) -> Response:
        from apps.entries import services as entries

        form = Form.objects.filter(pk=pk, type=FormType.ENTRY).first()
        allowed = need_form(request, form)
        answers = request.data.get("answers") if isinstance(request.data, dict) else None
        if not isinstance(answers, dict):
            raise ValidationError({"answers": "An object of field keys and values is required."})
        need_keys(allowed, answers)
        e = entries.save(request.user, form, None, answers, submit=True)     # type: ignore[arg-type]
        log.event("api.entry.created", key_prefix=request.auth.prefix, entry=str(e.id))
        return Response(_entry_body(request, e), status=201)


class EntryDetail(ExtView):
    """GET / PATCH ext/entries/<entry ID or id> {answers, row_version?}: an API write is
    last-write-wins unless it sends the row_version it read."""

    def _find(self, request: Any, ref: str) -> Any:
        from apps.entries.models import Entry, EntryStatus

        qs = Entry.objects.select_related("form").exclude(status=EntryStatus.DRAFT)
        try:
            e = qs.filter(pk=uuid.UUID(ref)).first()
        except ValueError:
            e = qs.filter(entry_id=ref).first()
        if e is None or scope_of(request, e.form) is None:   # out of scope: as if missing
            raise CodedError("NOT_FOUND", "No such entry.", 404)
        return e

    def get(self, request: Any, ref: str) -> Response:
        return Response(_entry_body(request, self._find(request, ref)))

    def patch(self, request: Any, ref: str) -> Response:
        from apps.entries import services as entries

        e = self._find(request, ref)
        answers = request.data.get("answers") if isinstance(request.data, dict) else None
        if not isinstance(answers, dict):
            raise ValidationError({"answers": "An object of field keys and values is required."})
        need_keys(need_form(request, e.form), answers)
        rv = request.data.get("row_version", e.row_version)
        e = entries.save(request.user, e.form, e, answers, rv)
        return Response(_entry_body(request, e))
