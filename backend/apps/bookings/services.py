"""Booking rules: create, edit (with the stale-edit guard), assign, reschedule, cancel,
force-release, change type and delete. Each change is stamped, audited and emitted as an event."""
from datetime import date, datetime
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts import audit
from apps.accounts.models import Role, User
from apps.accounts.permissions import scope_for
from apps.core import events
from apps.core import tasks as core_tasks
from apps.core.concurrency import check_row_version
from apps.core.errors import fail
from apps.forms.access import levels_for
from apps.forms.fieldtypes import AnswerError, clean_answer
from apps.forms.models import Field, Form, FormType, FormVersion, MasterListItem, VersionStatus
from apps.forms.rules import validate_answers

from . import activity, lead_answers, timing
from .changes import stamp
from .models import Booking, Inspection, RescheduleLog
from .stages import can_transition

COLUMNS = {"customer_name": "customer_name", "customer_phone": "customer_phone", "city": "city",
           "car_make_model": "car_make_model", "inspection_type": "inspection_type",
           "booking_id": "booking_id"}
ACTION_ONLY = ("assigned_expert", "inspection_type")  # changed through their own actions



def today() -> str:
    return timezone.localdate().isoformat()


def booking_form_version() -> FormVersion:
    form = Form.objects.filter(type=FormType.BOOKING).first()
    version = (form.versions.filter(status=VersionStatus.PUBLISHED).order_by("-number").first()
               if form else None)
    if version is None:
        raise fail("NO_BOOKING_FORM", "Publish the booking form first.", 409)
    return version


def active_item(list_key: str, key: str) -> bool:
    return MasterListItem.objects.filter(list__key=list_key, key=key, archived=False).exists()


def active_inspection_type(key: str) -> bool:
    """Is there a live custom form that handles this inspection type?"""
    return Form.objects.filter(type=FormType.CUSTOM, is_active=True, inspection_type=key,
                               versions__status=VersionStatus.PUBLISHED).exists()


def clean(version: FormVersion, answers: dict[str, Any],
          kept: dict[str, Any] | None = None) -> dict[str, Any]:
    messages: dict[str, Any] = {}
    cleaned, errors = validate_answers(version, {"booking": answers}, today(), kept=kept,
                                       messages=messages)
    if errors:
        raise fail("INVALID_ANSWERS", "Some answers are invalid.", errors=errors,
                   messages=messages)
    return cleaned


def sync_columns(b: Booking) -> None:
    a = b.answers
    for key, column in COLUMNS.items():
        setattr(b, column, a.get(key) or "")
    b.inspection_date = (date.fromisoformat(a["inspection_date"])
                         if a.get("inspection_date") else None)


def _ensure_unique(booking_id: str, exclude: Any=None) -> None:
    qs = Booking.objects.filter(booking_id__iexact=booking_id.strip())
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    if qs.exists():
        raise fail("DUPLICATE_BOOKING_ID", f"Booking ID '{booking_id}' is already used.")


def _save(b: Booking) -> None:
    try:
        with transaction.atomic():
            b.save()
    except IntegrityError as e:  # lost a race on the unique booking ID
        raise fail("DUPLICATE_BOOKING_ID", "That booking ID is already used.") from e


def _touch(b: Booking, actor: Any, keys: list[str]) -> None:
    stamp(b, actor, keys)


@transaction.atomic
def create(actor: Any, answers: dict[str, Any]) -> Booking:
    version = booking_form_version()
    cleaned = clean(version, answers)
    _ensure_unique(cleaned["booking_id"])
    if cleaned.get("assigned_expert") and scope_for(actor, "bookings.assign") is None:
        raise fail("FORBIDDEN", "Choosing the expert needs the assign permission.", 403)  # F-057
    b = Booking(answers=cleaned, created_by=actor, last_edited_by=actor,
                last_edited_at=timezone.now())
    sync_columns(b)
    if cleaned.get("assigned_expert"):
        b.assigned_expert_id, b.stage = cleaned["assigned_expert"], "assigned"
        lead_answers.ask(b, lead_answers.Why.NEW)
    _save(b)
    activity.log(b, actor, "created", {"stage": [None, b.stage]} if b.stage != "draft" else {})
    events.emit("booking.created", booking=str(b.id), booking_id=b.booking_id)
    return b


@transaction.atomic
def edit(actor: Any, b: Booking, new_answers: dict[str, Any], row_version: int) -> Booking:
    b = Booking.objects.select_for_update().get(pk=b.pk)
    check_row_version(b, row_version, "STALE_BOOKING",
                      "Someone changed this booking since you opened it.", who=True)
    if b.stage == "in_progress":       # owner, 2026-12-07: before check-in or after the inspection
        raise fail("BOOKING_LOCKED", "Booking details can't be changed while the inspection is in "
                   "progress.", 409)
    forbidden = [k for k in new_answers if k in ACTION_ONLY]
    if forbidden:
        raise fail("USE_ACTION", f"{', '.join(forbidden)} change through their own actions.")
    version = booking_form_version()
    levels = levels_for(version, actor.role, b.stage)
    default = "edit" if actor.role == "admin" else "view"
    # Hidden fields are refused whatever the value (else a 403-or-not leaks whether a guess
    # matches); read-only fields may be re-sent unchanged, as a UI resends the whole form.
    locked = sorted(k for k, v in new_answers.items()
                    if levels.get(k, default) == "hidden"
                    or (v != b.answers.get(k) and levels.get(k, default) != "edit"))
    if locked:  # checked before validation
        raise fail("FIELD_ACCESS", "You cannot change these fields at this stage.",
                   403, keys=locked)
    merged = {**b.answers, **new_answers}
    cleaned = clean(version, merged, kept=b.answers)
    changes = {k: [b.answers.get(k), cleaned.get(k)] for k in set(cleaned) | set(b.answers)
               if b.answers.get(k) != cleaned.get(k)}
    if "booking_id" in changes:
        _ensure_unique(cleaned["booking_id"], exclude=b)
    if not changes:
        return b
    b.answers = cleaned
    sync_columns(b)
    asked = b.stage == "assigned" and bool(changes.keys() & set(timing.WHEN))
    if asked:
        lead_answers.ask(b, lead_answers.Why.TIME_CHANGED)
    _touch(b, actor, sorted(changes))
    _save(b)
    from .submissions import recalc_booking  # a Calculation of its inspection may use them

    recalc_booking(b)
    # the timeline says he was asked again; never sent with the event
    activity.log(b, actor, "edited", {**changes, **({"asked_again": True} if asked else {})})
    events.emit("booking.updated", booking=str(b.id), booking_id=b.booking_id, changes=changes,
                by=actor.pk)
    return b


def _lock(b: Booking) -> Booking:
    return Booking.objects.select_for_update().get(pk=b.pk)


def _changed(actor: Any, b: Booking, changes: dict[str, Any], kind: str = "changed",
             noted: dict[str, Any] | None = None) -> None:
    """[noted]: kept on the timeline row only, never sent with the event (a deny's reason)."""
    _touch(b, actor, sorted(changes))
    _save(b)
    from .submissions import recalc_booking  # a Calculation of its inspection may use them

    recalc_booking(b)
    activity.log(b, actor, kind, {**changes, **(noted or {})})
    events.emit("booking.updated", booking=str(b.id), booking_id=b.booking_id, changes=changes,
                by=actor.pk)


@transaction.atomic
def assign(actor: Any, b: Booking, expert_id: Any) -> Booking:
    b = _lock(b)
    expert = User.objects.filter(pk=expert_id, role=Role.EXPERT, is_active=True).first()
    if expert is None:
        raise fail("INVALID_EXPERT", "Choose an active expert.")
    if b.stage == "assigned" and b.assigned_expert_id == expert.id:
        return b                    # a double click: no second "New lead", no new timeline row
    if b.stage == "in_progress":
        raise fail("ALREADY_STARTED", "The expert has started; force-release the booking first.",
                   409)
    if not can_transition(b.stage, "assigned"):
        raise fail("INVALID_STAGE", f"A {b.stage} booking cannot be assigned.", 409)
    changes = {"stage": [b.stage, "assigned"], "assigned_expert": [b.assigned_expert_id, expert.id]}
    b.stage, b.assigned_expert = "assigned", expert
    b.answers = {**b.answers, "assigned_expert": expert.id}
    lead_answers.ask(b, lead_answers.Why.NEW)
    _changed(actor, b, changes)
    events.emit("booking.assigned", booking=str(b.id), booking_id=b.booking_id, expert=expert.id)
    return b


@transaction.atomic
def reschedule(actor: Any, b: Booking, date_: Any, time_: Any, reason: Any) -> Booking:
    b = _lock(b)
    if b.stage not in ("draft", "assigned"):
        raise fail("INVALID_STAGE", f"A {b.stage} booking cannot be rescheduled.", 409)
    if not isinstance(reason, str) or not active_item("reschedule_reason", reason):
        raise fail("INVALID_REASON", "Choose a reschedule reason from the list.")
    try:
        d = clean_answer(Field(type="date", config={}), date_)
        t = clean_answer(Field(type="time", config={}), time_)
    except AnswerError as e:
        raise fail("INVALID_SCHEDULE", str(e)) from e
    RescheduleLog.objects.create(booking=b, old_date=b.answers["inspection_date"],
                                 old_time=b.answers["inspection_time"], new_date=d, new_time=t,
                                 reason=reason, by=actor)
    changes = {"inspection_date": [b.answers["inspection_date"], d],
               "inspection_time": [b.answers["inspection_time"], t]}
    b.answers = {**b.answers, "inspection_date": d, "inspection_time": t}
    sync_columns(b)
    asked = b.stage == "assigned"
    if asked:
        lead_answers.ask(b, lead_answers.Why.TIME_CHANGED)
    _changed(actor, b, changes, noted={"asked_again": True} if asked else None)
    return b


@transaction.atomic
def cancel(actor: Any, b: Booking, reason: Any) -> Booking:
    b = _lock(b)
    if not isinstance(reason, str) or not active_item("cancel_reason", reason):
        raise fail("INVALID_REASON", "Choose a cancel reason from the list.")
    if not can_transition(b.stage, "cancelled"):
        raise fail("INVALID_STAGE", f"A {b.stage} booking cannot be cancelled.", 409)
    changes = {"stage": [b.stage, "cancelled"]}
    b.stage, b.cancel_reason, b.cancelled_at = "cancelled", reason, timezone.now()
    _changed(actor, b, changes)
    return b


@transaction.atomic
def force_release(actor: Any, b: Booking) -> Booking:
    b = _lock(b)
    if b.stage != "in_progress":
        raise fail("NOT_STARTED", "Only a started booking can be force-released.", 409)
    b.stage, b.started_at, b.late_minutes = "assigned", None, None
    b.arrived_at = b.began_at = None
    b.late_reviewed_by = b.late_reviewed_at = None     # the next start is judged afresh
    b.released_by, b.released_at, b.released_draft_expected = actor, timezone.now(), True
    # the expert's draft is closed: a new start opens a new one; the old one may still arrive
    # (a take-over ends with it: beta #19)
    Inspection.objects.filter(booking=b, expert_id=b.assigned_expert_id, status="draft").update(
        status="released", taken_over_by=None, taken_over_at=None)
    from . import review

    review.clear(actor, b)               # the Review was about this expert: start again (owner)
    audit.record(actor, "booking.force_release", "booking", b.id,
                 f"Force-released {b.booking_id} from expert {b.assigned_expert_id}")
    _changed(actor, b, {"stage": ["in_progress", "assigned"]})
    return b


@transaction.atomic
def review_timing(actor: Any, b: Booking, flag: Any) -> Booking:
    """Mark one flag ("late" or "quick") as looked at; the other stays open."""
    if flag not in ("late", "quick"):
        raise fail("INVALID_FLAG", "Say which flag: late or quick.")
    b = _lock(b)
    setattr(b, f"{flag}_reviewed_by", actor)
    setattr(b, f"{flag}_reviewed_at", timezone.now())
    b.save(update_fields=[f"{flag}_reviewed_by", f"{flag}_reviewed_at"])
    activity.log(b, actor, f"{flag}_reviewed")
    return b


@transaction.atomic
def correct_start(actor: Any, b: Booking, when: datetime | None, reason: Any) -> Booking:
    """Ops set when the inspection really began (an early or forgotten "Start inspection").
    Between check-in and the wrap-up; the reason goes into the booking's history."""
    from . import timing

    reason = reason.strip() if isinstance(reason, str) else ""
    if not reason:
        raise fail("REASON_REQUIRED", "Say why the start time is being corrected.")
    if when is None:
        raise fail("INVALID", "Give the start time as a date and time.")
    b = _lock(b)
    if b.began_at is None:
        raise fail("NOT_STARTED", "The inspection hasn't started yet.", 409)
    if (b.arrived_at and when < b.arrived_at) or when > (b.ended_at or timezone.now()):
        raise fail("OUT_OF_RANGE", "The start must be after the check-in and before the "
                   "wrap-up was sent.")
    old = b.began_at
    b.began_at = when
    timing.stamp_duration(b)
    b.quick_reviewed_by = b.quick_reviewed_at = None    # judged afresh on the corrected time
    b.save(update_fields=["began_at", "duration_minutes", "quick_reviewed_by",
                          "quick_reviewed_at"])
    activity.log(b, actor, "start_corrected",
                 {"began_at": [old.isoformat(), when.isoformat()], "reason": reason[:200]})
    audit.record(actor, "booking.start_corrected", "booking", b.id,
                 f"Corrected {b.booking_id}'s start {timezone.localtime(old):%H:%M} -> "
                 f"{timezone.localtime(when):%H:%M}: {reason[:200]}")
    return b


@transaction.atomic
def clear_alert(actor: Any, b: Booking, code: Any) -> Booking:
    b = _lock(b)
    kept = [a for a in b.alerts if a.get("code") != code]
    if len(kept) == len(b.alerts):
        raise fail("NO_ALERT", "This booking has no such alert.", 409)
    b.alerts = kept
    b.save(update_fields=["alerts"])
    activity.log(b, actor, "alert_cleared", {"alert": [code, None]})
    return b


@transaction.atomic
def change_type(actor: Any, b: Booking, inspection_type: Any) -> Booking:
    b = _lock(b)
    if b.started_at is not None or b.stage not in ("draft", "assigned"):
        raise fail("TYPE_LOCKED", "The inspection type is locked once the booking has started.",
                   409)
    if not isinstance(inspection_type, str) or not active_inspection_type(inspection_type):
        raise fail("INVALID_TYPE", "Choose an inspection type from the list.")
    changes = {"inspection_type": [b.inspection_type, inspection_type]}
    b.answers = {**b.answers, "inspection_type": inspection_type}
    sync_columns(b)
    _changed(actor, b, changes)
    return b


@transaction.atomic
def delete(actor: Any, b: Booking) -> None:
    """Admin may delete any booking; anyone else only a draft that nobody has worked on. Its
    files (originals, previews, copies, the PDF, ZIPs) go from storage once it is gone (H-02)."""
    from apps.media.models import MediaZip
    from apps.media.services import asset_keys
    from apps.media.tasks import delete_files
    from apps.reports.models import Report

    b = _lock(b)                                       # no assign can slip in meanwhile (F-121)
    if actor.role != Role.ADMIN and (b.stage != "draft" or b.inspections.exists()):
        raise fail("DELETE_NOT_ALLOWED", "Only an Admin can delete a booking that has been "
                   "assigned or worked on. Cancel it instead.", 403)
    keys = [k for a in b.media.all() for k in asset_keys(a)]
    keys += [k for k in Report.objects.filter(booking=b).values_list("key", flat=True) if k]
    keys += [k for k in MediaZip.objects.filter(booking=b).values_list("key", flat=True) if k]
    audit.record(actor, "booking.delete", "booking", b.id, f"Deleted booking {b.booking_id}")
    events.emit("booking.deleted", booking=str(b.id), booking_id=b.booking_id)
    activity.forget_values(b)
    b.delete()
    core_tasks.after_commit(lambda: delete_files.delay(keys))
