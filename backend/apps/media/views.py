"""Media API: the direct-to-storage upload flow (initiate, complete), file links, Ops file actions,
missing files, stuck uploads and ZIPs."""
from django.http import HttpResponseRedirect
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import perm, perm_any, scope_for
from apps.bookings.models import Booking
from apps.bookings.submissions import own_filter
from apps.core.errors import fail

from . import services, storage, zips
from .models import MediaAsset


def _asset(request, pk, *, write=True) -> MediaAsset:
    asset = MediaAsset.objects.select_related("booking", "entry__form").filter(pk=pk).first()
    if asset is None:
        raise fail("NOT_FOUND", "Media not found.", 404)
    if asset.entry_id is not None:          # an entry's file: the entry's own rules
        from apps.entries import services as entries

        (entries.editable if write else entries.readable)(request.user, asset.entry_id)
        return asset
    if asset.uploaded_by_id == request.user.pk:     # one's own upload, even on a job moved away
        services.writable_booking(request, asset.booking_id, moved_ok=True)
    else:                                           # anyone else's: only on one's own jobs
        (services.writable_booking if write else services.readable_booking)(request,
                                                                             asset.booking_id)
    return asset


class Initiate(APIView):
    permission_classes = [perm_any("submissions.fill", "media.manage")]

    def post(self, request):
        body, created = services.initiate(request, request.data)
        return Response(body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class Detail(APIView):
    declared_permissions = ("submissions.fill", "media.manage")

    permission_classes = [perm_any("submissions.fill", "media.manage")]

    def get(self, request, pk):
        return Response(services.progress(_asset(request, pk)))

    def delete(self, request, pk):
        services.remove(request, _asset(request, pk))
        return Response(status=status.HTTP_204_NO_CONTENT)


class BookingMedia(APIView):
    permission_classes = [perm_any("submissions.fill", "media.manage")]

    def get(self, request, pk):
        return Response(services.booking_media(request, pk))


class Complete(APIView):
    permission_classes = [perm_any("submissions.fill", "media.manage")]

    def post(self, request, pk):
        parts = request.data.get("parts")
        if not isinstance(parts, list) or not all(
                isinstance(p, dict) and isinstance(p.get("part_number"), int)
                and isinstance(p.get("etag"), str) for p in parts):
            raise ValidationError({"parts": "A list of {part_number, etag} is required."})
        asset = services.complete(_asset(request, pk), parts)
        return Response(services.progress(asset))


class Attach(APIView):
    """Ops put a file they uploaded into the submitted inspection, or swap it for an old one."""

    permission_classes = [perm("media.manage")]

    def post(self, request, pk):
        services.attach(request, _asset(request, pk), request.data.get("replaces"))
        return Response(status=status.HTTP_204_NO_CONTENT)


class MissingFiles(APIView):
    """Ops: which files a job waiting for its files still lacks, and whether it can be finished."""

    permission_classes = [perm("media.manage")]

    def get(self, request, pk):
        b = services.writable_booking(request, pk)
        rows = services.missing_files(b)
        return Response({"missing": rows, "can_finish": bool(rows),
                         "phone": services.expert_phone(b) if rows else None})


class Finish(APIView):
    """Ops: finish a job without the expert's missing files, required ones too, with a reason
    (customer_waiting, phone_lost, other) and an optional note."""

    permission_classes = [perm("media.manage")]

    def post(self, request, pk):
        b = services.finish_without_missing(
            request.user, services.writable_booking(request, pk),
            str(request.data.get("reason") or ""), str(request.data.get("note") or ""))
        return Response({"stage": b.stage})


def _refusal(user, asset: MediaAsset, hidden: set[str]):
    """Why this person gets no link to [asset] (None: they do). The one rule for a file link,
    used by one file's link and by a booking's links, so the two can never differ."""
    if asset.field_key in hidden or (
            asset.replaced_at is not None and user.role != "admin"):  # history: Admin
        return fail("NOT_FOUND", "Media not found.", 404)      # same answer as a missing file
    if asset.status == "purged" and asset.kind == "audio":   # a deny's voice note: 90 days
        return fail("VOICE_REMOVED", "This voice note was deleted after 90 days.", 410)
    if asset.kind == "audio" and asset.status == "failed":   # the phone never sends a deny's again
        return fail("VOICE_FAILED", "This voice note arrived damaged. Call the expert to hear why.",
                    410)
    if asset.kind == "audio" and asset.status != "verified":
        return fail("VOICE_NOT_READY", "The voice note is still arriving. Try again in a minute.",
                    409)
    if asset.status == "purged":                 # Admin's storage time (Settings)
        return fail("MEDIA_REMOVED", "This file was deleted after the storage time set in "
                    "Settings (Photo and video storage).", 410)
    if asset.status != "verified":
        return fail("NOT_READY", "This file is not verified yet.", 409)
    return None


def _link(asset: MediaAsset, s3=None) -> dict:
    s3 = s3 or storage.client()
    return {"url": storage.presign_get(asset.key, s3=s3),
            "preview_url": storage.presign_get(asset.preview_key, s3=s3)
            if asset.preview_key else None,
            "content_type": asset.content_type}


class Url(APIView):
    permission_classes = [perm("submissions.view")]

    def get(self, request, pk):
        asset = _asset(request, pk, write=False)
        hidden = services.hidden_fields(request.user, asset.booking) if asset.booking else set()
        refusal = _refusal(request.user, asset, hidden)
        if refusal is not None:
            raise refusal
        return Response(_link(asset))


class BookingLinks(APIView):
    """Every link this person may have to the booking's current files, in one answer: a
    photo screen of 74 photos asks once, not 74 times (each ask checks access again)."""
    permission_classes = [perm("submissions.view")]

    def get(self, request, pk):
        booking = services.readable_booking(request, pk)
        hidden = services.hidden_fields(request.user, booking)
        assets = MediaAsset.objects.filter(booking=booking, replaced_at__isnull=True)
        s3 = storage.client()
        return Response({"expires_in": storage.link_ttl(),
                         "links": {str(a.id): _link(a, s3) for a in assets
                                   if _refusal(request.user, a, hidden) is None}})


class StuckUploads(APIView):
    permission_classes = [perm("bookings.view")]

    def get(self, request):
        qs = services.stuck_uploads().select_related("booking", "uploaded_by")
        if scope_for(request.user, "bookings.view", request) == "own":
            qs = qs.filter(booking__in=Booking.objects.filter(own_filter(request.user)))
        return Response([{"id": str(a.id), "booking": str(a.booking_id),
                          "booking_id": a.booking.booking_id, "field_key": a.field_key,
                          "status": a.status, "expert": a.uploaded_by.shown_name,
                          "created_at": a.created_at} for a in qs])


class RequestZip(APIView):
    permission_classes = [perm("media.download")]

    def post(self, request, pk):
        kind = request.data.get("kind")
        if kind not in zips.KIND_TYPES:
            raise ValidationError({"kind": "Use image or video."})
        booking = services.readable_booking(request, pk)
        z = zips.request_zip(booking, kind, sorted(services.hidden_fields(request.user, booking)))
        return Response({"url": f"/api/v1/zips/{zips.token_for(z.id)}", "status": z.status},
                        status=status.HTTP_202_ACCEPTED)


class ZipDownload(APIView):
    """Opened from a link in Slack: no login, the signed token is the credential."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    def get(self, request, token):
        z = zips.zip_from_token(token)           # None past the days set in Settings
        if z is None:
            raise fail("LINK_EXPIRED", "This download link is invalid or has expired.", 404)
        if not zips.fresh(z) or z.status == "expired":   # its cached file went: build it again
            z = zips.request_entry_zip(z.entry, z.kind) if z.entry_id else zips.request_zip(
                z.booking, z.kind, z.excluded, z.only, for_customer=not z.with_hidden)
        if z.entry_id:                                    # an entry's: hidden questions out
            if zips.entry_hidden(z.entry) - set(z.excluded):
                z = zips.request_entry_zip(z.entry, z.kind)
        elif not z.with_hidden and z.booking and \
                services.customer_hidden(z.booking) - set(z.excluded):
            # made before a field was set to "Hide from customer": never hand it out; the same
            # link now gives a ZIP without it (built fresh, or the cached one already without it)
            z = zips.request_zip(z.booking, z.kind, z.excluded, z.only)
        if z.status == "ready":
            url = storage.presign_get(z.key, zips.download_name(z))
            if request.query_params.get("format") == "json":    # the "Preparing..." web page
                return Response({"status": "ready", "progress": 100, "url": url})
            return HttpResponseRedirect(url)
        if z.status == "failed":
            raise fail("NO_MEDIA", "There is nothing to download.", 404)
        return Response({"status": z.status, "progress": z.progress},
                        status=status.HTTP_202_ACCEPTED)


class FileLink(APIView):
    """A file download link that left Vayu (webhooks, the outside API, Excel): no login, the
    signed token is the credential; it works for the days set in Settings (checked now)."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    def get(self, request, token):
        from apps.core import links

        pk = links.unsign("file", token)
        asset = MediaAsset.objects.filter(pk=pk).first() if pk else None
        if asset is None:
            raise fail("LINK_EXPIRED", "This download link is invalid or has expired.", 404)
        if asset.status == "purged":
            raise fail("MEDIA_REMOVED", "This file is no longer kept on our server.", 410)
        if asset.status != "verified":
            raise fail("NOT_READY", "This file is not verified yet.", 409)
        return HttpResponseRedirect(storage.presign_get(asset.key))


class EntryZipLink(APIView):
    """The photo / video link printed in an entry's PDF: no login, signed, works for the days set
    in Settings from when the PDF was made; opens the ZIP page (built when first asked)."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    def get(self, request, token):
        from django.conf import settings

        from apps.core import links
        from apps.entries.models import Entry

        pk, _, kind = (links.unsign("entry-zip", token) or "").partition(":")
        entry = Entry.objects.filter(pk=pk).select_related("version").first() \
            if pk and kind in ("photo", "video") else None
        if entry is None:
            raise fail("LINK_EXPIRED", "This download link is invalid or has expired.", 404)
        z = zips.request_entry_zip(entry, kind)
        return HttpResponseRedirect(f"{settings.PUBLIC_BASE_URL}/zip/{zips.token_for(z.id)}")
