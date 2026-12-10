"""Webhooks: which events go where, what the body holds, how it is signed and retried.

Delivery rows hold metadata only. The body is built again from current data each time it is
sent, so no customer value ever sits in the delivery log."""
import ipaddress
import json
import logging
import re
import socket
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import quote, urlencode, urlparse

import requests
from django.conf import settings
from django.utils import timezone
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

from apps.core import log
from apps.core import tasks as core_tasks
from apps.forms.models import FormType

from . import values
from .models import Delivery, Integration

logger = logging.getLogger(__name__)

EVENTS = ["booking.created", "booking.updated", "booking.deleted", "inspection.started",
          "checkin.completed", "inspection.submitted", "media.completed", "pdf.ready",
          "alert.conflict", "alert.stuck_upload"]
# a form filled on its own (no booking): its entries' events
ENTRY_EVENTS = ["entry.submitted", "entry.updated", "entry.archived", "entry.deleted"]
CHECKIN = "checkin.completed"
# the one table of which form may use which event (serializer, picker and the events list read
# it): the Check-in form has only its own event, set up once for every inspection type
EVENTS_FOR: dict[str, list[str]] = {
    FormType.BOOKING: [e for e in EVENTS if e.startswith("booking.")],
    FormType.CUSTOM: [e for e in EVENTS if e != CHECKIN],
    FormType.START: [CHECKIN],
    FormType.ENTRY: ENTRY_EVENTS}
# internal event name -> the public event it becomes
PUBLIC = {"booking.created": "booking.created", "booking.updated": "booking.updated",
          # booking.assigned is for the bell only: its booking.updated already went (F-207)
          "booking.deleted": "booking.deleted",
          "inspection.started": "inspection.started", CHECKIN: CHECKIN,
          "inspection.submitted": "inspection.submitted", "media.completed": "media.completed",
          "pdf.ready": "pdf.ready", "alert.conflict": "alert.conflict",
          "alert.type_change_rejected": "alert.conflict", "alert.late_work": "alert.conflict",
          "alert.stuck_upload": "alert.stuck_upload",
          **{e: e for e in ENTRY_EVENTS}}
MAX_BODY = 1_000_000
METHODS = ["POST", "PUT", "PATCH", "GET", "DELETE"]
BODY_METHODS = ("POST", "PUT", "PATCH")
# set by the system, never by Admin (X-Vayu-* as a whole is ours)
LOCKED_HEADERS = {"content-type", "content-length", "host", "user-agent"}
HEADER_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")


# ------------------------------------------------------------------ address safety

def resolve(host: str) -> list[str]:  # pragma: no cover - real DNS; tests replace it
    return sorted({str(i[4][0]) for i in socket.getaddrinfo(host, None)})


def check_url(url: str) -> str | None:
    """A reason code if this URL must not be called, else None. Webhooks may only leave for
    public addresses, so a URL can never be used to reach our own network."""
    parts = urlparse(url)
    plain_ok = settings.WEBHOOK_ALLOW_HTTP or (parts.hostname or "") in settings.WEBHOOK_HTTP_HOSTS
    if parts.scheme != "https" and not (parts.scheme == "http" and plain_ok):
        return "https_required"
    if not parts.hostname or parts.username or parts.password:
        return "bad_url"
    try:
        addresses = resolve(parts.hostname)
    except OSError:
        return "host_not_found"
    if not settings.WEBHOOK_ALLOW_PRIVATE and not all(
            ipaddress.ip_address(a).is_global for a in addresses):
        return "blocked_address"
    return None


class BlockedAddress(OSError):
    pass


class _PeerGuard:
    """Checks the address actually connected to, so a DNS answer that changes between our check
    and the connection (DNS rebinding) cannot reach a private address."""

    def _new_conn(self) -> Any:
        sock = super()._new_conn()  # type: ignore[misc]
        if not settings.WEBHOOK_ALLOW_PRIVATE and not ipaddress.ip_address(
                sock.getpeername()[0]).is_global:
            sock.close()
            raise BlockedAddress("blocked_address")
        return sock


class GuardedHTTPConnection(_PeerGuard, HTTPConnection):
    pass


class GuardedHTTPSConnection(_PeerGuard, HTTPSConnection):
    pass


class GuardedHTTPPool(HTTPConnectionPool):
    ConnectionCls = GuardedHTTPConnection


class GuardedHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = GuardedHTTPSConnection


class GuardedAdapter(HTTPAdapter):
    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": GuardedHTTPPool,
                                                   "https": GuardedHTTPSPool}


def session() -> requests.Session:
    s = requests.Session()
    s.mount("http://", GuardedAdapter())
    s.mount("https://", GuardedAdapter())
    return s


# ------------------------------------------------------------------ routing

def _context(public: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The few facts a delivery needs later. Values are left out on purpose, except the old and
    new Booking ID (an edited ID must reach the other system)."""
    ctx: dict[str, Any] = {}
    changes = payload.get("changes") or {}
    if changes:
        ctx["changed_keys"] = sorted(changes)
        if "booking_id" in changes:
            ctx["booking_id_change"] = changes["booking_id"]
    for key in ("inspection", "revision", "media", "reason", "missing", "number"):
        if payload.get(key) is not None:
            ctx[key] = payload[key]
    if public == "alert.conflict":
        ctx["alert"] = payload.get("code") or "TYPE_CHANGE_REJECTED"
    return ctx


def targets(booking: Any, public: str) -> list[Integration]:
    """Integrations of the booking form (booking events), of the Check-in form (its event, for
    every type) and of the inspection form that handles this booking's type (the rest) that
    subscribed to this event."""
    from django.db.models import Q

    rows = Integration.objects.filter(is_active=True, form__is_active=True).select_related("form")
    if public == CHECKIN:
        return list(rows.filter(form__type=FormType.START, event=public))
    q = Q(form__type=FormType.BOOKING) & Q(event=public) \
        if public.startswith("booking.") else Q(pk__in=[])
    if booking is not None:
        q |= (Q(form__type=FormType.CUSTOM, form__inspection_type=booking.inspection_type)
              & Q(event=public))
    return list(rows.filter(q))


def _entry_deliveries(public: str, payload: dict[str, Any]) -> None:
    """An entry's event goes to its own form's integrations for that event. The delivery keeps
    only the entry's ids (and the changed keys): its body is built when it is sent."""
    rows = Integration.objects.filter(is_active=True, form_id=payload["form"], event=public)
    ctx = {"entry": payload["entry"], "entry_id": payload.get("entry_id", ""),
           **({"changed_keys": payload["keys"]} if payload.get("keys") else {})}
    for integration in rows:
        send_later(Delivery.objects.create(integration=integration, event=public, context=ctx))


def on_event(name: str, payload: dict[str, Any]) -> None:
    from apps.bookings.models import Booking

    public = PUBLIC.get(name)
    if public in ENTRY_EVENTS:
        _entry_deliveries(public, payload)
        return
    if public is None or not payload.get("booking"):
        return
    booking = Booking.objects.filter(pk=payload["booking"]).first()
    ref = payload.get("booking_id") or (booking.booking_id if booking else "")
    for integration in targets(booking, public):
        d = Delivery.objects.create(
            integration=integration, event=public, booking=booking,
            booking_uuid=str(payload["booking"]), booking_ref=ref,
            context=_context(public, payload))
        send_later(d)


def send_later(d: Delivery) -> None:
    from .tasks import deliver

    core_tasks.after_commit(lambda: deliver.delay(str(d.id)))


# ------------------------------------------------------------------ the request

def _scoped(answers: dict[str, Any], allowed: list[Any]) -> dict[str, Any]:
    return {k: v for k, v in (answers or {}).items() if not allowed or k in allowed}


def build_payload(d: Delivery, preview: bool = False) -> dict[str, Any]:
    """The standard JSON body. `preview` shows example ZIP links instead of building a ZIP."""
    from apps.bookings.models import Booking
    from apps.media import zips
    from apps.media.models import MediaAsset
    from apps.reports.models import Report

    integ = d.integration
    body: dict[str, Any] = {"event": d.event, "delivery": str(d.id),
                  "occurred_at": d.created_at.isoformat(),
                  "booking": {"id": d.booking_uuid, "booking_id": d.booking_ref}}
    for key in ("changed_keys", "inspection", "revision", "alert", "reason"):
        if key in d.context:
            body[key] = d.context[key]
    if "booking_id_change" in d.context:
        old, new = d.context["booking_id_change"]
        body["booking_id_change"] = {"from": old, "to": new}
    booking = Booking.objects.filter(pk=d.booking_uuid).first() if d.booking_uuid else None
    if booking is None or d.event == "booking.deleted":     # nothing of a deleted booking leaves
        return body
    body["booking"]["booking_id"] = booking.booking_id
    if integ.event == CHECKIN:                  # its own body (the Test button's too)
        return _checkin_body(d, body, values.Resolver(d, "preview" if preview else "send"))
    insp = booking.counted_inspection()
    if integ.include_data:
        body["data"] = {"booking": _scoped(booking.answers, integ.fields),
                        "inspection": _scoped(((insp.answers.get("inspection") or {})
                                               if insp else {}), integ.fields)}
        if not integ.fields:       # the start / end answers go only to a hook that gets everything
            body["data"]["start"] = (insp.answers.get("start") or {}) if insp else {}
            body["data"]["end"] = (insp.answers.get("end") or {}) if insp else {}
    if integ.include_pdf:
        from apps.core import links

        report = Report.objects.filter(booking=booking, status="ready").first()
        body["pdf_url"] = links.url("pdf", f"booking:{booking.id}") if report else None
    for flag, kind in ((integ.include_image_zip, "image"), (integ.include_video_zip, "video")):
        if flag:
            if preview:
                body[f"{kind}_zip_url"] = f"{settings.PUBLIC_BASE_URL}/zip/example-{kind}-link"
                continue
            has = MediaAsset.objects.filter(booking=booking, status="verified",
                                           kind__in=zips.KIND_TYPES[kind]).exists()
            # integrations get hidden files too (owner, 2026-11-28)
            z = zips.request_zip(booking, kind, for_customer=False) if has else None
            body[f"{kind}_zip_url"] = (f"{settings.PUBLIC_BASE_URL}/zip/"
                                       f"{zips.token_for(z.id)}" if z else None)
    return body


def _entry_body(d: Delivery) -> dict[str, Any]:
    """An entry's event: its ids, and (unless deleted, or not asked for) its answers as they are
    now, only the fields the integration lets leave."""
    from apps.entries.models import Entry

    integ = d.integration
    body: dict[str, Any] = {"event": d.event, "delivery": str(d.id),
                            "occurred_at": d.created_at.isoformat(), "form": integ.form.key,
                            "entry": {"id": d.context.get("entry"),
                                      "entry_id": d.context.get("entry_id")}}
    if "changed_keys" in d.context:
        body["changed_keys"] = d.context["changed_keys"]
    entry = Entry.objects.filter(pk=d.context.get("entry")).select_related("created_by").first() \
        if d.event != "entry.deleted" else None
    if entry is None:                               # nothing of a deleted entry leaves
        return body
    body["entry"].update({"entry_id": entry.entry_id, "status": entry.status,
                          "filled_by": entry.created_by.shown_name,
                          "submitted_at": entry.submitted_at.isoformat()
                          if entry.submitted_at else None})
    if integ.include_data:
        body["data"] = {"entry": _scoped(entry.answers, integ.fields)}
    if integ.include_pdf:                 # made when opened, while the Settings days last
        from apps.core import links
        from apps.reports.entry_pdf import live_template

        body["pdf_url"] = links.url("pdf", f"entry:{entry.id}") \
            if live_template(integ.form) else None
    return body


CHECKIN_KEYS = ("number", "expert", "time", "received_at", "late_minutes", "unverified_time",
                "missing_files")


def _checkin_body(d: Delivery, body: dict[str, Any], get: Any) -> dict[str, Any]:
    """checkin.completed: the booking and check-in answers, the check-in's own facts and photo
    links, and the type and form it was for. [get]: a Resolver (real or sample values)."""
    integ = d.integration
    if integ.include_data:
        body["data"] = {"booking": _scoped(get.part("booking"), integ.fields),
                        "start": _scoped(get.part("start"), integ.fields)}
    body["checkin"] = {k: get.get(f"checkin.{k}") for k in CHECKIN_KEYS}
    body["checkin"]["photos"] = {ref.split(".")[2]: get.get(ref) or []
                                 for ref in get.photo_refs("start")}
    body["job"] = {"type": get.get("job.type"), "form": get.get("job.form")}
    return body


def _entry_sample(d: Delivery, types: dict[str, str]) -> dict[str, Any]:
    """An entry form's body from made-up values (the Test and Preview buttons)."""
    integ = d.integration
    out: dict[str, Any] = {
        "event": d.event, "delivery": str(d.id), "occurred_at": d.created_at.isoformat(),
        "form": integ.form.key,
        "entry": {"id": "00000000-0000-0000-0000-000000000000",
                  "entry_id": values.sample("text", "record.entry_id")}}
    if integ.include_data:
        keys = {r.split(".", 1)[1]: t for r, t in types.items() if r.startswith("entry.")}
        out["data"] = {"entry": {k: values.sample(t, f"entry.{k}") for k, t in keys.items()
                                 if not integ.fields or k in integ.fields}}
    return out


def build_sample_payload(d: Delivery, types: dict[str, str]) -> dict[str, Any]:
    """The standard body for a form that has no job yet: values made up from each field's type."""
    integ = d.integration
    if integ.form.type == FormType.ENTRY:
        return _entry_sample(d, types)
    body: dict[str, Any] = {"event": d.event, "delivery": str(d.id),
                  "occurred_at": d.created_at.isoformat(),
                  "booking": {"id": "00000000-0000-0000-0000-000000000000",
                              "booking_id": values.sample("text", "job.booking_id")}}
    if integ.event == CHECKIN:
        return _checkin_body(d, body, values.Resolver(d, "sample", types))
    if integ.include_data:
        def part(name: str) -> dict[str, Any]:
            return {r.split(".", 1)[1]: values.sample(t, r) for r, t in types.items()
                    if r.startswith(name + ".")
                    and (not integ.fields or r.split(".", 1)[1] in integ.fields)}

        body["data"] = {"booking": part("booking"), "inspection": part("inspection")}
        if not integ.fields:
            body["data"]["start"], body["data"]["end"] = part("start"), part("end")
    for flag, key in ((integ.include_pdf, "pdf_url"), (integ.include_image_zip, "image_zip_url"),
                      (integ.include_video_zip, "video_zip_url")):
        if flag:
            body[key] = f"{settings.PUBLIC_BASE_URL}/example/{key}"
    return body


@dataclass
class Request:
    method: str
    url: str
    headers: dict[str, str]
    body: bytes | None


def _one_line(s: str) -> str:
    """A header cannot hold line breaks; a multi-line answer becomes one line."""
    return re.sub(r"[\r\n]+", " ", s).strip()


def _header_value(s: str) -> str:
    """HTTP headers are latin-1: other characters (a Hindi name) are percent-encoded."""
    return re.sub(r"[^\x00-\xff]+", lambda m: quote(m.group()), _one_line(s))


def build_request(d: Delivery, mode: str = "send", types: dict[str, str] | None = None) -> Request:
    """The whole request for one delivery. Raises values.MissingPathValue when a value in the URL
    path is empty, and any other error when the body cannot be made."""
    integ = d.integration
    if d.event == "test.ping" and integ.form.type == FormType.ENTRY and mode == "send":
        # an entry form's Test button: there is no entry to send, so its made-up values
        mode = "sample"
        types = types or {x["ref"]: x["type"] for x in values.catalogue(integ.form, integ.event)}
    resolver = values.Resolver(d, mode, types)
    get = resolver.get
    base, path = re.match(r"(https?://[^/?#]*)(.*)", integ.url, re.S).groups()      # type: ignore
    url = base + values.render(path, get, encode=True)
    query = [(q["key"], v) for q in integ.query
             if (v := _one_line(str(values.render(q["value"], get, as_text=True, sep=",") or "")))]
    if query:
        url += ("&" if "?" in url else "?") + urlencode(query)
    headers = {h["key"]: v for h in integ.headers
               if (v := _header_value(str(values.render(h["value"], get, as_text=True, sep=",")
                                          or "")))}
    raw: bytes | None = None
    if integ.method in BODY_METHODS:
        if integ.body_mode == "custom":
            data = values.render_json(integ.body, get)
        elif mode == "sample":
            data = build_sample_payload(d, types or {})
        elif d.event in ENTRY_EVENTS:
            data = _entry_body(d)
        else:
            data = build_payload(d, preview=mode != "send")
        raw = json.dumps(data, separators=(",", ":"), default=str).encode()
        if len(raw) > MAX_BODY:
            raise ValueError("body too large")
        headers["Content-Type"] = "application/json"
    headers.update({"X-Vayu-Event": d.event, "X-Vayu-Delivery": str(d.id),
                    "User-Agent": "Vayu-Webhooks/1"})
    if d.event == "test.ping":
        headers["X-Vayu-Test"] = "1"
    return Request(integ.method, url, headers, raw)


# ------------------------------------------------------------------ sending

def _finish(d: Delivery, status: str, error: str = "", http: int | None = None) -> None:
    d.status, d.error, d.response_status = status, error, http
    d.next_retry_at = None
    d.save()
    _logged(d, status, error, http)


def _logged(d: Delivery, status: str, error: str, http: int | None) -> None:
    """One webhook.delivery line per attempt: the result, never the URL or the body."""
    took = timezone.now() - d.last_attempt_at if d.last_attempt_at else timedelta(0)
    log.event("webhook.delivery", level=logging.INFO if status == "success" else logging.WARNING,
              booking=d.booking_uuid, delivery=str(d.id), integration=str(d.integration_id),
              webhook_event=d.event, status=status, error=error, http=http, attempt=d.attempts,
              duration_ms=round(took.total_seconds() * 1000))


def attempt(d: Delivery) -> Delivery:
    """One send. Retry rules: network errors, timeouts, 429 and 5xx are retried on the schedule
    (1m, 5m, 30m, 2h, 6h, 12h); any other answer is final."""
    integ = d.integration
    d.attempts += 1
    d.last_attempt_at = timezone.now()
    if not integ.is_active:
        _finish(d, "failed", "integration_disabled")
        return d
    try:
        req = build_request(d)
    except values.MissingPathValue:
        _finish(d, "failed", "missing_path_value")
        return d
    except Exception:  # noqa: BLE001 - a bad request must never kill the worker
        logger.warning("Webhook request failed for delivery %s", d.id)
        _finish(d, "failed", "request_failed")
        return d
    reason = check_url(req.url)
    if reason:
        _finish(d, "failed", reason)
        return d
    try:
        with session() as s:
            r = s.request(req.method, req.url, data=req.body, headers=req.headers,
                          timeout=settings.WEBHOOK_TIMEOUT, allow_redirects=False)
    except requests.Timeout:
        return _retry(d, "timeout", None)
    except requests.RequestException as e:
        if "blocked_address" in str(e):          # the connection went to a private address
            _finish(d, "failed", "blocked_address")
            return d
        return _retry(d, "connection_error", None)
    except Exception:  # noqa: BLE001 - whatever else breaks must not leave the delivery "sending"
        logger.warning("Webhook send failed for delivery %s", d.id)
        _finish(d, "failed", "request_failed")
        return d
    if 200 <= r.status_code < 300:
        _finish(d, "success", "", r.status_code)
    elif r.status_code == 429 or r.status_code >= 500:
        return _retry(d, f"http_{r.status_code}", r.status_code)
    else:
        _finish(d, "failed", f"http_{r.status_code}", r.status_code)
    return d


def _retry(d: Delivery, error: str, http: int | None) -> Delivery:
    schedule = settings.WEBHOOK_RETRY_SECONDS
    if d.attempts > len(schedule):
        _finish(d, "failed", "retries_exhausted", http)
        return d
    d.status, d.error, d.response_status = "retrying", error, http
    d.next_retry_at = timezone.now() + timedelta(seconds=schedule[d.attempts - 1])
    d.save()
    _logged(d, "retrying", error, http)
    return d
