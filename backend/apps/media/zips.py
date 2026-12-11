"""ZIP of a booking's media: built once in the background, cached 7 days, opened through a
signed link that shows 'Preparing...' until it is ready."""
import logging
import os
import re
import tempfile
import time
import zipfile
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core import signing
from django.db.models import Q
from django.utils import timezone

from apps.core import links, log

from . import storage
from .models import MediaAsset, MediaZip

SALT = "media-zip"
# image: every picture and document (Ops); photo: photos only (the customer's report link)
KIND_TYPES = {"image": ("photo", "signature", "file"), "photo": ("photo",), "video": ("video",)}
TITLES = {"image": "files", "photo": "photos", "video": "videos"}
BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def download_name(z: MediaZip) -> str:
    """What the browser saves it as: "DEMO-3 photos.zip"."""
    owner = z.booking.booking_id if z.booking else z.entry.entry_id   # type: ignore[union-attr]
    return f"{owner} {TITLES.get(z.kind, z.kind)}.zip"


def _places(z: MediaZip) -> dict[str, tuple[int, str, str]]:
    """field key -> (form order, section title, field label), for readable names in the ZIP."""
    from apps.bookings.submissions import current_versions
    from apps.core.errors import CodedError
    from apps.forms.models import Field

    try:
        versions = [z.entry.version] if z.entry else [
            v for v in current_versions(z.booking).values()  # type: ignore[arg-type]
            if v is not None]
    except CodedError:
        return {}
    fields = Field.objects.filter(version__in=versions).select_related("section__page") \
        .order_by("version_id", "section__page__order", "section__order", "order", "id")
    out: dict[str, tuple[int, str, str]] = {}
    for n, f in enumerate(fields):
        out.setdefault(f.key, (n, f.section.title, f.label))
    return out


def _clean(text: str) -> str:
    return BAD_CHARS.sub("-", text).strip(" .-")[:80] or "file"


def entry_names(places: dict, assets: list) -> list[str]:
    """ "Exterior/Front bumper.jpg", "Exterior/Front bumper 2.jpg" in form order; a field no form
    knows keeps its key: "photo_x-1.jpg"."""
    total: dict[str, int] = {}
    for a in assets:
        total[a.field_key] = total.get(a.field_key, 0) + 1
    seen: dict[str, int] = {}
    used: set[str] = set()
    out = []
    for a in assets:
        seen[a.field_key] = seen.get(a.field_key, 0) + 1
        k = seen[a.field_key]
        ext = {"image/jpeg": "jpg", "image/png": "png", "image/heic": "heic",
               "application/pdf": "pdf",
               "video/mp4": "mp4", "video/quicktime": "mov"}.get(a.content_type, "bin")
        if a.field_key in places:
            _, section, label = places[a.field_key]
            base = f"{_clean(section)}/{_clean(label)}"
            base += f" {k}" if total[a.field_key] > 1 else ""
        else:
            base = f"{a.field_key}-{k}"
        name, n = f"{base}.{ext}", 1
        while name in used:                      # two fields with the same label
            n += 1
            name = f"{base} ({n}).{ext}"
        used.add(name)
        out.append(name)
    return out


def token_for(zip_id) -> str:
    return signing.TimestampSigner(salt=SALT).sign(str(zip_id))


def zip_from_token(token: str) -> MediaZip | None:
    try:
        zip_id = signing.TimestampSigner(salt=SALT).unsign(
            token, max_age=links.days() * links.DAY)     # the Settings days, checked now
    except signing.BadSignature:
        return None
    return MediaZip.objects.filter(pk=zip_id).first()


# a build still "building" after this was killed (a restart, a lost task): it counts as failed
BUILD_STUCK = timedelta(minutes=30)


def fresh(z: MediaZip) -> bool:
    return (timezone.now() - z.created_at).days < settings.ZIP_LINK_DAYS


def failed(z: MediaZip) -> bool:
    """F-080 / F-108: a failed or abandoned build is shown as failed and made again on request."""
    return z.status == "failed" or (z.status == "building"
                                    and timezone.now() - z.created_at > BUILD_STUCK)


def reusable(z: MediaZip) -> bool:
    """A cached ZIP that can be handed out again: not failed, young enough, and its file still
    there (the purge keeps the row as "expired" so a live link builds it again)."""
    return not failed(z) and fresh(z) and z.status != "expired"


def request_zip(booking, kind: str, excluded: list[str] | None = None,
                only: list[str] | None = None, for_customer: bool = True) -> MediaZip:
    """The cached ZIP if there is a fresh one with the same left-out fields and files, else start
    building. Fields the requester may not see never go into their ZIP; [only]: the files it may
    hold (none given: every file). [for_customer]: False for integrations, which get "Hide from
    customer" files too (owner, 2026-11-28)."""
    from apps.media.services import customer_hidden

    # "Hide from customer" fields stay out of every other ZIP (owner, 2026-11-27); part of the
    # cache key, so turning it on makes a fresh ZIP without them
    excluded = sorted(set(excluded or []) | (customer_hidden(booking) if for_customer else set()))
    only = sorted(only or [])
    z = MediaZip.objects.filter(booking=booking, kind=kind, excluded=excluded, only=only,
                                with_hidden=not for_customer).order_by("-created_at").first()
    if z is not None and reusable(z):
        return z
    z = MediaZip.objects.create(booking=booking, kind=kind, excluded=excluded, only=only,
                                with_hidden=not for_customer)
    build_zip.delay(str(z.id))
    return MediaZip.objects.filter(pk=z.pk).first() or z      # gone: its booking was deleted


def integration_zip(booking, kind: str, ids: set[str]) -> MediaZip | None:
    """An integration's ZIP of these files (the counted inspection's): None when none is ready
    to send. "Hide from customer" files are in it (owner, 2026-11-28)."""
    has = MediaAsset.objects.filter(booking=booking, status="verified", pk__in=ids,
                                    kind__in=KIND_TYPES[kind]).exists()
    return request_zip(booking, kind, only=sorted(ids), for_customer=False) if has else None


def entry_hidden(entry) -> set[str]:
    """An entry's questions set to "Hide from customer"."""
    from apps.forms.models import Field

    return set(Field.objects.filter(version=entry.version, config__hide_from_customer=True)
               .values_list("key", flat=True))


def request_entry_zip(entry, kind: str) -> MediaZip:
    """An entry's photos or videos as one ZIP (the links in its PDF): "Hide from customer"
    questions stay out; cached like a booking's."""
    excluded = sorted(entry_hidden(entry))
    z = MediaZip.objects.filter(entry=entry, kind=kind, excluded=excluded, only=[]) \
        .order_by("-created_at").first()
    if z is not None and reusable(z):
        return z
    z = MediaZip.objects.create(entry=entry, kind=kind, excluded=excluded, only=[])
    build_zip.delay(str(z.id))
    return MediaZip.objects.filter(pk=z.pk).first() or z


def _held(entry) -> list[str]:
    """The file ids an entry's answers hold."""
    import uuid as uuid_

    from apps.entries.services import file_ids

    out = []
    for i in (i for v in entry.answers.values() for i in file_ids(v)):
        try:
            out.append(str(uuid_.UUID(i)))
        except ValueError:               # a text answer, not a file
            continue
    return out


@shared_task
def build_zip(zip_id: str) -> None:
    z = MediaZip.objects.select_related("booking", "entry__version").get(pk=zip_id)
    owner = Q(entry=z.entry) if z.entry_id else Q(booking=z.booking)
    qs = MediaAsset.objects.filter(owner, status="verified", replaced_at__isnull=True,
                                   kind__in=KIND_TYPES[z.kind]).exclude(field_key__in=z.excluded)
    if z.entry is not None:     # only what its answers hold: no upload never saved into them
        qs = qs.filter(pk__in=_held(z.entry))
    assets = list((qs.filter(pk__in=z.only) if z.only else qs).order_by("created_at"))
    if not assets:
        MediaZip.objects.filter(pk=z.pk).update(status="failed")   # never re-made if gone
        return
    places = _places(z)
    assets.sort(key=lambda a: (places.get(a.field_key, (10**9,))[0], a.created_at))
    names = entry_names(places, assets)
    fd, path = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    began = time.monotonic()
    try:
        _write(z, assets, names, path)
        log.event("zip.built", booking=str(z.booking_id), zip=str(z.id), kind=z.kind,
                  files=len(assets), size=os.path.getsize(path),
                  duration_ms=round((time.monotonic() - began) * 1000))
    except Exception:
        z.status = "failed"                   # never "Preparing..." for 7 days (F-108)
        MediaZip.objects.filter(pk=z.pk).update(status="failed")
        logging.getLogger(__name__).exception("ZIP build failed", extra={
            "event": "zip.failed", "booking": str(z.booking_id), "zip": str(z.id),
            "kind": z.kind})
        raise
    finally:
        os.unlink(path)


def _write(z: MediaZip, assets: list, names: list[str], path: str) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for n, (a, name) in enumerate(zip(assets, names, strict=True), start=1):
            with archive.open(name, "w") as out:
                for chunk in storage.stream(a.key):
                    out.write(chunk)
            z.progress = int(100 * n / len(assets))
            MediaZip.objects.filter(pk=z.pk).update(progress=z.progress)
    z.key = f"zips/{z.id}.zip"
    storage.upload_file(path, z.key, "application/zip")
    z.status, z.built_at, z.progress = "ready", timezone.now(), 100
    saved = MediaZip.objects.filter(pk=z.pk).update(key=z.key, status=z.status,
                                                    built_at=z.built_at, progress=100)
    if not saved:                 # its booking was deleted while it was built: no orphan object
        storage.delete(z.key)
