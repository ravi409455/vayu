"""The expert's Accept or Deny of a lead (docs/plan-booking-acknowledgement.md).

Every way a lead lands on an expert asks him (ask): Ops assign, a booking made with an expert, and
a new date or time before check-in. Until he accepts he can't check in. A deny needs a typed reason
or a voice note; the booking goes back to Unassigned and Ops are told (notify.handlers)."""
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.core import events, log
from apps.core.errors import fail

from . import activity
from .models import Booking, LeadAnswer
from .stages import AskedWhy, Stage, can_transition
from .timing import WHEN

VOICE_FIELD = "_deny_voice"         # the field key of a deny's voice note; no form may use it
VOICE_MAX_SECONDS = 60
VOICE_KEEP_DAYS = 90
REMIND_BEFORE = timedelta(hours=1)
REASON_MAX = 500
SLOT_SHAPE = (re.compile(r"\d{4}-\d{2}-\d{2}"), re.compile(r"\d{2}:\d{2}"))


@dataclass(frozen=True)
class Reply:
    """One Accept or Deny as the phone sent it: its request id, the date and time the phone
    showed, and when he tapped (the phone's clock; None: now)."""
    client_uuid: uuid.UUID
    slot: tuple[str, str]
    answered_at: datetime | None = None
    # the ask he answered (the lead's "since" on his phone; None: an older app)
    asked_at: datetime | None = None


@dataclass(frozen=True)
class DenyReason:
    text: Any = ""
    voice_id: Any = None
    voice_seconds: Any = None


def slot(b: Booking) -> tuple[str, str]:
    """The lead's booked date and time as the phone shows them."""
    day, time = (str(b.answers.get(k) or "") for k in WHEN)
    return day, time


def ask(b: Booking, why: str) -> None:
    """The current expert must answer again (the caller saves). Clears the deny Ops saw: someone
    is on it now."""
    b.asked_at, b.asked_why = timezone.now(), why
    b.accepted_at = b.reminded_at = b.last_deny = None


def ask_if_moved(b: Booking, changes: dict[str, Any]) -> bool:
    """A new date or time on an assigned lead asks him again (True when it did); the same time
    saved again does not."""
    moved = any(k in changes and changes[k][0] != changes[k][1] for k in WHEN)
    if b.stage == Stage.ASSIGNED and moved:
        ask(b, AskedWhy.TIME_CHANGED)
        return True
    return False


def waiting(b: Booking) -> bool:
    """Assigned and not accepted. A lead assigned before asking existed counts as accepted."""
    return b.stage == Stage.ASSIGNED and b.asked_at is not None and b.accepted_at is None


def must_accept(b: Booking, expert: Any, started_at: datetime | None = None) -> bool:
    """Is this check-in refused until he accepts? Not when he accepted, checked in (offline) and Ops
    moved the time after that: he is there. An expert who has never answered a lead is on an app
    without the Accept button: he checks in as before.
    ponytail: the last rule holds until the forced update past the first Accept build (plan,
    rollout step 4), after which no such app can start a lead; then drop it."""
    if not waiting(b):
        return False
    mine = LeadAnswer.objects.filter(expert=expert)
    there_first = started_at is not None and b.asked_at is not None and started_at < b.asked_at \
        and mine.filter(booking=b, answer=LeadAnswer.Answer.ACCEPTED).exists()
    return not there_first and mine.exists()


def state(b: Booking) -> dict[str, Any] | None:
    """What the phone and Ops show for an assigned lead; None for any other stage, and for a lead
    assigned before asking existed (shown as accepted)."""
    if b.stage != Stage.ASSIGNED or b.asked_at is None:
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
    rows = (LeadAnswer.objects.filter(booking=b, answer=LeadAnswer.Answer.DENIED)
            .order_by("expert_id", "-received_at").distinct("expert_id")
            .values_list("expert_id", "received_at"))
    return [{"expert": e, "at": at.isoformat()} for e, at in rows]


def _again(b: Booking, actor: Any, reply: Reply, answer: str) -> bool:
    """A retried request: True when this answer is already in (same result again)."""
    done = LeadAnswer.objects.filter(client_uuid=reply.client_uuid).first()
    if done is None:
        return False
    if done.booking_id != b.pk or done.expert_id != actor.pk or done.answer != answer:
        raise fail("UUID_CONFLICT", "That request ID belongs to another request.", 409)
    return True


def _check_lead(b: Booking, actor: Any, reply: Reply) -> None:
    if not all(p.fullmatch(v) for p, v in zip(SLOT_SHAPE, reply.slot, strict=True)):
        raise fail("INVALID", "Send the lead's date (YYYY-MM-DD) and time (HH:MM) as shown.")
    if b.assigned_expert_id != actor.pk:
        raise fail("NOT_ASSIGNED", "This lead is no longer assigned to you.", 409)
    if b.stage == Stage.CANCELLED:
        raise fail("NOT_ANSWERABLE", "This lead was cancelled.", 409)
    if b.stage != Stage.ASSIGNED:
        raise fail("NOT_ANSWERABLE", "You have checked in to this lead already.", 409)


def _record(b: Booking, actor: Any, answer: str, reply: Reply, **extra: Any) -> LeadAnswer:
    now = timezone.now()
    return LeadAnswer.objects.create(
        booking=b, expert=actor, answer=answer, client_uuid=reply.client_uuid,
        slot_date=reply.slot[0], slot_time=reply.slot[1], asked_at=b.asked_at,
        reminded=b.reminded_at is not None,
        # the phone's clock: never later than now, never before he was asked
        answered_at=max(min(reply.answered_at or now, now), b.asked_at or now),
        received_at=now, **extra)


def accept_if_asked(expert: Any, b: Booking) -> None:
    """For code that plays the expert (seeds, test data): his Accept, when the lead waits for
    one, before it checks him in."""
    b = Booking.objects.get(pk=b.pk)
    if waiting(b):
        accept(expert, b, Reply(uuid.uuid4(), slot(b)))


@transaction.atomic
def accept(actor: Any, b: Booking, reply: Reply) -> Booking:
    """He takes the lead and may check in. Refused for a time other than the one his phone showed
    (TIME_CHANGED): he looks at the new time and answers again."""
    b = Booking.objects.select_for_update().get(pk=b.pk)
    if _again(b, actor, reply, LeadAnswer.Answer.ACCEPTED):
        return b
    _check_lead(b, actor, reply)
    if b.accepted_at is not None:                    # a double tap
        return b
    if reply.slot != slot(b):
        raise fail("TIME_CHANGED", "The lead's time changed. Look at the new time and answer "
                   "again.", 409)
    _record(b, actor, LeadAnswer.Answer.ACCEPTED, reply)
    b.accepted_at = timezone.now()
    b.save(update_fields=["accepted_at"])
    activity.log(b, actor, "accepted", {"slot": " ".join(reply.slot)})
    log.event("lead.accepted", booking=str(b.pk), user=actor)
    return b


def _voice(b: Booking, actor: Any, why: DenyReason) -> tuple[Any, int | None]:
    """The deny's voice note: this expert's upload for this booking, arrived, at most 60 s."""
    from apps.media.models import MediaAsset

    if why.voice_id in (None, ""):
        return None, None
    try:
        pk = uuid.UUID(str(why.voice_id))
    except ValueError:
        pk = None
    asset = pk and MediaAsset.objects.filter(
        pk=pk, booking=b, uploaded_by=actor, field_key=VOICE_FIELD, kind="audio",
        status__in=("uploaded", "verifying", "verified")).first()
    seconds = why.voice_seconds
    ok_len = isinstance(seconds, int) and not isinstance(seconds, bool) \
        and 1 <= seconds <= VOICE_MAX_SECONDS
    if not asset or not ok_len:
        raise fail("INVALID_VOICE", "Record the voice note again (up to 60 seconds).")
    return asset, seconds


def _reason_text(why: DenyReason) -> str:
    if not isinstance(why.text, str | None):
        raise fail("INVALID", "The reason must be text.")
    text = (why.text or "").strip()
    if len(text) > REASON_MAX:
        raise fail("INVALID", f"Keep the reason under {REASON_MAX} characters.")
    return text


@transaction.atomic
def deny(actor: Any, b: Booking, reply: Reply, why: DenyReason) -> None:
    """Back to Unassigned with the reason. Taken even for an old slot: he said no, Ops should
    know."""
    from .services import _changed

    b = Booking.objects.select_for_update().get(pk=b.pk)
    if _again(b, actor, reply, LeadAnswer.Answer.DENIED):
        return
    _check_lead(b, actor, reply)
    if b.accepted_at is not None:
        raise fail("ALREADY_ACCEPTED", "You accepted this lead. Call Ops if you can't go.", 409)
    if reply.asked_at is not None and b.asked_at is not None and reply.asked_at != b.asked_at:
        # a deny sent offline before Ops gave it to him again: he may want it now
        raise fail("ASKED_AGAIN", "Ops gave you this lead again after your deny. Look at it and "
                   "answer again.", 409)
    if b.asked_at is None:
        raise fail("ALREADY_ACCEPTED", "This lead was given to you before answers were needed. "
                   "Call Ops if you can't go.", 409)
    text = _reason_text(why)
    voice, seconds = _voice(b, actor, why)
    if not text and voice is None:
        raise fail("DENY_REASON_REQUIRED", "Type a reason or record a voice note.")
    row = _record(b, actor, LeadAnswer.Answer.DENIED, reply, reason=text, voice=voice,
                  voice_seconds=seconds)
    noted: dict[str, Any] = {"reason": text}
    if voice is not None:
        noted["voice"] = {"id": str(voice.pk), "seconds": seconds}
    if not can_transition(b.stage, Stage.DRAFT):     # stages._LEGAL lets a deny do this
        raise fail("NOT_ANSWERABLE", "This lead can't be denied now.", 409)
    changes = {"stage": [b.stage, Stage.DRAFT], "assigned_expert": [actor.pk, None]}
    b.stage, b.assigned_expert, b.last_deny = Stage.DRAFT, None, row
    b.asked_at = b.accepted_at = b.reminded_at = None
    b.asked_why = ""
    b.answers = {k: v for k, v in b.answers.items() if k != "assigned_expert"}
    _changed(actor, b, changes, kind="denied", noted=noted)
    events.emit("lead.denied", booking=str(b.pk), booking_id=b.booking_id, expert=actor.pk)
    log.event("lead.denied", booking=str(b.pk), user=actor, has_reason=bool(text),
              has_voice=voice is not None)
