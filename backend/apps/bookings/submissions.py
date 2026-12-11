"""Start, submit and Ops edits of inspections, including the offline conflict rules."""
import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any, NoReturn

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.core import events, log
from apps.core import tasks as core_tasks
from apps.core.concurrency import check_row_version
from apps.core.errors import CodedError, fail
from apps.forms.access import STAGES, levels_by_stage, levels_for
from apps.forms.models import PARTS, Field, Form, FormType, FormVersion, VersionStatus
from apps.forms.rules import calc_values, settings_facts, validate_answers
from apps.forms.serializers import VersionTreeSerializer
from apps.scoring import service as scoring

from . import activity, checkin, timing
from .changes import stamp
from .models import Booking, Inspection

if TYPE_CHECKING:
    from apps.forms.lookup import Here
from .services import (
    _changed,
    _lock,
    active_inspection_type,
    booking_form_version,
    sync_columns,
    today,
)


def latest_published(form) -> FormVersion | None:
    return form.versions.filter(status=VersionStatus.PUBLISHED).order_by("-number").first()


def inspection_version(inspection_type: str) -> FormVersion:
    form = Form.objects.filter(type=FormType.CUSTOM, is_active=True,
                               inspection_type=inspection_type).first()
    version = latest_published(form) if form else None
    if version is None:
        raise fail("NO_INSPECTION_FORM", f"No published inspection form for '{inspection_type}'.",
                   409)
    return version


def system_version(form_type: str) -> FormVersion | None:
    """The live version of the start or end form (None while it has not been published)."""
    form = Form.objects.filter(type=form_type).first()
    return latest_published(form) if form else None


def versions_to_pin(version: FormVersion) -> dict:
    """The versions one inspection goes through: its custom form's, plus the live start / end
    forms when the custom version begins / ends with them."""
    return {"inspection": version,
            "start": system_version(FormType.START) if version.use_start else None,
            "end": system_version(FormType.END) if version.use_end else None}


def current_versions(booking: Booking) -> dict:
    """What a booking's file uploads and reports are measured against: the pinned versions of its
    latest inspection, or, before anyone started, what a new inspection would pin."""
    insp = booking.inspections.select_related("form_version", "start_version",
                                              "end_version").order_by("-created_at").first()
    return insp.pinned() if insp else versions_to_pin(inspection_version(booking.inspection_type))




def own_filter(user) -> Q:
    """Bookings an expert may see: assigned to them, or where they still hold a draft."""
    return Q(assigned_expert_id=user.pk) | Q(inspections__expert_id=user.pk,
                                             inspections__status="draft")


# a job moved away stays deliverable for a week after its date, whatever its stage: work done
# offline still reaches Ops even if the other expert finished first or Ops cancelled it
MOVED_DAYS = 7


def deliver_filter(user) -> Q:
    """Bookings an expert may still send work for (check-in, answers, their own photos): their
    own, or one Ops moved away from them (the timeline says it was theirs), because they may
    have inspected it offline before they knew. What then happens is decided in _advance: back
    to them if the new expert has not started, else a conflict for Ops. Never used for lists."""
    recent = timezone.localdate() - timedelta(days=MOVED_DAYS)
    return own_filter(user) | Q(activity__changes__assigned_expert__0=user.pk,
                                inspection_date__gte=recent) | Q(
        # a draft Ops force-released may still arrive (then a conflict for Ops), as long as a job
        # moved away does
        inspections__expert_id=user.pk, inspections__status="released",
        inspection_date__gte=recent)


def form_for_role(version: FormVersion, role: str, stage: str) -> dict:
    """The version tree an expert fills in: hidden fields removed, each field tagged with the
    caller's access level."""
    levels = levels_for(version, role, stage)
    tree: dict = dict(VersionTreeSerializer(version).data)
    pages = []
    for page in tree["pages"]:
        sections = []
        for section in page["sections"]:
            fields = [{**f, "level": levels[f["key"]]} for f in section["fields"]
                      if levels.get(f["key"]) != "hidden"]
            if fields:
                sections.append({**section, "fields": fields})
        if sections:
            pages.append({**page, "sections": sections})
    tree = {**tree, "pages": pages}
    if role == "expert":
        tree.pop("rating_config", None)     # experts must not learn how ratings are computed
        tree.pop("key_checks", None)        # nor see the Key Checks Ops fill
    return tree


def check_shape(answers) -> None:
    """answers must be {"inspection": {...}, "start": {...}, "end": {...}} (every part optional)."""
    if not isinstance(answers, dict) or any(
            answers.get(k) is not None and not isinstance(answers[k], dict) for k in PARTS):
        raise fail("INVALID_ANSWERS",
                   "answers must look like {inspection: {...}, start: {...}, end: {...}}.")


def _alert(b: Booking, code: str, detail: str) -> None:
    b.alerts = [*b.alerts, {"code": code, "detail": detail, "at": timezone.now().isoformat()}]


def _released_draft_arrived(b: Booking) -> None:
    """A draft Ops force-released was sent after all: a conflict Ops settle (REQUIREMENTS:
    force-release). The booking keeps its expert and stage; no report until Ops choose."""
    b.conflict = "RELEASED_DRAFT_ARRIVED"
    _alert(b, "RELEASED_DRAFT_ARRIVED", "A force-released draft was submitted.")
    events.emit("alert.conflict", booking=str(b.id), booking_id=b.booking_id,
                code="RELEASED_DRAFT_ARRIVED")


# a phone's clock may be a few minutes off the server's (it is corrected at each sync)
CLOCK_ALLOWANCE = timedelta(minutes=10)


class _OldVersion(Exception):
    """The phone filled a version that was already replaced when the expert started."""


def _replaced_by(version: FormVersion):
    """When the next published version of the same form came out (None: it is the latest)."""
    return (FormVersion.objects.filter(form_id=version.form_id, status=VersionStatus.PUBLISHED,
                                       number__gt=version.number)
            .order_by("number").values_list("published_at", flat=True).first())


def _was_latest(version: FormVersion, at) -> bool:
    """Was [version] still the newest published version of its form at [at], give or take the
    clock allowance? Only "replaced before the start" counts: a phone can't hold a version that
    was not out yet, so a clock running behind never refuses it."""
    newer = _replaced_by(version)
    return newer is None or newer > at - CLOCK_ALLOWANCE


def _kept_notes(version: FormVersion) -> list[str]:
    """What Ops are told when work arrives on a version that is no longer the one a new start
    would get (each case is allowed, but rare enough to be looked at)."""
    notes = [] if version.form.is_active else ["the form was switched off since."]
    if _replaced_by(version) is not None:
        notes.append(f"version {version.number} kept: a newer one was published since.")
    return notes


def _named_version(raw, forms) -> FormVersion | None:
    """A published version of one of [forms] that the phone named (None when it named none)."""
    if raw is None:
        return None
    version = FormVersion.objects.filter(pk__in=[raw] if type(raw) is int else [], form__in=forms,
                                         status=VersionStatus.PUBLISHED).select_related("form")
    if not version:
        raise fail("INVALID_VERSION", "That form version is not one this lead can use.")
    return version[0]


def phone_pins(b: Booking, named: dict, at) -> tuple[dict, list[str]]:
    """The versions a start pins. The phone names those it pinned when the expert started (offline
    perhaps): each is kept if it was the latest published at that time, else _OldVersion. When it
    names none (older apps), the latest. Returns (pinned, notes for Ops: see _kept_notes)."""
    custom = Form.objects.filter(type=FormType.CUSTOM, inspection_type=b.inspection_type)
    phone = _named_version(named.get("inspection"), custom)
    if phone is None:
        return versions_to_pin(inspection_version(b.inspection_type)), []
    # a start / end version is looked at only when this version goes through that form
    start_v = (_named_version(named.get("start"), Form.objects.filter(type=FormType.START))
               if phone.use_start else None)
    end_v = (_named_version(named.get("end"), Form.objects.filter(type=FormType.END))
             if phone.use_end else None)
    if not all(_was_latest(v, at) for v in (phone, start_v, end_v) if v is not None):
        raise _OldVersion
    return {"inspection": phone,
            "start": (start_v or system_version(FormType.START)) if phone.use_start else None,
            "end": (end_v or system_version(FormType.END)) if phone.use_end else None}, \
        _kept_notes(phone)


def _before_too_old(at) -> bool:
    """Was the phone's start before its app version became too old? The minimum only rises once a
    build that meets it exists, so work started before that build was published was started on an
    allowed app."""
    # ponytail: the first qualifying build's upload time is a lower bound for when the minimum
    # rose (that moment is not recorded); record it if work started in between gets refused
    from apps.notify.models import AppRelease, min_app_version

    first = (AppRelease.objects.filter(version_code__gte=min_app_version())
             .order_by("created_at").values_list("created_at", flat=True).first())
    return first is not None and at < first


def _late_work(b: Booking, code: str, detail: str) -> None:
    """Ops are told about work that arrived late (alert on the booking, bell, push, webhook)."""
    _alert(b, code, detail)
    events.emit("alert.late_work", booking=str(b.id), booking_id=b.booking_id, code=code)


def start(actor, b: Booking, client_uuid, client_started_at, inspection_type, app_version,
          start_answers=None, versions=None, unverified_time: bool = False,
          late: int | None = None):
    """[versions]: what the phone pinned when the expert started ({inspection, start, end} ids).
    [unverified_time]: the phone's clock was not checked (set before anything is told of it)."""
    try:
        return _start(actor, b, client_uuid, client_started_at, inspection_type, app_version,
                      start_answers, versions or {}, unverified_time, late)
    except _OldVersion:
        _refuse_old(b)


def _refuse_old(b: Booking) -> NoReturn:
    with transaction.atomic():        # the refusal rolled the request back; the alert stays
        b = _lock(b)
        if "FORM_VERSION_REFUSED" not in [a["code"] for a in b.alerts]:    # retries: once
            _late_work(b, "FORM_VERSION_REFUSED",
                       "The expert filled a form version replaced before they started.")
            b.save(update_fields=["alerts"])
    raise fail("FORM_VERSION_OLD", "This lead was filled on a form that had already been "
               "replaced. Ops have been told.", 409) from None


@transaction.atomic
def _start(actor, b: Booking, client_uuid, client_started_at, inspection_type, app_version,
           start_answers, versions: dict, unverified_time: bool = False,
           late: int | None = None):
    b = _lock(b)
    existing = Inspection.objects.filter(client_start_uuid=client_uuid).first()
    if existing is not None:
        if existing.booking_id != b.id or existing.expert_id != actor.pk:
            raise fail("UUID_CONFLICT", "That request ID belongs to another request.", 409)
        return b, existing
    # the phone's clock is trusted only back to when the booking existed: nobody started it before
    at = max(client_started_at or timezone.now(), b.created_at - CLOCK_ALLOWANCE)
    from apps.notify.models import min_app_version

    too_old = app_version is not None and app_version < min_app_version()
    if too_old and not _before_too_old(at):
        raise fail("APP_TOO_OLD", "Update the app to start new leads.", 426)
    if b.assigned_expert_id != actor.pk:
        raise fail("NOT_ASSIGNED", "This lead is no longer assigned to you.", 409)
    from .lead_answers import must_accept

    if must_accept(b, actor, at):   # the phone sends the Accept first; only a lost one hits this
        raise fail("NOT_ACCEPTED", "Accept the lead before you check in.", 409)
    if b.stage == "in_progress":
        # the expert's phone lost its saved session (new device, cleared storage): hand back
        # their own open inspection so they can carry on instead of being locked out
        mine = Inspection.objects.filter(booking=b, expert=actor, status="draft").last()
        if mine is None:
            raise fail("ALREADY_STARTED", "This lead is already started.", 409)
        return b, mine
    if b.stage != "assigned":
        word = {"draft": "not assigned yet", "in_progress": "already started"}.get(b.stage, b.stage)
        raise fail("INVALID_STAGE", f"This lead is {word}, so it can't be started.", 409)
    changes = {"stage": ["assigned", "in_progress"]}
    if inspection_type is not None and inspection_type != b.inspection_type:
        # the expert physically started this type offline: it wins over Ops' later change
        if not isinstance(inspection_type, str) or not active_inspection_type(inspection_type):
            raise fail("INVALID_TYPE", "Unknown inspection type.")
        changes["inspection_type"] = [b.inspection_type, inspection_type]
        _alert(b, "TYPE_CHANGE_REJECTED",
               f"Type change to {b.inspection_type} rejected: expert started {inspection_type}")
        b.answers = {**b.answers, "inspection_type": inspection_type}
        sync_columns(b)
        b.save()                          # webhooks read the booking as it is now
        # after the type is the expert's: it goes to that type's integrations (F-239)
        events.emit("alert.type_change_rejected", booking=str(b.id), booking_id=b.booking_id)
    pinned, notes = phone_pins(b, versions, at)
    if notes:
        _late_work(b, "LATE_WORK", "Started offline; " + " ".join(notes))
    if too_old:
        _late_work(b, "LATE_WORK", f"Started on app version {app_version} before it had to be "
                   "updated.")
    checked_in: dict = {}
    if pinned["start"] is not None:
        # a job is only "in progress" once the check-in is done (nothing changes if it is not)
        check_shape({"start": start_answers})
        checked_in = _clean_all(b, {**pinned, "inspection": None, "end": None},
                                {"start": stamp_auto(pinned["start"], start_answers or {})},
                                late=late)["start"]
    b.stage, b.started_at = "in_progress", timezone.now()
    # checked in, not started: the inspection begins at the expert's "Start inspection" (begin)
    b.arrived_at = timing.moment(client_started_at, b.started_at, unverified_time,
                                 after=b.created_at - CLOCK_ALLOWANCE)
    b.began_at = b.ended_at = b.duration_minutes = None
    timing.stamp_late(b)
    insp = Inspection.objects.create(booking=b, expert=actor, form_version=pinned["inspection"],
                                     start_version=pinned["start"], end_version=pinned["end"],
                                     client_start_uuid=client_uuid,
                                     client_started_at=client_started_at,
                                     unverified_time=unverified_time, checkin_late_minutes=late,
                                     # checkin.completed waits for the check-in files until then
                                     checkin_due_at=(b.started_at + checkin.WAIT
                                                     if pinned["start"] is not None else None),
                                     checked_in_at=(b.arrived_at if pinned["start"] is not None
                                                    else None),
                                     # kept from now on: Ops see the arrival proof (F-241)
                                     answers={"start": checked_in} if checked_in else {})
    _changed(actor, b, changes)
    if unverified_time:
        mark_unverified_time(b, insp)
        b.unverified_time = True
    if insp.checkin_due_at is not None:
        from .tasks import checkin_check  # the worker decides; Start only queues it (~1 ms)

        insp_id = str(insp.id)
        core_tasks.after_commit(lambda: checkin_check.delay(insp_id, True))
    return b, insp


@transaction.atomic
def begin(actor, b: Booking, client_began_at, unverified_time: bool = False) -> Booking:
    """The expert tapped "Start inspection" (checked in -> in progress). Safe to repeat: the first
    tap that reaches the server counts. Sent at once, or when the phone is back online."""
    b = _lock(b)
    if b.began_at is not None:                      # a retry, or the wrap-up got here first
        return b
    if b.stage != "in_progress":
        raise fail("NOT_CHECKED_IN", "Check in first, then start the inspection.", 409)
    insp = Inspection.objects.filter(booking=b, expert=actor, status="draft").last()
    if insp is None or b.assigned_expert_id != actor.pk:
        raise fail("NOT_ASSIGNED", "This lead is no longer assigned to you.", 409)
    b.began_at = timing.moment(client_began_at, timezone.now(), unverified_time,
                               after=b.arrived_at)
    _changed(actor, b, {"began_at": [None, b.began_at.isoformat()]})
    if unverified_time:
        mark_unverified_time(b, insp)
        b.unverified_time = True
    events.emit("inspection.started", booking=str(b.id), inspection=str(insp.id))
    return b


def stamp_auto(version: FormVersion | None, answers: dict) -> dict:
    """Date and time fields set to 'automatic' that the phone did not fill in are stamped with
    the server's own time, so a missing or tampered value never leaves them empty."""
    if version is None:
        return answers
    now = timezone.localtime()
    stamp = {"date": now.date().isoformat(), "time": now.strftime("%H:%M"),
             "datetime": now.isoformat(timespec="seconds")}
    out = dict(answers)
    for f in Field.objects.filter(version=version, type__in=stamp):
        if f.config.get("auto") and not out.get(f.key):
            out[f.key] = stamp[f.type]
    return out


def _has_calcs(pinned: dict) -> bool:
    return Field.objects.filter(version__in=[v for v in pinned.values() if v is not None],
                                type="calc").exists()


def _clean_all(b: Booking, pinned: dict, answers: dict, kept: dict | None = None,
               calc_overrides: dict | None = None, allow_missing: bool = False,
               late: int | None = None, expert: int | None = None):
    """Validate each part against the version it was started on. A part with no version (its
    form is not used) holds no answers. [kept]: the answers stored before an Ops edit (see
    validate_answers). [calc_overrides]: Ops' Calculation overwrites by part. With
    Calculations, a second pass works them out again from every part's cleaned answers (a
    Calculation may read another part's). [late]: how late the phone saw the check-in
    (timing.late_minutes; rules read it with settings.*, beta #13). [expert]: whose inspection
    (default the assigned expert), for Lookup questions. Returns (cleaned by part, errors)."""
    from apps.forms import lookup

    raw = {part: answers.get(part) or {} for part in PARTS}
    here = lookup.Here(expert if expert is not None else b.assigned_expert_id,
                       lookup.when(raw["start"].get("checkin_time")) or timezone.now(),
                       booking=str(b.id))
    facts = {"settings": settings_facts(), "timing": {"late_minutes": late}}
    unused = [part for part, v in pinned.items() if v is None and raw[part]]
    if unused:
        raise fail("INVALID_ANSWERS", "This inspection does not use that form.",
                   errors={k: "NOT_USED" for part in unused for k in raw[part]})
    cleaned: dict[str, dict] = {}
    for _pass in range(2 if _has_calcs(pinned) else 1):
        cleaned, errors, messages = _clean_parts(b, pinned, raw, cleaned, kept,
                                                 calc_overrides or {}, facts, here)
    from apps.media.services import reference_errors

    errors = {**errors, **reference_errors(
        b, [(pinned[p], cleaned[p]) for p in PARTS if pinned[p] is not None])}
    if allow_missing:          # a half-done inspection: gaps are fine, wrong values are not
        errors = {k: v for k, v in errors.items() if v != "required"}
    if errors:
        raise fail("INVALID_ANSWERS", "Some answers are invalid.", errors=errors,
                   messages={k: messages.get(k, v) for k, v in errors.items()})
    return cleaned


def _clean_parts(b: Booking, pinned: dict, raw: dict, before: dict, kept: dict | None,
                 calc_overrides: dict, facts: dict, here: Any) -> tuple[dict, dict, dict]:
    """One pass of _clean_all. Other parts are read as cleaned in this pass, else as cleaned in
    the pass [before], else as sent."""
    cleaned: dict[str, dict] = {}
    errors: dict = {}
    messages: dict = {}
    for part in PARTS:
        version = pinned[part]
        if version is None:
            cleaned[part] = {}
            continue
        context = {"booking": b.answers, **facts,
                   **{p: cleaned.get(p) or before.get(p) or raw[p] for p in PARTS}}
        cleaned[part], e = validate_answers(version, {**context, part: raw[part]}, today(),
                                            kept=None if kept is None else kept.get(part) or {},
                                            messages=messages,
                                            calc_overrides=calc_overrides.get(part),
                                            here=here)
        errors = {**errors, **e}
    return cleaned, errors, messages


def _listed(version: FormVersion | None, key: str, here: "Here",
            role: str | None = None) -> list[dict]:
    """What the Lookup question [key] of [version] lists for [here] (docs/plan-lookup-field.md);
    the current answer always listed. For someone filling it in ([role]): their own entries only,
    and for an expert never an answer hidden from experts, even one hidden after the Lookup was
    published."""
    from apps.forms import lookup

    f = Field.objects.filter(version=version, key=key, type="lookup").first() if version else None
    if f is None:
        raise fail("NOT_FOUND", "This form has no Lookup question with that key.", 404)
    if role == Role.EXPERT:
        hidden = set(lookup.hidden_refs(f.config, version, key))
        f.config = {**f.config, **{k: [r for r in f.config.get(k) or [] if r not in hidden]
                                   for k in ("show", "copy")}}     # this list only, never saved
    held = here.answers.get(key)
    return lookup.options(f, here, held.get("id") if isinstance(held, dict) else None,
                          own=role is not None)


def _checkin_time(insp: Inspection | None) -> Any:
    """The check-in time an inspection's Lookups are built at (as the phone builds them)."""
    return ((insp.answers or {}).get("start") or {}).get("checkin_time") if insp else None


def lookup_options(insp: Inspection, part: str, key: str) -> list[dict]:
    """What a Lookup question of this inspection's [part] lists, built for its expert and
    check-in time as the phone built it, so Ops editing see the expert's list."""
    from apps.forms import lookup

    here = lookup.Here(insp.expert_id, lookup.when(_checkin_time(insp)) or timezone.now(),
                       booking=str(insp.booking_id),
                       answers=(insp.answers or {}).get(part) or {})
    return _listed(insp.pinned().get(part), key, here)


def lookup_for_filler(user: User, booking: Booking, ask: Any) -> list[dict]:
    """What a Lookup question of [booking]'s check-in, inspection or wrap-up lists for the person
    filling it in on the web ([ask]: {"part", "key", "answers": that part's answers so far}),
    before the inspection may exist (Web High 2, 2026-12-11). Built for them at the check-in time
    (the one given, else their inspection's, else now), from their own entries only, as the phone
    builds it from its own jobs; a question hidden from them is not found."""
    from apps.forms import lookup

    if not isinstance(ask, dict) or ask.get("part") not in PARTS \
            or not isinstance(ask.get("key"), str) or not isinstance(ask.get("answers"), dict):
        raise fail("INVALID", "Send the part of the form, the question and the answers so far.")
    part, key, answers = ask["part"], ask["key"], ask["answers"]
    version = current_versions(booking).get(part)
    if version is None or levels_for(version, user.role, "in_progress").get(key, "hidden") \
            == "hidden":
        raise fail("NOT_FOUND", "This form has no Lookup question with that key.", 404)
    raw = answers.get("checkin_time")
    at = lookup.when(raw) if raw is not None else lookup.when(_checkin_time(
        booking.inspections.filter(expert_id=user.pk).order_by("-created_at").first()))
    if raw is not None and at is None:
        raise fail("INVALID", "The check-in time is not a date and time.")
    here = lookup.Here(user.pk, at or timezone.now(), booking=str(booking.pk), answers=answers)
    return _listed(version, key, here, role=user.role)


def recalc(insp: Inspection) -> bool:
    """Work the inspection's Calculations out again from what is stored (the booking's answers
    changed). Saves and returns True when a value moved."""
    pinned = insp.pinned()
    overrides = (insp.overrides or {}).get("calc") or {}
    new = {p: dict(insp.answers.get(p) or {}) for p in PARTS}
    for _pass in range(2):
        for part in PARTS:
            if pinned[part] is None:
                continue
            values = calc_values(pinned[part], {"booking": insp.booking.answers, **new},
                                 today(), overrides.get(part))
            for k, v in values.items():
                if v is None:
                    new[part].pop(k, None)
                else:
                    new[part][k] = v
    if new == {p: insp.answers.get(p) or {} for p in PARTS}:
        return False
    insp.answers = new
    stamp(insp, None, ["calc"], edited=False)          # the system's change: open screens see it
    insp.save(update_fields=["answers", "row_version", "last_change"])
    return True


def recalc_booking(b: Booking) -> None:
    """The booking's answers changed: its inspections' and its Review's Calculations may use
    them."""
    from . import review

    for insp in b.inspections.exclude(status="superseded"):
        if _has_calcs(insp.pinned()) and recalc(insp):
            events.emit("inspection.updated", booking=str(b.id), inspection=str(insp.id),
                        keys=["calc"])
    review.recalc(b)


def _locked_keys(role: str, stage: str, pinned: dict, answers: dict, old: dict) -> list[str]:
    """Keys the role may not change at this stage (unknown keys are left to validation)."""
    locked: list[str] = []
    for key, v in pinned.items():
        if v is None:
            continue
        levels = levels_for(v, role, stage)
        # hidden: always refused (no value oracle); view-only: refused only if it changes
        locked += [k for k, val in (answers.get(key) or {}).items()
                   if k in levels and (levels[k] == "hidden" or (
                       levels[k] != "edit" and val != (old.get(key) or {}).get(k)))]
    return sorted(locked)


def mark_unverified_time(b: Booking, insp: Inspection) -> None:
    """The phone says its clock was not checked when it stamped this work: once true, it stays
    true, for the inspection and its booking (F-222)."""
    Inspection.objects.filter(pk=insp.pk).update(unverified_time=True)
    Booking.objects.filter(pk=b.pk).update(unverified_time=True)


def submit(actor, b: Booking, submission_uuid, answers: dict, form_version_id=None,
           client_submitted_at=None, unverified_time: bool = False):
    """[client_submitted_at]: when the expert sent the wrap-up, on the phone's clock."""
    try:
        return _submit(actor, b, submission_uuid, answers, form_version_id, client_submitted_at,
                       unverified_time)
    except _OldVersion:
        _refuse_old(b)
    except CodedError as e:                  # error codes only, never the answers
        log.event("submission.rejected", level=logging.WARNING, user=actor, booking=str(b.id),
                  booking_id=b.booking_id, code=e.code,
                  errors=sorted(set((e.payload.get("errors") or {}).values())))
        raise


@transaction.atomic
def _submit(actor, b: Booking, submission_uuid, answers: dict, form_version_id,
            client_submitted_at=None, unverified_time: bool = False):
    check_shape(answers)
    b = _lock(b)
    done = Inspection.objects.filter(client_submission_uuid=submission_uuid).first()
    if done is not None:
        if done.booking_id != b.id or done.expert_id != actor.pk:
            raise fail("UUID_CONFLICT", "That request ID belongs to another request.", 409)
        return b, done
    # their open draft; else the one Ops force-released while they worked (it still counts),
    # but never once they sent work here: a new request id for work already sent (a reinstalled
    # app, or a released draft after a restart that counted) is never a second inspection (H-05)
    insp = b.inspections.filter(expert=actor, status="draft").first()
    if insp is not None and insp.taken_over_at is not None:      # the phone shows it done by Ops
        # not ALREADY_SUBMITTED: the phone keeps this submit and sends it again after a Give back
        raise fail("TAKEN_OVER",
                   "Ops took this inspection over; it is sent again if they give it back.", 409)
    if insp is None and b.inspections.filter(expert=actor,
                                             status__in=("submitted", "superseded")).exists():
        raise fail("ALREADY_SUBMITTED", "Already submitted; Ops can edit it.", 409)
    if insp is None:
        insp = (b.inspections.filter(expert=actor, status="released")
                .order_by("-created_at").first())
    if insp is None:
        # an offline start that never reached us: the phone names its pinned version, but it must
        # belong to a form that handles this booking's type (no shopping for another type's form)
        version = FormVersion.objects.filter(
            pk=form_version_id, status=VersionStatus.PUBLISHED, form__type=FormType.CUSTOM,
            form__inspection_type=b.inspection_type).select_related("form").first() \
            if form_version_id else None
        if version is None:
            raise fail("NOT_STARTED", "Start the inspection first.", 409)
        # it must have been the latest at some moment since the booking existed (start unknown)
        replaced = _replaced_by(version)
        if replaced is not None and replaced <= b.created_at - CLOCK_ALLOWANCE:
            raise _OldVersion
        notes = _kept_notes(version)          # e.g. the form was switched off since (R-35)
        if notes:
            _late_work(b, "LATE_WORK", "Submitted without its start; " + " ".join(notes))
        pinned = versions_to_pin(version)
        insp = Inspection.objects.create(booking=b, expert=actor, form_version=version,
                                         start_version=pinned["start"],
                                         end_version=pinned["end"])
    pinned = insp.pinned()
    locked = _locked_keys(actor.role, "in_progress", pinned, answers, {})
    if locked:
        raise fail("FIELD_ACCESS", "You cannot change these fields.", 403, keys=locked)
    # a submit without the check-in keeps the one sent at start
    if "start" not in answers:
        answers = {**answers, "start": (insp.answers or {}).get("start")}
    answers = {p: stamp_auto(pinned[p], answers.get(p) or {}) for p in PARTS}
    # kept: what is already stored stays as it was (a Lookup's pick is never re-checked)
    insp.answers = _clean_all(b, pinned, answers, kept=insp.answers,
                              calc_overrides=(insp.overrides or {}).get("calc"),
                              late=insp.checkin_late_minutes, expert=insp.expert_id)
    insp.client_submission_uuid = submission_uuid
    return _finish(actor, b, insp, client_submitted_at, unverified_time)


def _finish(actor, b: Booking, insp: Inspection, client_submitted_at=None,
            unverified_time: bool = False):
    """The end of every submit: the expert's, or Ops completing it for them ([actor] is then the
    expert, whose work it is)."""
    insp.status, insp.submitted_at = "submitted", timezone.now()
    insp.progress_at = None
    # inspection.submitted waits for the inspection's files, at most checkin.WAIT (owner,
    # 2026-12-10): an offline phone sends them all at Submit, and the Slack card's car photo and
    # rockwell's report cover need them checked
    insp.submitted_due_at, insp.submitted_sent_at = insp.submitted_at + checkin.WAIT, None
    insp.save()
    scoring.recompute(insp)
    _advance(actor, b, insp, client_submitted_at, unverified_time)
    from .tasks import submitted_check  # the worker decides, as for the check-in

    insp_id = str(insp.id)
    core_tasks.after_commit(lambda: submitted_check.delay(insp_id))
    from apps.media.services import check_completion

    check_completion(b.id)       # nothing left to wait for -> Completed right away
    b.refresh_from_db()
    from . import review

    review.recalc(b)             # opened at check-in: it now reads the sent inspection
    return b, insp


@transaction.atomic
def save_progress(actor, b: Booking, answers: dict) -> Inspection | None:
    """The expert's inspection answers before submit (a progress copy: timed, or sent by
    Discard), so Ops can see a half-done inspection (beta #19). Replaces the copy before; a
    submit replaces it. Only the inspection pages; gaps allowed. None when there is no open draft
    (already sent, or completed by Ops): nothing to keep."""
    check_shape(answers)
    b = _lock(b)
    insp = b.inspections.select_for_update().filter(expert=actor, status="draft",
                                                    taken_over_at__isnull=True).first()
    if insp is None:                  # none open, or Ops took it over
        return None
    pinned = insp.pinned()
    sent = {"inspection": answers.get("inspection") or {}}
    locked = _locked_keys(actor.role, "in_progress", pinned, sent, {})
    if locked:
        raise fail("FIELD_ACCESS", "You cannot change these fields.", 403, keys=locked)
    merged = {**(insp.answers or {}),
              "inspection": stamp_auto(pinned["inspection"], sent["inspection"])}
    insp.answers = _clean_all(b, pinned, merged, kept=insp.answers,
                              calc_overrides=(insp.overrides or {}).get("calc"),
                              allow_missing=True, late=insp.checkin_late_minutes,
                              expert=insp.expert_id)
    insp.progress_at = timezone.now()
    insp.row_version += 1             # an Ops edit opened before this copy must reload
    insp.save(update_fields=["answers", "progress_at", "row_version"])
    log.event("inspection.progress_saved", user=actor, booking=str(b.id), inspection=str(insp.id))
    from . import review

    review.recalc(b)                  # the Review reads the draft until one is sent
    return insp


def _half_done(actor, b: Booking) -> Inspection:
    """The assigned expert's open draft, for Ops with edit rights on every inspection."""
    from apps.accounts.permissions import scope_for

    if scope_for(actor, "submissions.edit") != "all":       # "own": only their own inspections
        raise fail("FORBIDDEN", "Only Ops can take over an inspection from the expert.", 403)
    insp = None
    if b.stage == "in_progress":
        insp = b.inspections.select_for_update().filter(expert_id=b.assigned_expert_id,
                                                        status="draft").first()
    if insp is None:
        raise fail("NOT_IN_PROGRESS",
                   "Only an inspection in progress can be taken over or completed.", 409)
    return insp


@transaction.atomic
def take_over(actor, b: Booking) -> Booking:
    """Ops take a half-done inspection over (beta #19, owner review): from now on its progress
    copies and submit from the phone are refused, and Ops may fill it in and complete it. Done
    once: a second take-over changes nothing."""
    b = _lock(b)
    insp = _half_done(actor, b)
    if insp.taken_over_at is None:
        insp.taken_over_by, insp.taken_over_at = actor, timezone.now()
        insp.row_version += 1
        insp.save(update_fields=["taken_over_by", "taken_over_at", "row_version"])
        activity.log(b, actor, "taken_over", {})
        log.event("inspection.taken_over", user=actor, booking=str(b.id), inspection=str(insp.id))
    return b


@transaction.atomic
def give_back(actor, b: Booking) -> Booking:
    """Undo a take-over (one by mistake): the expert's phone may send the inspection again, and
    its next copy or submit replaces what Ops changed meanwhile."""
    b = _lock(b)
    insp = _half_done(actor, b)
    if insp.taken_over_at is not None:
        insp.taken_over_by = insp.taken_over_at = None
        insp.row_version += 1
        insp.save(update_fields=["taken_over_by", "taken_over_at", "row_version"])
        activity.log(b, actor, "given_back", {})
        log.event("inspection.given_back", user=actor, booking=str(b.id), inspection=str(insp.id))
    return b


@transaction.atomic
def complete_progress(actor, b: Booking) -> Booking:
    """Ops finish a half-done inspection they took over, from its progress copy and their own
    fills (beta #19): every required answer must be there. The expert's phone then shows it
    completed by Ops."""
    b = _lock(b)
    insp = _half_done(actor, b)
    if insp.taken_over_at is None:
        raise fail("NOT_TAKEN_OVER", "Take the inspection over from the expert first.", 409)
    pinned = insp.pinned()
    answers = {p: stamp_auto(pinned[p], (insp.answers or {}).get(p) or {}) for p in PARTS}
    insp.answers = _clean_all(b, pinned, answers, kept=insp.answers,
                              calc_overrides=(insp.overrides or {}).get("calc"),
                              late=insp.checkin_late_minutes, expert=insp.expert_id)
    activity.log(b, actor, "completed_by_ops", {})
    log.event("inspection.completed_by_ops", user=actor, booking=str(b.id), inspection=str(insp.id))
    # the expert's work, ended when their last copy arrived
    b, _ = _finish(insp.expert, b, insp, insp.progress_at)
    return b


def _advance(actor, b: Booking, insp: Inspection, client_submitted_at=None,
             unverified_time: bool = False) -> None:
    changes: dict = {}
    if b.stage == "cancelled":                  # kept, with an alert: Ops decide (beta #11)
        _alert(b, "SUBMITTED_AFTER_CANCEL", "The expert sent the inspection after this booking was "
                                            "cancelled.")
    elif b.assigned_expert_id != actor.pk:            # reassigned while the expert worked offline
        other = b.assigned_expert_id
        other_started = b.inspections.filter(expert_id=other,
                                             status__in=("draft", "submitted")).exists()
        if other_started:                             # two real inspections: Ops choose one
            b.conflict = "TWO_EXPERTS"
            _alert(b, "CONFLICT_TWO_EXPERTS", "Two experts inspected this booking.")
            events.emit("alert.conflict", booking=str(b.id), booking_id=b.booking_id,
                        code="CONFLICT_TWO_EXPERTS")
        elif b.released_draft_expected:   # Ops threw this draft away: they decide, the job stays
            _released_draft_arrived(b)
        else:                                         # the new expert never began: back to this one
            b.withdrawn_expert_id = other
            b.set_expert(actor)
            changes = {"stage": [b.stage, "submitted"], "assigned_expert": [other, actor.pk]}
            b.stage = "submitted"
    elif b.stage in ("in_progress", "assigned"):
        if b.stage == "assigned" and b.released_draft_expected:
            _released_draft_arrived(b)
        b.released_draft_expected = False
        changes = {"stage": [b.stage, "submitted"]}
        b.stage = "submitted"
        if b.began_at is None:        # no "Start inspection" reached us: it began at check-in
            b.began_at = b.arrived_at
        b.ended_at = timing.moment(client_submitted_at, insp.submitted_at or timezone.now(),
                                   unverified_time or insp.unverified_time, after=b.began_at)
        timing.stamp_duration(b)
    _changed(actor, b, changes or {"inspection": [None, str(insp.id)]})


def _check_files(actor, b: Booking, pinned, old: dict, new: dict, changed) -> bool:
    """Photo, video and file answers in an Ops edit: nobody removes a file (Ops replace it on the
    Media tab), and a file is added only under the same rules as on the Media tab, and only one
    the editor uploaded themselves, arrived whole. True when one was added."""
    from apps.media.models import KINDS, MediaAsset
    from apps.media.services import check_ops_upload

    def ids(v):
        return {v} if isinstance(v, str) else set(v or [])

    dropped, any_added = [], False
    for part, k in changed:
        version = pinned.get(part)
        f = version and Field.objects.filter(version=version, key=k, type__in=KINDS).first()
        if not f:
            continue
        before, after = ids((old.get(part) or {}).get(k)), ids(new[part].get(k))
        if not before <= after:
            dropped.append(f"{part}.{k}")
            continue
        added = after - before
        if added:
            any_added = True
            check_ops_upload(b, f, actor)
            if b.conflict:
                raise fail("CONFLICT_OPEN", "Choose which inspection counts first.", 409)
            own = MediaAsset.objects.filter(booking=b, field_key=k, uploaded_by=actor,
                                            replaced_at__isnull=True, pk__in=added)
            if own.exclude(status="failed").count() != len(added):
                raise fail("UNKNOWN_MEDIA", "Add only files you uploaded to this field.")
            if own.filter(status="pending").exists():
                raise fail("UPLOAD_NOT_FINISHED", "The file is still uploading.", 409)
    if dropped:
        raise fail("FILE_REMOVAL_NOT_ALLOWED", "Files cannot be removed. Replace them on the "
                   "Media tab instead.", 403, keys=dropped)
    return any_added


@transaction.atomic
def edit_inspection(actor, insp: Inspection, answers: dict, row_version: int) -> Inspection:
    check_shape(answers)
    insp = Inspection.objects.select_for_update().get(pk=insp.pk)
    check_row_version(insp, row_version, "STALE_INSPECTION",
                      "Someone changed this inspection since you opened it.", who=True)
    b = insp.booking
    if insp.status == "draft" and insp.taken_over_at is None:     # the expert may still be on it
        raise fail("NOT_TAKEN_OVER", "Take the inspection over from the expert first.", 409)
    pinned = insp.pinned()
    locked = _locked_keys(actor.role, b.stage, pinned, answers, insp.answers)
    if locked:
        raise fail("FIELD_ACCESS", "You cannot change these fields at this stage.",
                   403, keys=locked)
    merged = {k: {**(insp.answers.get(k) or {}), **(answers.get(k) or {})} for k in PARTS}
    new = _clean_all(b, pinned, merged, kept=insp.answers,
                     calc_overrides=(insp.overrides or {}).get("calc"),
                     allow_missing=insp.status == "draft",   # filling a half-done one (beta #19)
                     late=insp.checkin_late_minutes, expert=insp.expert_id)
    changed = [(part, k) for part in PARTS
               for k in sorted(set(new[part]) | set(insp.answers.get(part) or {}))
               if new[part].get(k) != (insp.answers.get(part) or {}).get(k)]
    added = _check_files(actor, b, pinned, insp.answers, new, changed)
    keys = sorted(k for _, k in changed)
    if keys:
        before = insp.answers
        insp.answers = new
        stamp(insp, actor, keys)
        insp.save()
        scoring.recompute(insp)
        activity.log(b, actor, "inspection_edited",
                     {f"{p}.{k}": [(before.get(p) or {}).get(k), new[p].get(k)]
                      for p, k in changed}, inspection=insp)
        events.emit("inspection.updated", booking=str(b.id), inspection=str(insp.id), keys=keys)
        from . import review

        review.recalc(b)                 # the Review may read these answers
        if added:
            from apps.media.models import MediaZip
            from apps.media.services import check_completion, drop_zips

            drop_zips(MediaZip.objects.filter(booking=b))      # cached ZIPs no longer match
            core_tasks.after_commit(lambda: check_completion(b.id))   # it waits for this file too
    return insp


BOOKING_SEARCH = {"booking_id": "booking_id", "customer_name": "customer_name",
                  "car_make_model": "car_make_model", "customer_phone": "customer_phone"}


def searchable_stages(role: str) -> dict[str, list[str]]:
    """{column: stages} where the role may see that booking field. A search only matches a column
    on bookings at those stages, so it can never confirm a value the role may not see. Only the
    booking's own fields: no inspection answer is searched (owner, 2026-12-08)."""
    if role == "admin":
        return {c: list(STAGES) for c in BOOKING_SEARCH}
    try:
        booking_version = booking_form_version()
    except CodedError:                  # no booking form yet means no bookings either
        return {}
    by_stage = levels_by_stage(booking_version, role)
    return {c: [s for s in STAGES if by_stage[s].get(key, "hidden") != "hidden"]  # fail closed
            for c, key in BOOKING_SEARCH.items()}


def _calc_overrides(actor, insp: Inspection, sent: Any) -> dict:
    """Ops' Calculation overwrites, {part: {key: number or None (back to calculated)}}. Typing
    over one is editing an answer: it needs that permission and edit access to the question;
    only Calculations that allow it; a number with at most the question's decimals."""
    from apps.accounts.permissions import scope_for
    from apps.forms.fieldtypes import AnswerError, clean_answer

    if not isinstance(sent, dict) or not all(isinstance(v, dict) for v in sent.values()):
        raise fail("INVALID_OVERRIDES", "calc must be {part: {key: number or null}}.")
    if scope_for(actor, "submissions.edit") is None:
        raise fail("FORBIDDEN", "Typing over a Calculation needs permission to edit submissions.",
                   403)
    pinned = insp.pinned()
    out: dict = {}
    for part, values in sent.items():
        version = pinned.get(part)
        fields = {f.key: f for f in Field.objects.filter(version=version, type="calc")} \
            if version is not None else {}
        levels = levels_for(version, actor.role, insp.booking.stage) if version else {}
        for key, v in values.items():
            f = fields.get(key)
            if f is None or not f.config.get("overwrite"):
                raise fail("INVALID_OVERRIDES", f"'{key}' is not a Calculation Ops may overwrite.")
            if levels.get(key) != "edit":
                raise fail("FIELD_ACCESS", "You cannot change these fields at this stage.", 403,
                           keys=[key])
            try:
                out.setdefault(part, {})[key] = None if v is None else clean_answer(f, v)
            except AnswerError as e:
                raise fail("INVALID_OVERRIDES", str(e)) from e
    return out


def _merge_calc(current: dict, sent: dict) -> dict:
    out = {p: dict(v) for p, v in current.items()}
    for part, values in sent.items():
        for key, v in values.items():
            if v is None:
                out.get(part, {}).pop(key, None)
            else:
                out.setdefault(part, {})[key] = v
    return {p: v for p, v in out.items() if v}


@transaction.atomic
def set_overrides(actor, insp: Inspection, body: dict, row_version: int) -> Inspection:
    insp = Inspection.objects.select_for_update().get(pk=insp.pk)
    check_row_version(insp, row_version, "STALE_INSPECTION",
                      "Someone changed this inspection since you opened it.", who=True)
    body = dict(body) if isinstance(body, dict) else body
    calc = _calc_overrides(actor, insp, body.pop("calc")) \
        if isinstance(body, dict) and "calc" in body else {}
    try:
        scoring.validate_overrides(insp.form_version, body)
    except ValueError as e:
        raise fail("INVALID_OVERRIDES", str(e)) from e
    # no review of work nobody has sent (F-238), nor Key Check texts while it is being inspected
    if insp.status != "submitted" or (body.get("key_checks") and insp.booking.stage not in (
            "submitted", "completed")):
        raise fail("NOT_SUBMITTED", "Ratings and Key Checks can be set once the expert submits.",
                   409)
    before = {k: v["value"] for k, v in ((insp.scores or {}).get("key_checks") or {}).items()}
    insp.overrides = scoring.apply_overrides(insp.overrides, body)
    if calc:
        insp.overrides["calc"] = _merge_calc(insp.overrides.get("calc") or {}, calc)
        if not insp.overrides["calc"]:
            del insp.overrides["calc"]           # nothing overwritten: keep the shape small
    stamp(insp, actor, ["overrides"])
    insp.save()
    calc_before = {p: dict(insp.answers.get(p) or {}) for p in PARTS}
    if calc:
        recalc(insp)
        moved = {f"{p}.{k}": [calc_before[p].get(k), (insp.answers.get(p) or {}).get(k)]
                 for p, keys in calc.items() for k in keys
                 if calc_before[p].get(k) != (insp.answers.get(p) or {}).get(k)}
        if moved:
            activity.log(insp.booking, actor, "inspection_edited", moved, inspection=insp)
            from . import review

            review.recalc(insp.booking)      # the Review may read these Calculations
    scoring.recompute(insp)
    if set(body) - {"key_checks"}:
        activity.log(insp.booking, actor, "ratings_changed", keys=[], inspection=insp)
    after = {k: v["value"] for k, v in insp.scores.get("key_checks", {}).items()}
    moved = {f"check.{k}": [before.get(k), after.get(k)] for k in body.get("key_checks") or {}
             if before.get(k) != after.get(k)}
    if moved:
        activity.log(insp.booking, actor, "key_checks_changed", moved, inspection=insp)
    events.emit("inspection.updated", booking=str(insp.booking_id), inspection=str(insp.id),
                keys=["overrides"])                       # the report: out of date (handlers)
    return insp


@transaction.atomic
def resolve_conflict(actor, b: Booking, inspection_id) -> Booking:
    """Two experts inspected one booking: Ops keep one inspection. The other is set aside
    ("superseded"), never deleted, and the booking carries on with the kept one."""
    b = _lock(b)
    if not b.conflict:
        raise fail("NO_CONFLICT", "This booking has no conflict to resolve.", 409)
    keep = b.inspections.filter(pk=inspection_id, status="submitted").first()
    if keep is None:
        raise fail("INVALID_INSPECTION", "Choose one of this booking's submitted inspections.")
    b.inspections.filter(status="submitted").exclude(pk=keep.pk).update(status="superseded")
    changes: dict = {"conflict": [b.conflict, ""],
                     "inspection": [None, str(keep.id)]}
    if b.assigned_expert_id != keep.expert_id:
        changes["assigned_expert"] = [b.assigned_expert_id, keep.expert_id]
    b.conflict, b.withdrawn_expert = "", None
    b.set_expert(keep.expert)
    if b.stage in ("assigned", "in_progress"):
        changes["stage"] = [b.stage, "submitted"]
        b.stage = "submitted"
    _changed(actor, b, changes)
    scoring.recompute(keep)
    events.emit("inspection.updated", booking=str(b.id), inspection=str(keep.id),
                keys=["conflict_resolved"])
    core_tasks.after_commit(lambda: _after_resolving(b.id))
    return b


def _after_resolving(booking_id) -> None:
    """The kept inspection now counts: a booking waiting for it completes (its first report is
    made then); one already completed gets its report made again once, from the kept one."""
    from apps.media.services import check_completion
    from apps.reports.tasks import render_report

    if not check_completion(booking_id) and Booking.objects.filter(
            pk=booking_id, stage="completed").exists():
        render_report.delay(str(booking_id))
