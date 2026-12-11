"""Arrived late / finished too quickly (owner, 2026-11-29).

Three times are kept on the booking: arrived (check-in sent), began ("Start inspection" tapped)
and ended (wrap-up sent). Each is the phone's own time, or the server's when the phone's clock
was not checked or it sent none, never later than the server got it and never before the time
before it. Late = arrived after the booked time; too quick = began -> ended. The limits come from
the "timing" setting at read time, so changing a limit re-flags old jobs at once."""
from datetime import datetime

from django.db.models import Q
from django.utils import timezone

from apps.core import app_settings

# the booked date and time, as the booking's answers hold them: a new one asks the expert again
WHEN = ("inspection_date", "inspection_time")


def slot(b) -> datetime | None:
    """The booked start as an aware datetime (local time), or None when it is not set."""
    t = b.answers.get("inspection_time")
    if b.inspection_date is None or not isinstance(t, str) or ":" not in t:
        return None
    h, m = (int(x) for x in t.split(":")[:2])
    d = b.inspection_date
    return timezone.make_aware(datetime(d.year, d.month, d.day, h, m))


def _minutes(delta) -> int:
    return round(delta.total_seconds() / 60)


def moment(phone: datetime | None, server: datetime, unverified: bool,
           after: datetime | None = None) -> datetime:
    """The time a step happened: the phone's unless its clock is untrusted or it sent none; never
    after the server got it, never before [after] (the step before)."""
    at = server if unverified or phone is None else min(phone, server)
    return max(at, after) if after is not None else at


def stamp_late(b) -> None:
    """At check-in: minutes after the booked time (negative = early); None if either is unknown."""
    booked = slot(b)
    b.late_minutes = _minutes(b.arrived_at - booked) if b.arrived_at and booked else None


def stamp_duration(b) -> None:
    """Minutes from "Start inspection" to the wrap-up; None until both are known."""
    b.duration_minutes = (_minutes(b.ended_at - b.began_at)
                          if b.began_at and b.ended_at else None)


def config() -> dict:
    return app_settings.get("timing")


def min_for(inspection_type: str, cfg: dict) -> int:
    return cfg["min_minutes_by_type"].get(inspection_type, cfg["min_minutes_default"])


def late_q(cfg: dict) -> Q:
    return Q(late_minutes__gt=cfg["late_grace_minutes"])


def quick_q(cfg: dict) -> Q:
    by_type = cfg["min_minutes_by_type"]
    q = Q(duration_minutes__lt=cfg["min_minutes_default"]) & ~Q(inspection_type__in=list(by_type))
    for t, m in by_type.items():
        q |= Q(inspection_type=t, duration_minutes__lt=m)
    return q


def flags(b, cfg: dict) -> dict:
    late = b.late_minutes is not None and b.late_minutes > cfg["late_grace_minutes"]
    need = min_for(b.inspection_type, cfg)
    quick = b.duration_minutes is not None and b.duration_minutes < need
    wait = (_minutes(b.began_at - b.arrived_at) if b.arrived_at and b.began_at else None)
    return {"late_minutes": b.late_minutes, "duration_minutes": b.duration_minutes,
            # arrived_at / began_at are on the booking itself (everyone sees those)
            "wait_minutes": wait, "ended_at": b.ended_at.isoformat() if b.ended_at else None,
            "late": late, "quick": quick, "min_minutes": need,
            "grace_minutes": cfg["late_grace_minutes"],
            **{f"{f}_reviewed_{k}": _reviewed(b, f, k)
               for f in ("late", "quick") for k in ("by", "at")}}


def _reviewed(b, flag: str, what: str):
    v = getattr(b, f"{flag}_reviewed_{what}")
    return None if v is None else v.shown_name if what == "by" else v.isoformat()
