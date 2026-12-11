"""The expert's Accept or Deny of a lead (docs/plan-booking-acknowledgement.md).

Every way a lead lands on an expert asks him (ask): Ops assign, a booking made with an expert, and
a new date or time before check-in. Until he accepts he can't check in. A deny needs a typed reason
or a voice note; the booking goes back to Unassigned and Ops are told (notify.handlers)."""
import uuid
from datetime import datetime, timedelta
from typing import Any

from django.db import models, transaction
from django.utils import timezone

from apps.core import events, log
from apps.core.errors import fail

from . import activity
from .models import Booking, LeadAnswer

VOICE_FIELD = "_deny_voice"         # the field key of a deny's voice note; no form may use it
VOICE_MAX_SECONDS = 60
VOICE_KEEP_DAYS = 90
REMIND_BEFORE = timedelta(hours=1)
REASON_MAX = 500


class Why(models.TextChoices):
    """Why the expert is asked: the phone words its card after it."""
    NEW = "new"
    TIME_CHANGED = "time_changed"


def ask(b: Booking, why: str) -> None:
    """The current expert must answer again (the caller saves). Clears the deny Ops saw: someone
    is on it now."""
    b.asked_at, b.asked_why = timezone.now(), why
    b.accepted_at = b.reminded_at = b.last_deny = None


def waiting(b: Booking) -> bool:
    """Assigned and not accepted. A lead assigned before asking existed counts as accepted."""
    return b.stage == "assigned" and b.asked_at is not None and b.accepted_at is None


def state(b: Booking) -> dict[str, Any] | None:
    """What the phone and Ops show for an assigned lead; None for any other stage, and for a lead
    assigned before asking existed (shown as accepted)."""
    if b.stage != "assigned" or b.asked_at is None:
        return None
    if b.accepted_at is not None:
        return {"state": "accepted", "at": b.accepted_at.isoformat()}
    return {"state": "needed", "since": b.asked_at.isoformat(), "why": b.asked_why}


def deny_shown(b: Booking) -> dict[str, Any] | None:
    """The deny Ops see on an Unassigned booking (the caller select_related last_deny__expert)."""
    d = b.last_deny
    if d is None:
        return None
    return {"by": {"id": d.expert_id, "name": d.expert.shown_name},
            "at": d.received_at.isoformat(), "reason": d.reason,
            "voice": {"id": str(d.voice_id), "seconds": d.voice_seconds} if d.voice_id else None}


def denials(b: Booking) -> list[dict[str, Any]]:
    """Each expert who denied this booking, with his latest deny (the Assign picker's note)."""
    seen: dict[int, str] = {}
    for expert_id, at in (LeadAnswer.objects.filter(booking=b, answer=LeadAnswer.Answer.DENIED)
                          .order_by("-received_at").values_list("expert_id", "received_at")):
        seen.setdefault(expert_id, at.isoformat())
    return [{"expert": e, "at": at} for e, at in seen.items()]


def _again(b: Booking, actor: Any, client_uuid: uuid.UUID) -> bool:
    """A retried request: True when this answer is already in (same result again)."""
    done = LeadAnswer.objects.filter(client_uuid=client_uuid).first()
    if done is None:
        return False
    if done.booking_id != b.pk or done.expert_id != actor.pk:
        raise fail("UUID_CONFLICT", "That request ID belongs to another request.", 409)
    return True


def _check_lead(b: Booking, actor: Any) -> None:
    if b.assigned_expert_id != actor.pk:
        raise fail("NOT_ASSIGNED", "This lead is no longer assigned to you.", 409)
    if b.stage != "assigned":
        raise fail("INVALID_STAGE", f"A {b.stage.replace('_', ' ')} lead can't be answered.", 409)


def _slot(b: Booking) -> tuple[str, str]:
    return str(b.answers.get("inspection_date") or ""), str(b.answers.get("inspection_time") or "")


def _record(b: Booking, actor: Any, answer: str, client_uuid: uuid.UUID, slot: tuple[str, str],
            answered_at: datetime | None, **extra: Any) -> LeadAnswer:
    now = timezone.now()
    return LeadAnswer.objects.create(
        booking=b, expert=actor, answer=answer, client_uuid=client_uuid,
        slot_date=slot[0][:10], slot_time=slot[1][:5],
        answered_at=min(answered_at or now, now), received_at=now, **extra)


@transaction.atomic
def accept(actor: Any, b: Booking, client_uuid: uuid.UUID, slot: tuple[str, str],
           answered_at: datetime | None) -> Booking:
    """[slot]: the date and time the phone showed. A new time since: answer again."""
    b = Booking.objects.select_for_update().get(pk=b.pk)
    if _again(b, actor, client_uuid):
        return b
    _check_lead(b, actor)
    if b.accepted_at is not None:                    # a double tap
        return b
    if slot != _slot(b):
        raise fail("TIME_CHANGED", "The lead's time changed. Look at the new time and answer "
                   "again.", 409)
    b.accepted_at = timezone.now()
    b.save(update_fields=["accepted_at"])
    _record(b, actor, LeadAnswer.Answer.ACCEPTED, client_uuid, slot, answered_at)
    activity.log(b, actor, "accepted")
    log.event("lead.accepted", booking=str(b.pk), user=actor)
    return b


def _voice(b: Booking, actor: Any, voice_id: Any, seconds: Any) -> tuple[Any, int | None]:
    """The deny's voice note: this expert's upload for this booking, arrived, at most 60 s."""
    from apps.media.models import MediaAsset

    if voice_id in (None, ""):
        return None, None
    try:
        pk = uuid.UUID(str(voice_id))
    except ValueError:
        pk = None
    asset = pk and MediaAsset.objects.filter(
        pk=pk, booking=b, uploaded_by=actor, field_key=VOICE_FIELD, kind="audio",
        status__in=("uploaded", "verifying", "verified")).first()
    ok_len = isinstance(seconds, int) and not isinstance(seconds, bool) \
        and 1 <= seconds <= VOICE_MAX_SECONDS
    if not asset or not ok_len:
        raise fail("INVALID_VOICE", "Record the voice note again (up to 60 seconds) and send it "
                   "first.")
    return asset, seconds


@transaction.atomic
def deny(actor: Any, b: Booking, client_uuid: uuid.UUID, slot: tuple[str, str],
         answered_at: datetime | None, reason: Any, voice_id: Any, voice_seconds: Any) -> None:
    """Back to Unassigned with the reason. Taken even for an old slot: he said no, Ops should
    know."""
    from .services import _changed

    b = Booking.objects.select_for_update().get(pk=b.pk)
    if _again(b, actor, client_uuid):
        return
    _check_lead(b, actor)
    if b.accepted_at is not None or b.asked_at is None:
        raise fail("ALREADY_ACCEPTED", "You accepted this lead. Call Ops if you can't go.", 409)
    text = reason.strip() if isinstance(reason, str) else ""
    if len(text) > REASON_MAX:
        raise fail("INVALID", f"Keep the reason under {REASON_MAX} characters.")
    voice, seconds = _voice(b, actor, voice_id, voice_seconds)
    if not text and voice is None:
        raise fail("REASON_REQUIRED", "Type a reason or record a voice note.")
    row = _record(b, actor, LeadAnswer.Answer.DENIED, client_uuid, slot, answered_at,
                  reason=text, voice=voice, voice_seconds=seconds)
    changes = {"stage": ["assigned", "draft"], "assigned_expert": [actor.pk, None]}
    noted: dict[str, Any] = {"reason": text}
    if voice is not None:
        noted["voice"] = {"id": str(voice.pk), "seconds": seconds}
    b.stage, b.assigned_expert, b.last_deny = "draft", None, row
    b.asked_at = b.accepted_at = b.reminded_at = None
    b.asked_why = ""
    b.answers = {k: v for k, v in b.answers.items() if k != "assigned_expert"}
    _changed(actor, b, changes, kind="denied", noted=noted)
    events.emit("lead.denied", booking=str(b.pk), booking_id=b.booking_id, expert=actor.pk)
    log.event("lead.denied", booking=str(b.pk), user=actor, has_reason=bool(text),
              has_voice=voice is not None)
