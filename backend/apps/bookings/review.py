"""Ops' Review of a completed booking (docs/plan-review-and-calculation.md): one per booking,
answered by people with "Fill review", never seen by experts. It reads the booking and the
inspection Ops keep (after a conflict, the one they chose) and keeps its own answers apart."""
from typing import Any

from django.db import transaction

from apps.core import events, log
from apps.core.concurrency import check_row_version
from apps.core.errors import CodedError, fail
from apps.forms.access import levels_for
from apps.forms.fieldtypes import AnswerError, clean_answer
from apps.forms.models import Field, FormType, FormVersion
from apps.forms.rules import calc_values, validate_answers

from . import activity, timing
from .changes import stamp
from .models import Booking, BookingReview
from .services import today
from .submissions import own_filter, system_version

# the stages a checked-in booking can be reviewed at: from the check-in on, and after a cancel
# that came after it (the expert went there: Ops decide what they are paid, owner 2026-12-07)
OPEN_STAGES = ("in_progress", "submitted", "completed", "cancelled")


# whose answers people see and change on the Review: its field rules as set for Completed, at every
# stage it is open at (Admin set them when it opened only then; one Review, one set of rules)
RULES_STAGE = "completed"


def is_open(b: Booking) -> bool:
    """The Review opens once the check-in reached the server (started_at; a force release
    clears it) and stays open after; a conflict closes it until Ops choose an inspection."""
    return b.stage in OPEN_STAGES and b.started_at is not None and not b.conflict


# the starter question whose Yes keeps a Review on the version it was approved on
APPROVED = "approved"


def _version(b: Booking) -> FormVersion:
    """The Review form version this booking's Review uses: the newest published one until the
    Review is approved (answers carry over by question), then the one it was approved on
    (owner, 2026-12-02)."""
    review = BookingReview.objects.filter(booking=b).select_related("version").first()
    if review is not None and review.answers.get(APPROVED) is True:
        return review.version
    version = system_version(FormType.REVIEW) or (review.version if review else None)
    if version is None:
        raise fail("NO_REVIEW_FORM", "Publish the Review form first.", 409)
    return version


def _timing(b: Booking) -> dict[str, Any]:
    """What Vayu knows about the booking's timing (rules.TIMING_FACTS); None while not known."""
    flags = timing.flags(b, timing.config())
    return {"late": flags["late"] if b.late_minutes is not None else None,
            "late_minutes": b.late_minutes,
            "quick": flags["quick"] if b.duration_minutes is not None else None,
            "duration_minutes": b.duration_minutes}


def _expert(b: Booking) -> dict[str, Any]:
    """What the Review knows of the assigned expert (rules.EXPERT_FACTS); None while not set."""
    e = b.assigned_expert
    rate = e.travel_rate if e is not None else None
    return {"travel_rate": float(rate) if rate is not None else None}


def _inspection(b: Booking):
    """The inspection the Review reads: the counted one (as the report and the API use); before
    any is sent, the assigned expert's draft, so a cancelled or half-done booking still shows
    its check-in."""
    return b.counted_inspection() or b.inspections.filter(
        expert_id=b.assigned_expert_id, status="draft").order_by("created_at").last()


def _context(b: Booking, insp=None) -> dict:
    """Every part a Review question can read: the booking, check-in, inspection, wrap-up and the
    booking's timing facts and the assigned expert's ₹ per km. [insp]: the inspection, when
    already looked up."""
    insp = insp or _inspection(b)
    return {"booking": b.answers, **((insp.answers or {}) if insp else {}), "timing": _timing(b),
            "expert": _expert(b)}


def _defaults(version: FormVersion, answers: dict) -> dict[str, Any]:
    """{key: value} for the questions still empty that have a default: a suggestion Ops see
    filled in and confirm with their next save. One no longer a valid answer (a person who left,
    an option removed) is left empty."""
    out: dict[str, Any] = {}
    for f in Field.objects.filter(version=version, config__has_key="default"):
        if f.key in answers:
            continue
        try:
            out[f.key] = clean_answer(f, f.config["default"])
        except AnswerError:
            continue
    return out


def _last(review: BookingReview | None) -> dict[str, str] | None:
    """Who last changed the Review and when (one line on the tab, owner 2026-12-02); a change
    the system made (a Calculation worked out again) doesn't count."""
    if review is None or review.last_edited_at is None:
        return None
    u = review.last_edited_by
    return {"by": (u.name or u.username) if u else "system",
            "at": review.last_edited_at.isoformat()}


def _editable_sources(user, b: Booking, version: FormVersion, shown: dict) -> set[str]:
    """The "Show answer" questions of the Review set to "Can be edited here" whose original
    answer this person may change now (beta round 2): their source refs, like "end.paid".
    The original's own access decides, as if they edited it where it was asked."""
    from apps.accounts.permissions import scope_for
    from apps.forms.access import hidden_inspection_forms

    from .services import booking_form_version

    refs = {f.config["source"] for f in Field.objects.filter(version=version, type="show_answer")
            if f.config.get("editable") and shown.get(f.key, "hidden") != "hidden"}
    if not refs:
        return set()
    insp = _inspection(b)
    out = set()
    for ref in refs:
        part, _, key = ref.partition(".")
        if part == "booking":
            scope = scope_for(user, "bookings.edit")
            # "own": only bookings of theirs, as the booking's own edit allows
            if scope is None or b.stage == "in_progress" or (scope == "own" and not Booking.objects
                                                              .filter(own_filter(user), pk=b.pk)
                                                              .exists()):
                continue
            src = booking_form_version()
        else:
            if insp is None or scope_for(user, "submissions.edit") != "all" or (
                    insp.form_version.form_id in hidden_inspection_forms(user)) or (
                    insp.status == "draft" and insp.taken_over_at is None):
                continue
            src = insp.pinned().get(part)
        if src is not None and levels_for(src, user.role, b.stage).get(
                key, "edit" if user.role == "admin" else "hidden") == "edit":
            out.add(ref)
    return out


def _needed(b: Booking, insp, by_part: dict, errors: dict) -> str:
    """The labels of the questions the original form refused over, for a person to read."""
    from .services import booking_form_version

    versions = [booking_form_version()] if "booking" in by_part else []
    versions += [v for p, v in (insp.pinned() if insp else {}).items() if p in by_part and v]
    labels = dict(Field.objects.filter(version__in=versions, key__in=errors)
                  .values_list("key", "label"))
    return ", ".join(labels.get(k) or k for k in sorted(errors))


def _save_sources(actor, b: Booking, version: FormVersion, sent: Any, shown: dict) -> None:
    """Write edits made on the Review to the original answers ({ref: [seen, new]}), each
    exactly as editing it where it was asked would: logged, the report out of date."""
    from . import services, submissions

    if not sent:
        return
    if not isinstance(sent, dict) or not all(isinstance(v, list) and len(v) == 2
                                             for v in sent.values()):
        raise fail("INVALID_SOURCES", "sources must be {ref: [seen, new]}.")
    allowed = _editable_sources(actor, b, version, shown)
    refused = sorted(r for r in sent if r not in allowed)
    if refused:
        raise fail("FIELD_ACCESS", "You cannot change these fields.", 403, keys=refused)
    insp = _inspection(b)
    by_part: dict[str, dict] = {}
    for ref, (seen, new) in sent.items():
        part, _, key = ref.partition(".")
        now = (b.answers if part == "booking" else (insp.answers.get(part) or {})).get(key)
        if now != seen:                  # changed by someone else since this Review was opened
            raise fail("STALE_ANSWER", "Someone changed this answer since you opened it. "
                       "Reload to see it.", 409, keys=[ref])
        by_part.setdefault(part, {})[key] = new
    try:
        if "booking" in by_part:
            b.refresh_from_db()
            services.edit(actor, b, by_part["booking"], b.row_version)
        if set(by_part) - {"booking"}:
            insp.refresh_from_db()
            submissions.edit_inspection(actor, insp, {p: v for p, v in by_part.items()
                                                      if p != "booking"}, insp.row_version)
            insp.refresh_from_db()
    except CodedError as e:
        if e.code != "INVALID_ANSWERS":
            raise
        # its own form needs more with this answer (another required question): not saved, and
        # the missing questions are named
        errors = e.payload.get("errors") or {}
        raise fail("SOURCE_NEEDS_MORE", f"Also needed: {_needed(b, insp, by_part, errors)}.",
                   400, keys=sorted(sent)) from e
    b.refresh_from_db()

    def kept(part: str) -> dict:
        return b.answers if part == "booking" else (insp.answers.get(part) or {})

    # a rule of its own form hides the question now, so the answer was dropped there: say so
    lost = sorted(f"{part}.{k}" for part, kv in by_part.items() for k, v in kv.items()
                  if kept(part).get(k) is None and v not in (None, "", []))
    if lost:
        raise fail("SOURCE_NOT_ASKED", "Not saved: its own form doesn't ask this now (another "
                   "answer there hides it).", 409, keys=lost)


def read(user, b: Booking) -> dict[str, Any]:
    """What the Review tab shows. Answers and typed-over values of questions hidden from the
    role are left out."""
    version = _version(b)
    review = BookingReview.objects.filter(booking=b).select_related("last_edited_by").first()
    shown = levels_for(version, user.role, RULES_STAGE)

    def visible(values: dict) -> dict:
        return {k: v for k, v in values.items() if shown.get(k, "hidden") != "hidden"}

    answers = review.answers if review else {}
    # a conflict: which inspection the Review reads isn't settled yet (save refuses it too)
    return {"open": is_open(b), "version": version.id,
            "answers": visible(answers),
            # only what this person may answer: a suggestion is confirmed by their next save
            "defaults": {k: v for k, v in _defaults(version, answers).items()
                         if shown.get(k) == "edit"},
            "overrides": {"calc": visible((review.overrides if review else {}).get("calc", {}))},
            "row_version": review.row_version if review else 0,
            # "Show answer" questions this person may change here (beta round 2)
            "editable_sources": sorted(_editable_sources(user, b, version, shown)),
            # what this person sees but may not change (km the system fills, for Ops)
            "view_only": sorted(k for k, level in shown.items() if level == "view"),
            "last": _last(review),
            # the assigned expert's facts its formulas read, so the tab works them out live
            "expert": _expert(b)}


def _overwrites(version: FormVersion, sent: Any, levels: dict) -> dict[str, Any]:
    """Ops' Calculation overwrites, {key: number or None}: only where the question allows it."""
    if not isinstance(sent, dict):
        raise fail("INVALID_OVERRIDES", "calc must be {key: number or null}.")
    fields = {f.key: f for f in Field.objects.filter(version=version, type="calc")}
    out: dict[str, Any] = {}
    for key, v in sent.items():
        f = fields.get(key)
        if f is None or not f.config.get("overwrite"):
            raise fail("INVALID_OVERRIDES", f"'{key}' is not a Calculation Ops may overwrite.")
        if levels.get(key) != "edit":
            raise fail("FIELD_ACCESS", "You cannot change these fields.", 403, keys=[key])
        try:
            out[key] = None if v is None else clean_answer(f, v)
        except AnswerError as e:
            raise fail("INVALID_OVERRIDES", str(e)) from e
    return out


@transaction.atomic
def save(actor, b: Booking, answers: Any, calc: Any, row_version: Any,
         sources: Any = None) -> BookingReview:
    """Save Review answers (only those sent change) and Calculation overwrites, checked like
    any form (field access, types, rules) except that a required question may still be empty;
    Calculations worked out again; each change logged."""
    if not isinstance(answers, dict):
        raise fail("INVALID_ANSWERS", "answers must be an object.")
    b = Booking.objects.select_for_update().get(pk=b.pk)
    if b.conflict:                    # two inspections: which one the Review reads isn't settled
        raise fail("CONFLICT_OPEN", "Choose which inspection to keep before the Review.", 409)
    if not is_open(b):
        raise fail("REVIEW_NOT_OPEN", "The Review opens once the expert has checked in.", 409)
    version = _version(b)
    review = BookingReview.objects.select_for_update().filter(booking=b).first() \
        or BookingReview(booking=b, version=version)
    review.version = version                  # an unapproved Review follows the newest form
    if row_version is not None:       # None (the API, no row_version sent): the latest, as locked
        check_row_version(review, row_version, "STALE_REVIEW",
                          "Someone changed this Review since you opened it.", who=True)
    # answers to questions the newer form dropped are left behind, not refused
    review.answers = _current(version, review.answers)
    levels = levels_for(version, actor.role, RULES_STAGE)
    # unknown keys are left to validation
    locked = sorted(k for k, v in answers.items() if k in levels and (
        levels[k] == "hidden" or (levels[k] != "edit" and v != review.answers.get(k))))
    if locked:
        raise fail("FIELD_ACCESS", "You cannot change these fields.", 403, keys=locked)
    # edits to the original answers first: the Review then reads them (Calculations too)
    _save_sources(actor, b, version, sources, levels)
    typed = {**(review.overrides.get("calc") or {}),
             **_overwrites(version, {} if calc is None else calc, levels)}
    typed = {k: v for k, v in typed.items() if v is not None}
    messages: dict = {}
    cleaned, errors = validate_answers(
        version, {**_context(b), "review": {**review.answers, **answers}}, today(),
        kept=review.answers, messages=messages, calc_overrides=typed)
    # saved as Ops go: a required question still empty doesn't stop a save, it is "still to
    # answer" on the tab; a wrong answer does
    errors = {k: v for k, v in errors.items() if v != "required"}
    if errors:
        raise fail("INVALID_ANSWERS", "Some answers are invalid.", errors=errors,
                   messages={k: messages.get(k, v) for k, v in errors.items()})
    changes = {f"review.{k}": [review.answers.get(k), cleaned.get(k)]
               for k in sorted(set(cleaned) | set(review.answers))
               if review.answers.get(k) != cleaned.get(k)}
    if not changes and typed == (review.overrides.get("calc") or {}):
        return review
    review.answers, review.overrides = cleaned, ({"calc": typed} if typed else {})
    stamp(review, actor, sorted(changes) or ["overrides"])
    review.save()
    if changes:
        activity.log(b, actor, "review_edited", changes)
        events.emit("review.updated", booking=str(b.id), keys=sorted(changes))
    # the booking's story in the logs: which questions, never their answers
    log.event("review.saved", user=actor, booking=str(b.id), keys=sorted(changes),
              overwrites=sorted(typed))
    return review


def _current(version: FormVersion, answers: dict) -> dict:
    """[answers] without those to questions [version] doesn't have."""
    keys = set(Field.objects.filter(version=version).values_list("key", flat=True))
    return {k: v for k, v in answers.items() if k in keys}


def clear(actor, b: Booking) -> None:
    """A force release: the Review was about the expert taken off, so it is emptied and Ops start
    again for the next one; the activity log keeps what was cleared (owner 2026-12-07)."""
    review = BookingReview.objects.filter(booking=b).first()
    if review is None:
        return
    changes = {f"review.{k}": [v, None] for k, v in sorted(review.answers.items())}
    review.delete()
    if changes:
        activity.log(b, actor, "review_edited", changes)
        events.emit("review.updated", booking=str(b.id), keys=sorted(changes))


@transaction.atomic
def recalc(b: Booking) -> None:
    """Something the Review reads changed (the booking, the inspection Ops keep, its
    answers): work its Calculations out again so the stored fee is never stale."""
    # the booking first, then its Review: the order save() locks them in. The other way round,
    # rockwell's two writes at once (an inspection edit and the km) deadlocked (2026-12-10)
    Booking.objects.select_for_update().get(pk=b.pk)
    review = BookingReview.objects.select_for_update().filter(booking=b).first()
    # approved: its fee stays as approved, whatever the expert or Ops send later (as a new form)
    if review is None or review.answers.get(APPROVED) is True:
        return
    version = _version(b)                     # the newest form until Approved, as the tab shows
    typed = (review.overrides or {}).get("calc") or {}
    new = _current(version, review.answers)
    values = calc_values(version, {**_context(b), "review": new}, today(), typed)
    for k, v in values.items():
        if v is None:
            new.pop(k, None)                 # waiting for an answer: no value
        else:
            new[k] = v
    if new == review.answers and version.id == review.version_id:
        return
    review.answers, review.version = new, version
    stamp(review, None, ["calc"], edited=False)          # the system's change
    review.save(update_fields=["answers", "version", "row_version", "last_change"])
    events.emit("review.updated", booking=str(b.id), keys=["calc"])
