"""Reports API: PDF templates (drafts, publish, preview, checks), shared parts, a booking's report
(download, regenerate), problems and the public verify page."""
import base64

from django.conf import settings
from django.db.models import Max, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.http import content_disposition_header
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts import audit
from apps.accounts.permissions import perm, scope_for
from apps.bookings.models import Booking
from apps.bookings.submissions import own_filter
from apps.core import log
from apps.core.errors import fail
from apps.forms.access import may_see_submissions
from apps.forms.models import Form, FormType, MasterListItem
from apps.media import storage

from . import changes, service, shared, tasks, transfer
from .definition import validate_definition
from .models import PdfTemplate, PdfTemplateVersion, Report, SharedItem


def _template_body(t: PdfTemplate) -> dict:
    return {"id": t.id, "form": t.form_id, "form_key": t.form.key,
            "versions": [{"id": v.id, "number": v.number, "status": v.status}
                         for v in t.versions.order_by("number")]}


def _version_body(v: PdfTemplateVersion) -> dict:
    return {"id": v.id, "template": v.template_id, "number": v.number, "status": v.status,
            "definition": v.definition, "row_version": v.row_version}


class Templates(APIView):
    permission_classes = [perm("pdf_templates.view", "pdf_templates.edit")]

    def get(self, request):
        return Response([_template_body(t) for t in
                         PdfTemplate.objects.select_related("form").order_by("form__key")])

    def post(self, request):
        form = get_object_or_404(Form, pk=request.data.get("form"))
        return Response(_template_body(service.create_template(request.user, form)),
                        status=status.HTTP_201_CREATED)


class VersionDetail(APIView):
    permission_classes = [perm("pdf_templates.view", "pdf_templates.edit")]

    def get(self, request, pk):
        return Response(_version_body(get_object_or_404(PdfTemplateVersion, pk=pk)))

    def delete(self, request, pk):
        service.discard_draft(request.user, get_object_or_404(PdfTemplateVersion, pk=pk))
        return Response(status=status.HTTP_204_NO_CONTENT)

    def patch(self, request, pk):
        if "row_version" not in request.data or "definition" not in request.data:
            raise ValidationError({"detail": "definition and row_version are required."})
        v = service.save_definition(request.user, get_object_or_404(PdfTemplateVersion, pk=pk),
                                    request.data["definition"], request.data["row_version"])
        return Response(_version_body(v))


class Drafts(APIView):
    permission_classes = [perm("pdf_templates.edit")]

    def post(self, request, pk):
        v = service.create_draft(request.user, get_object_or_404(PdfTemplate, pk=pk))
        return Response(_version_body(v), status=status.HTTP_201_CREATED)


class Publish(APIView):
    permission_classes = [perm("pdf_templates.edit")]

    def post(self, request, pk):
        if "row_version" not in request.data:
            raise ValidationError({"row_version": "This field is required."})
        v = service.publish(request.user, get_object_or_404(PdfTemplateVersion, pk=pk),
                            request.data["row_version"])
        return Response(_version_body(v))


def _whole(v, low: int, high: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and low <= v <= high


def _one_page(data, d: dict) -> tuple[int | None, tuple[int, int] | None]:
    """The designer's quick preview: only_page (a template page's place in the definition), and
    optionally first_page + total_pages so its sheets keep the whole report's page numbers."""
    only = data.get("only_page")
    if only is None:
        return None, None
    if not _whole(only, 0, len(d.get("pages", [])) - 1):
        raise fail("INVALID_TEMPLATE", "only_page must be the place of one of the pages.")
    first, total = data.get("first_page"), data.get("total_pages")
    if first is None and total is None:
        return only, None
    if not (_whole(first, 1, 10_000) and _whole(total, 1, 10_000)):
        raise fail("INVALID_TEMPLATE", "first_page and total_pages must be page numbers.")
    return only, (first, total)


class Preview(APIView):
    """Render this template version with a real booking's data (nothing is stored)."""

    permission_classes = [perm("pdf_templates.edit")]

    def post(self, request, pk):
        tv = get_object_or_404(PdfTemplateVersion.objects.select_related("template__form"), pk=pk)
        # template editing is Admin-only now (R-34); kept in case that ever changes
        if scope_for(request.user, "reports.view", request) is None:
            raise fail("FORBIDDEN", "Previews use real data, so they need reports.view.", 403)
        if tv.template.form.type == FormType.ENTRY:
            return _entry_preview(request, tv)
        booking = _report_booking(request, request.data.get("booking"))
        insp = booking.counted_inspection()
        if insp is None or insp.form_version.form_id != tv.template.form_id:
            raise fail("INVALID_BOOKING", "Pick a submitted booking inspected with this form.")
        if "definition" in request.data:          # the designer: unsaved edits, with positions
            try:
                d = validate_definition(request.data["definition"])
            except ValueError as e:
                raise fail("INVALID_TEMPLATE", str(e)) from e
            only, numbering = _one_page(request.data, d)
            pdf, name, layout, checks = tasks.preview(booking, insp, d, only=only,
                                                      numbering=numbering)
            return Response({"filename": name, "pages": layout, "checks": checks,
                             "pdf": base64.b64encode(pdf).decode()})
        pdf, name = tasks.build_pdf(booking, insp, tv, "preview", 0, edge=480)
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{name}"'
        return response


def _entry_preview(request, tv: PdfTemplateVersion) -> Response | HttpResponse:
    """The designer's preview for a form filled on its own: one of that form's entries."""
    from apps.entries.models import Entry, EntryStatus

    from . import entry_pdf

    entry = Entry.objects.filter(form=tv.template.form, pk=_uuid(request.data.get("entry"))) \
        .exclude(status=EntryStatus.DRAFT).select_related("form", "version", "created_by").first()
    if entry is None:
        raise fail("INVALID_ENTRY", "Pick a submitted entry of this form.")
    if "definition" in request.data:
        try:
            d = validate_definition(request.data["definition"])
        except ValueError as e:
            raise fail("INVALID_TEMPLATE", str(e)) from e
        only, numbering = _one_page(request.data, d)
        pdf, name, layout, checks = tasks.preview(None, None, d, only=only, numbering=numbering,
                                                  src=entry_pdf.EntrySource(entry))
        return Response({"filename": name, "pages": layout, "checks": checks,
                         "pdf": base64.b64encode(pdf).decode()})
    pdf, name = entry_pdf.build(entry, tv, edge=480)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{name}"'
    return response


def _uuid(raw) -> str:
    """[raw] as a uuid, or one that matches nothing (a lookup never fails on a bad value)."""
    import uuid

    try:
        return str(uuid.UUID(str(raw)))
    except ValueError:
        return str(uuid.UUID(int=0))


def entry_pdf_response(entry, inline: bool = False) -> HttpResponse:
    """One entry's PDF on its form's live layout, made now (nothing is stored)."""
    from . import entry_pdf

    tv = entry_pdf.live_template(entry.form)
    if tv is None:
        raise fail("NO_TEMPLATE", "This form has no PDF layout yet.", 404)
    pdf, name = entry_pdf.build(entry, tv)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = content_disposition_header(not inline, name) or "attachment"
    return response


class EntryPdf(APIView):
    """GET entries/<id>/pdf: whoever may see the entry gets its PDF, made fresh."""

    def get(self, request, pk):
        from apps.entries import services as entries

        entry = entries.readable(request.user, pk)
        log.event("entry.pdf", user=request.user, entry=str(entry.id))
        return entry_pdf_response(entry)


class PdfLink(APIView):
    """A PDF link that left Vayu (a webhook's): no login, the signed token is the credential,
    and it works for the days set in Settings (checked now). A booking's: its latest PDF; an
    entry's: made now."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    def get(self, request, token):
        from django.http import HttpResponseRedirect

        from apps.core import links
        from apps.entries.models import Entry, EntryStatus

        kind, _, pk = (links.unsign("pdf", token) or "").partition(":")
        if kind == "booking":
            r = Report.objects.filter(booking_id=_uuid(pk), status="ready").first()
            if r is not None and r.key:
                return HttpResponseRedirect(storage.presign_get(r.key, r.filename))
        if kind == "entry":
            entry = Entry.objects.filter(pk=_uuid(pk)).exclude(status=EntryStatus.DRAFT) \
                .select_related("form", "version", "created_by").first()
            if entry is not None:
                return entry_pdf_response(entry, inline=True)
        raise fail("LINK_EXPIRED", "This link is invalid or has expired.", 404)


class Checks(APIView):
    """What the designer warns about: fields or sections the form lacks (publishing is blocked)
    and fields of the form the layout never shows."""

    permission_classes = [perm("pdf_templates.view", "pdf_templates.edit")]

    def post(self, request, pk):
        tv = get_object_or_404(PdfTemplateVersion.objects.select_related("template__form"), pk=pk)
        d = request.data.get("definition", tv.definition)
        try:
            d = validate_definition(d)
        except ValueError as e:
            raise fail("INVALID_TEMPLATE", str(e)) from e
        return Response({"issues": service.definition_issues(tv.template, d),
                         "unused": service.unused_fields(tv.template, d)})


def _report_booking(request, pk) -> Booking:
    qs = Booking.objects.all()
    if scope_for(request.user, "reports.view", request) == "own":
        qs = qs.filter(own_filter(request.user)).distinct()
    b = get_object_or_404(qs, pk=pk)
    # the report is the submission: judged by every form it could come from (the form of any
    # inspection actually on this booking, and any form of its type, switched off or not)
    forms = Form.objects.filter(type="custom").filter(
        Q(inspection_type=b.inspection_type)
        | Q(pk__in=b.inspections.values("form_version__form_id")))
    if any(not may_see_submissions(request.user, f) for f in forms):
        raise fail("NOT_FOUND", "Booking not found.", 404)
    return b


class BookingReport(APIView):
    permission_classes = [perm("reports.view")]

    def get(self, request, pk):
        b = _report_booking(request, pk)
        r = Report.objects.filter(booking=b).first()
        if r is None:
            raise fail("NO_REPORT", "No report has been generated yet.", 404)
        blocked = regenerate_blocked(b, r)
        # links only once the booking is Completed (the same rule _ready_report enforces)
        ready = r.status == "ready" and b.stage == "completed"
        return Response({"revision": r.revision, "status": r.status,
                         "updating": bool(r.render_started_at),       # being made right now
                         # something it shows changed since: Ops press Regenerate
                         "out_of_date": r.stale,
                         # what changed since, for the "Out of date" pop-up (beta round 2)
                         # only for who may see the booking's history (the same rows)
                         "changes": changes.since_report(b, request.user, r)
                         if scope_for(request.user, "bookings.view", request) else [],
                         "regenerate": {"allowed": blocked is None, "reason": blocked},
                         "generated_at": r.generated_at, "filename": r.filename, "error": r.error,
                         "verify_url": f"{settings.VERIFY_BASE_URL}/{r.token}",
                         # a download goes through the server so it is logged (who, when)
                         "url": f"/api/v1/bookings/{b.id}/report/download" if ready else None,
                         # same file, shown in the page instead of downloaded
                         "preview_url": storage.presign_get(r.key) if ready else None})


def regenerate_blocked(b: Booking, r: Report | None) -> str | None:
    """Why Regenerate can't be pressed now (None: it can)."""
    from apps.media.models import MediaAsset

    if b.stage != "completed":
        return "The report is made when the booking is completed."
    if b.conflict:
        return "Choose which inspection counts first."
    if MediaAsset.objects.filter(booking=b, kind="photo", status="purged").exists():
        # F-220: a new PDF would lose its photos; the last one is kept as it is
        return "Its photos were removed by the retention setting, so the last PDF is kept."
    if r is not None and r.render_started_at is not None:
        return "The report is being made."
    return None


class Regenerate(APIView):
    """Ops make the report again after changes (one new PDF, one pdf.ready)."""

    permission_classes = [perm("reports.view"), perm("submissions.edit")]

    def post(self, request, pk):
        from apps.core import tasks as core_tasks

        b = _report_booking(request, pk)
        r = Report.objects.filter(booking=b).first()
        blocked = regenerate_blocked(b, r)
        if blocked:
            raise fail("CANNOT_REGENERATE", blocked, 409)
        core_tasks.after_commit(lambda: tasks.render_report.delay(str(b.id)))
        return Response(status=status.HTTP_202_ACCEPTED)


def _ready_report(request, pk) -> Report:
    b = _report_booking(request, pk)
    r = Report.objects.filter(booking=b, status="ready").first()
    if r is None:
        raise fail("NO_REPORT", "The report is not ready yet.", 404)
    if b.stage != "completed":        # an older PDF of a booking waiting again: not passed on
        raise fail("NOT_COMPLETED", "The report is available once the booking is Completed.", 409)
    return r


class Download(APIView):
    """The PDF itself: each download is logged on the booking's timeline (who and when)."""

    permission_classes = [perm("reports.view")]

    def get(self, request, pk):
        from django.http import HttpResponseRedirect

        from apps.bookings import activity

        r = _ready_report(request, pk)
        activity.log(r.booking, request.user, "report_downloaded", {"revision": r.revision})
        return HttpResponseRedirect(storage.presign_get(r.key, r.filename))


class Shared(APIView):
    """Someone passed the report on (the check link copied, the PDF sent from a phone): logged
    on the booking's timeline. `how`: check_link | pdf."""

    permission_classes = [perm("reports.view")]

    def post(self, request, pk):
        from apps.bookings import activity

        how = request.data.get("how")
        if how not in ("check_link", "pdf"):
            raise fail("INVALID", "how must be check_link or pdf.")
        r = _ready_report(request, pk)
        activity.log(r.booking, request.user, "report_shared", {"revision": r.revision,
                                                                 "how": how})
        return Response(status=status.HTTP_204_NO_CONTENT)


class Problems(APIView):
    permission_classes = [perm("reports.view")]

    def get(self, request):
        killed = timezone.now() - tasks.STUCK_AFTER       # a render that never finished
        # a failed render (with or without an earlier PDF), one that never finished, and a
        # completed booking whose PDF is out of date ("edited but not regenerated", REQUIREMENTS
        # §9: Needs you only, no bell or push)
        qs = (Report.objects.exclude(error="") | Report.objects.filter(
            render_started_at__lt=killed) | Report.objects.filter(
            stale=True, status="ready", booking__stage="completed", booking__conflict=""))
        if scope_for(request.user, "reports.view", request) == "own":
            qs = qs.filter(booking__in=Booking.objects.filter(own_filter(request.user)))

        def problem(r) -> str:
            if r.error:
                return "failed"
            return "stuck" if r.render_started_at and r.render_started_at < killed \
                else "out_of_date"

        def since(r, kind: str):
            """When it became a problem (Needs you shows the time and groups by day)."""
            if kind == "failed":
                return r.last_failed
            return r.render_started_at if kind == "stuck" else r.stale_since

        missing = tasks.missing_reports()
        if scope_for(request.user, "reports.view", request) == "own":
            missing = missing.filter(own_filter(request.user))
        rows = qs.select_related("booking").distinct().annotate(
            last_failed=Max("renders__finished_at", filter=Q(renders__ok=False)))
        missing = missing.annotate(sent=Max("inspections__submitted_at",
                                            filter=Q(inspections__status="submitted")))
        return Response([{"booking": str(r.booking_id), "booking_id": r.booking.booking_id,
                          "status": r.status, "error": r.error, "problem": kind,
                          "out_of_date_since": r.stale_since if r.stale else None,
                          "at": since(r, kind)}
                         for r in rows for kind in [problem(r)]]
                        # completed with no report at all: Ops open it and press Regenerate
                        + [{"booking": str(b.id), "booking_id": b.booking_id, "status": "missing",
                            "error": "", "problem": "missing", "out_of_date_since": None,
                            "at": b.sent}
                           for b in missing])


class Verify(APIView):
    """Public page behind the QR code: proves a report is genuine. Summary only, no customer
    data."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    def get(self, request, token):
        r = Report.objects.filter(token=token, status="ready").select_related("booking").first()
        if r is None:
            raise fail("NOT_FOUND", "No such report.", 404)
        b = r.booking
        insp = b.counted_inspection()
        car = MasterListItem.objects.filter(list__key="car_make_model", key=b.car_make_model) \
            .values_list("label", flat=True).first() or b.car_make_model
        kind = Form.objects.filter(type="custom", inspection_type=b.inspection_type) \
            .values_list("name", flat=True).first() or b.inspection_type
        word = ((insp.scores or {}).get("overall") or {}).get("word") if insp else None
        return Response({"valid": True, "booking_id": b.booking_id, "car": car, "type": kind,
                         "date": b.inspection_date, "overall_rating": word,
                         "revision": r.revision, "generated_at": r.generated_at,
                         "current": not r.stale})


# ---------------------------------------------------------------- sharing (docs/plan-reports.md §9)

def _picture(a) -> dict:
    return {"id": str(a.id), "name": a.name, "size": a.size, "content_type": a.content_type,
            "url": f"/api/v1/form-assets/{a.id}"}


def _in_use(asset_id: str) -> bool:
    import json

    from .models import SharedRevision

    return any(asset_id in json.dumps(d) for d in [
        *PdfTemplateVersion.objects.values_list("definition", flat=True),
        *SharedRevision.objects.values_list("content", flat=True)])


class Pictures(generics.GenericAPIView):
    """The picture library: logos, watermarks and backgrounds, uploaded once, used anywhere."""

    permission_classes = [perm("pdf_templates.view", "pdf_templates.edit")]

    def get(self, request):
        from apps.forms.models import FormAsset

        return Response([_picture(a) for a in
                         FormAsset.objects.exclude(name="").order_by("name", "created_at")])

    def post(self, request):
        from apps.forms import assets

        file, name = request.FILES.get("file"), str(request.data.get("name", "")).strip()
        if file is None or not name:
            raise ValidationError({"detail": "Choose a picture and give it a name."})
        a = assets.create_asset(request.user, file.read(assets.MAX_BYTES + 1), name[:100])
        return Response(_picture(a), status=status.HTTP_201_CREATED)


class Picture(APIView):
    permission_classes = [perm("pdf_templates.edit")]

    def _get(self, pk):
        from apps.forms.models import FormAsset

        return get_object_or_404(FormAsset.objects.exclude(name=""), pk=pk)

    def patch(self, request, pk):
        a = self._get(pk)
        name = str(request.data.get("name", "")).strip()
        if not name:
            raise ValidationError({"name": "Give the picture a name."})
        old, a.name = a.name, name[:100]
        a.save(update_fields=["name"])
        audit.record(request.user, "pdf_picture.rename", "form_asset", a.id,
                     f"Renamed picture {old} to {a.name}")               # F-232
        return Response(_picture(a))

    def delete(self, request, pk):
        a = self._get(pk)
        if _in_use(str(a.id)):
            raise fail("PICTURE_IN_USE", "A template or shared theme still uses this picture.", 409)
        audit.record(request.user, "pdf_picture.delete", "form_asset", a.id,
                     f"Removed picture {a.name}")
        a.name = ""                       # out of the library; the stored file stays harmless
        a.save(update_fields=["name"])
        return Response(status=status.HTTP_204_NO_CONTENT)


def _shared_body(item: SharedItem, content: bool = False) -> dict:
    body = {"id": item.id, "kind": item.kind, "key": item.key, "name": item.name,
            "revision": item.revision, "used_by": shared.usage(item)}
    if content:
        body["content"] = item.revisions.get(revision=item.revision).content
    return body


class SharedItems(APIView):
    """Shared themes and parts. POST saves a new version and moves every template using it."""

    permission_classes = [perm("pdf_templates.view", "pdf_templates.edit")]

    @extend_schema(operation_id="pdf_shared_list")
    def get(self, request):
        qs = SharedItem.objects.order_by("kind", "name")
        if kind := request.query_params.get("kind"):
            qs = qs.filter(kind=kind)
        return Response([_shared_body(i) for i in qs])

    def post(self, request):
        d = request.data
        item, updated = shared.save(request.user, d.get("kind"), d.get("key"), d.get("name"),
                                    d.get("content"))
        return Response({**_shared_body(item, content=True), "updated": updated},
                        status=status.HTTP_201_CREATED)


class SharedItemDetail(APIView):
    """GET one item (any version); PATCH {name} renames it; DELETE removes an unused one."""

    permission_classes = [perm("pdf_templates.view", "pdf_templates.edit")]

    def patch(self, request, pk):
        item = shared.rename(request.user, get_object_or_404(SharedItem, pk=pk),
                             request.data.get("name"))
        return Response(_shared_body(item))

    def delete(self, request, pk):
        shared.delete(request.user, get_object_or_404(SharedItem, pk=pk))
        return Response(status=status.HTTP_204_NO_CONTENT)

    def get(self, request, pk):
        item = get_object_or_404(SharedItem, pk=pk)
        body = _shared_body(item, content=True)
        if rev := request.query_params.get("revision"):
            r = item.revisions.filter(revision=int(rev) if rev.isdigit() else 0).first()
            if r is None:
                raise fail("NOT_FOUND", "No such version.", 404)
            body["content"], body["revision"] = r.content, r.revision
        return Response(body)


class CopyTemplate(APIView):
    """A new template for another form, starting from this template's newest layout."""

    permission_classes = [perm("pdf_templates.edit")]

    def post(self, request, pk):
        t = get_object_or_404(PdfTemplate, pk=pk)
        form = get_object_or_404(Form, pk=request.data.get("form"))
        last = t.versions.order_by("-number").first()
        assert last is not None  # noqa: S101 - invariant, narrows the type
        return Response(_template_body(transfer.copy_template(request.user, last, form)),
                        status=status.HTTP_201_CREATED)


class ExportTemplate(APIView):
    permission_classes = [perm("pdf_templates.view", "pdf_templates.edit")]
    renderer_classes = [JSONRenderer]            # a download: never the browsable page (F-11)

    def get(self, request, pk):
        v = get_object_or_404(PdfTemplateVersion.objects.select_related("template__form"), pk=pk)
        response = Response(transfer.export_file(v))
        response["Content-Disposition"] = (f'attachment; filename="{v.template.form.key}'
                                           f'-report-v{v.number}.json"')
        return response


class ImportTemplate(APIView):
    """The file replaces the draft; what the form lacks comes back as issues to fix."""

    permission_classes = [perm("pdf_templates.edit")]

    def post(self, request, pk):
        out = transfer.import_file(request.user, get_object_or_404(PdfTemplate, pk=pk),
                                   request.data)
        return Response({**_version_body(out["version"]), "issues": out["issues"],
                         "notes": out["notes"]})


__all__ = ["generics"]
