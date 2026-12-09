"""Ops adding, replacing and removing files on a submitted job."""

from typing import Any, cast

from django.db import transaction
from django.utils import timezone
from rest_framework.request import Request

from apps.bookings import activity
from apps.bookings.changes import stamp
from apps.bookings.models import Booking
from apps.core import events
from apps.core import tasks as core_tasks
from apps.core.errors import fail
from apps.forms.access import levels_for
from apps.forms.models import PARTS, Field

from .. import storage
from ..models import MediaAsset, MediaZip
from .access import field_for, hidden_fields, is_manager
from .answers import expected_media, first_unarrived, live_asset, max_count, submitted_answer
from .cleanup import asset_keys, drop_zips
from .completion import check_completion

OPS_KINDS = ("photo", "video", "file")


# what a file field's "allowed" setting lets in
FILE_TYPES = {"image": {"image/jpeg", "image/png"}, "pdf": {"application/pdf"}}


OPS_STAGES = ("submitted", "completed")


LOOSE_LIMIT = 10      # Ops uploads per field not in the answers (yet)


def check_ops_upload(booking: Booking, field: Field, user: Any) -> None:
    """What Ops and Admin may put on a booking: photos, videos and files, once the expert has
    submitted or Ops took the inspection over, on fields the Admin has not blocked and they may
    see."""
    if field.key in hidden_fields(user, booking):
        raise fail("UNKNOWN_FIELD", f"'{field.key}' is not a field of this inspection.")
    if user.role != "admin" and levels_for(field.version, user.role, booking.stage).get(
            field.key) != "edit":
        raise fail("FIELD_ACCESS", f"You cannot change '{field.label}' at this stage.", 403)
    if field.type not in OPS_KINDS:
        raise fail("OPS_UPLOAD_NOT_ALLOWED", "Ops can add only photos, videos and files.", 403)
    if booking.stage not in OPS_STAGES and not (       # or a half-done one Ops took over (beta #19)
            booking.stage == "in_progress" and booking.inspections.filter(
                status="draft", taken_over_at__isnull=False).exists()):
        raise fail("NOT_SUBMITTED", "Files can be added only after the expert submits.", 409)
    if field.config.get("ops_upload", True) is not True:
        raise fail("OPS_UPLOAD_BLOCKED", f"Admin has blocked uploads by Ops on '{field.label}'.",
                   403)


def put_photo(request: Request, booking: Booking, field: Field, data: bytes,
              content_type: str) -> tuple[MediaAsset, str | None]:
    """A photo an API key sends into a photo question of the submitted inspection: stored,
    checked to be a real picture, then attached as Ops' Replace does (a full question has its
    last photo replaced, kept as history). (the asset, the id it replaced or None). A file that
    is not a picture is refused before it can push out a good one."""
    import hashlib
    import uuid

    from ..tasks import verify_asset

    _, _, ids = submitted_answer(booking, field)
    # ponytail: picked before attach's lock; two PUTs on one full field at once can clash
    # (409), fine for one writer (rockwell, once per booking)
    replaces = (first_unarrived(booking, ids) or ids[-1]) \
        if ids and len(ids) >= max_count(field) else None
    asset = MediaAsset(booking=booking, uploaded_by=cast(Any, request.user), field_key=field.key,
                       kind="photo", content_type=content_type, size=len(data),
                       sha256=hashlib.sha256(data).hexdigest(), source="gallery",
                       client_uuid=uuid.uuid4(), status="uploaded")
    asset.key = f"bookings/{booking.id}/{asset.id}"
    storage.put(asset.key, data, content_type)
    try:
        asset.save()
        # checked now, not in the background: the report prints verified photos only, and the
        # caller asks for the report right after
        if verify_asset(str(asset.id)) != "verified":
            raise fail("INVALID_MEDIA", "That file is not a picture Vayu can read.")
        attach(request, asset, replaces=replaces)
    except Exception:
        # nothing half-added (no row, no stored file), unless the answers already name it
        if str(asset.id) not in submitted_answer(booking, field)[2]:
            MediaAsset.objects.filter(pk=asset.pk).delete()
            storage.delete(asset.key)
        raise
    asset.refresh_from_db(fields=["status"])
    return asset, replaces


def attach(request: Request, new: MediaAsset, replaces: Any=None) -> None:
    """Ops put a file they uploaded into the submitted inspection: in place of `replaces` (kept as
    history, Admin can still open it) or added to the field. The report is marked out of date."""
    from apps.scoring import service as scoring

    if new.booking_id is None:               # an entry takes its files when it is saved
        raise fail("UNKNOWN_MEDIA", "This file is not on a booking.")
    user = request.user
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=new.booking_id)
        new = MediaAsset.objects.select_for_update().get(pk=new.pk)
        field = field_for(booking, new.field_key)
        check_ops_upload(booking, field, user)
        if new.uploaded_by_id != user.pk or new.replaced_at is not None or new.status == "failed":
            raise fail("UNKNOWN_MEDIA", "Upload the file first.")
        # half-sent: must not push out a good one
        if new.status not in ("uploaded", "verifying", "verified"):
            raise fail("UPLOAD_NOT_FINISHED", "The file is still uploading.", 409)
        insp, part, ids = submitted_answer(booking, field, lock=True)
        answers = dict(insp.answers.get(part) or {})
        if str(new.id) in ids:
            return                                           # a retry: already in place
        old = None
        # an Ops "add" to a full field takes the place of a file that never arrived (a lost
        # phone), so the job can be finished; with room left it is simply added
        if replaces is None and len(ids) >= max_count(field):
            replaces = first_unarrived(booking, ids)
        if replaces is not None:
            old = live_asset(booking, field.key, replaces)
            if old is None or str(old.id) not in ids:
                raise fail("UNKNOWN_MEDIA", "The file to replace is not on this field.")
            ids[ids.index(str(old.id))] = str(new.id)
        else:
            limit = max_count(field)
            if len(ids) >= limit:
                raise fail("TOO_MANY",
                           f"'{field.label}' takes at most {limit}. Replace one instead.", 409)
            ids.append(str(new.id))
        answers[field.key] = ids
        insp.answers = {**insp.answers, part: answers}
        stamp(insp, user, [field.key])
        insp.save()
        if old is not None:
            old.replaced_by, old.replaced_at = new, timezone.now()
            old.save(update_fields=["replaced_by", "replaced_at"])
        scoring.recompute(insp)
        drop_zips(MediaZip.objects.filter(booking=booking))      # cached ZIPs no longer match
        activity.log(booking, user, "media_replaced" if old else "media_added",
                     {"media": [str(old.id) if old else None, str(new.id)]},
                     keys=[f"{part}.{field.key}"], inspection=insp)
        events.emit("inspection.updated", booking=str(booking.id), inspection=str(insp.id),
                    keys=[field.key])                     # the report: out of date (handlers)
    check_completion(booking.id)     # a submitted booking now also waits for this file


def remove(request: Request, asset: MediaAsset) -> None:
    """Nobody deletes a submitted file (Ops replace it instead). Anyone may only take back a file
    they uploaded themselves that no submitted inspection uses yet (the expert's Remove button, an
    Ops upload that was never attached), so a retake is never blocked by an unwanted file. An
    entry's file leaves its answers when the entry is saved without it; here only an own upload
    not in its answers yet."""
    user = request.user
    if asset.entry is not None:
        values = asset.entry.answers.get(asset.field_key)
        used = str(asset.id) in (values if isinstance(values, list) else [values])
        if asset.uploaded_by_id != user.pk or used:
            raise fail("DELETE_NOT_ALLOWED", "You can only take back your own file before it is "
                       "saved.", 403)
        drop_file(asset)
        return
    # a file is a booking's or an entry's (a database constraint); an entry's returned above
    booking = cast(Booking, asset.booking)
    # named by a submitted inspection's file fields (not just any text that quotes the id)
    used = any(str(asset.id) in expected_media(i) for i in booking.inspections.filter(
        status="submitted"))
    mine_unused = asset.uploaded_by_id == user.pk and not used and asset.replaced_at is None
    if not mine_unused or (booking.stage in ("completed", "cancelled")
                           and not is_manager(user, request)):
        raise fail("DELETE_NOT_ALLOWED", "You can only take back your own file before it is "
                   "submitted.", 403)
    delete_asset(user, asset)


def drop_file(asset: MediaAsset) -> None:
    """The row now; its objects (and an unfinished upload) once the change is really saved."""
    keys = asset_keys(asset)
    upload, key = asset.upload_id, asset.key
    asset.delete()

    def clean_storage() -> None:
        for k in keys:
            storage.delete(k)
        if upload:
            storage.abort_multipart(key, upload)

    core_tasks.after_commit(clean_storage)


def delete_asset(actor: Any, asset: MediaAsset) -> None:
    """Ops remove a file after submission: the object, its preview, its reference in the answers."""
    from apps.scoring import service as scoring

    booking = cast(Booking, asset.booking)   # remove() handles an entry's file itself
    with transaction.atomic():
        for insp in booking.inspections.select_for_update().all():
            changed = False
            for part in PARTS:
                answers = dict(insp.answers.get(part) or {})
                for key, value in answers.items():
                    if value == str(asset.id):
                        answers[key] = None
                        changed = True
                    elif isinstance(value, list) and str(asset.id) in value:
                        answers[key] = [v for v in value if v != str(asset.id)]
                        changed = True
                if changed:
                    insp.answers = {**insp.answers, part: {k: v for k, v in answers.items()
                                                           if v not in (None, [])}}
            if changed:
                stamp(insp, actor, [asset.field_key])
                insp.save()
                scoring.recompute(insp)
        drop_zips(MediaZip.objects.filter(booking=asset.booking))  # cached ZIPs no longer match
        drop_file(asset)
    events.emit("media.deleted", booking=str(asset.booking_id), field_key=asset.field_key)
    check_completion(asset.booking_id)        # the removed file may have been the one holding it up
