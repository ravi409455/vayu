"""Ops' Review of a completed booking (docs/plan-review-and-calculation.md): one per booking,
answered by people with "Fill review", never seen by experts. It reads the booking and the
inspection Ops keep (after a conflict, the one they chose) and keeps its own answers apart."""
from typing import Any

from django.db import transaction

from apps.core import events, log
from apps.core.concurrency import check_row_version
from apps.core.errors import fail
from apps.forms.access import levels_for
from apps.forms.fieldtypes import AnswerError, clean_answer
from apps.forms.formula import FormulaError, evaluate_any, parse, refs
from apps.forms.models import Field, FormType, FormVersion
from apps.forms.rules import TIMING_FACTS, calc_values, validate_answers

from . import activity, timing
from .changes import stamp
from .models import Booking, BookingReview
from .services import today
from .submissions import system_version

OPENS_AT = "completed"            # the stage at which a booking can be reviewed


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


def _context(b: Booking, insp=None) -> dict:
    """Every part a Review question can read: the booking, check-in, inspection, wrap-up and the
    booking's timing facts. [insp]: the counted inspection, when already looked up."""
    insp = insp or b.counted_inspection()          # the one the report and the API use too
    return {"booking": b.answers, **((insp.answers or {}) if insp else {}), "timing": _timing(b)}


def _seen_by(user, b: Booking, version: FormVersion, insp) -> dict[str, dict[str, str]]:
    """form -> {key: level} as this person sees each part this booking's Review reads; the
    timing facts only with permission to see timing. A default is worked out per person, from
    what they may see (a hidden answer is empty)."""
    from apps.accounts.permissions import scope_for

    from .services import booking_form_version

    versions = {"booking": booking_form_version(), "review": version,
                **({p: v for p, v in insp.pinned().items() if v is not None} if insp else {})}
    seen = {form: levels_for(v, user.role, b.stage) for form, v in versions.items()}
    if scope_for(user, "bookings.review_timing") is not None:
        seen["timing"] = {k: "view" for k in TIMING_FACTS}
    return seen


def _defaults(user, version: FormVersion, b: Booking, answers: dict) -> dict[str, Any]:
    """{key: value} for the questions still empty that have a default formula: a suggestion Ops
    see filled in and confirm with their next save. One that doesn't work out, or gives the
    wrong kind of answer, is left empty."""
    insp = b.counted_inspection()
    context = {**_context(b, insp), "review": answers}
    seen = _seen_by(user, b, version, insp)
    out: dict[str, Any] = {}
    for f in Field.objects.filter(version=version, config__has_key="default"):
        if f.key in answers:
            continue
        try:
            tree = parse(f.config["default"])
        except FormulaError:
            continue
        # ponytail: plain values, so a choice is named by its key here (not its label as in a
        # Calculation); add the labels when a default needs them
        values = {}
        for ref in refs(tree):
            form, _, key = ref.partition(".")
            v = (context.get(form) or {}).get(key)
            if seen.get(form, {}).get(key, "hidden") == "hidden":
                v = None                                      # not theirs to see
            values[ref] = None if isinstance(v, list | dict) else v
        value = evaluate_any(tree, values)
        try:
            out[f.key] = None if value is None else clean_answer(f, value)
        except AnswerError:
            continue
    return {k: v for k, v in out.items() if v is not None}


def _last(review: BookingReview | None) -> dict[str, str] | None:
    """Who last changed the Review and when (one line on the tab, owner 2026-12-02); a change
    the system made (a Calculation worked out again) doesn't count."""
    if review is None or review.last_edited_at is None:
        return None
    u = review.last_edited_by
    return {"by": (u.name or u.username) if u else "system",
            "at": review.last_edited_at.isoformat()}


def read(user, b: Booking) -> dict[str, Any]:
    """What the Review tab shows. Answers and typed-over values of questions hidden from the
    role are left out."""
    version = _version(b)
    review = BookingReview.objects.filter(booking=b).select_related("last_edited_by").first()
    shown = levels_for(version, user.role, b.stage)

    def visible(values: dict) -> dict:
        return {k: v for k, v in values.items() if shown.get(k, "hidden") != "hidden"}

    answers = review.answers if review else {}
    # a conflict: which inspection the Review reads isn't settled yet (save refuses it too)
    return {"open": b.stage == OPENS_AT and not b.conflict, "version": version.id,
            "answers": visible(answers),
            # only what this person may answer: a suggestion is confirmed by their next save
            "defaults": {k: v for k, v in _defaults(user, version, b, answers).items()
                         if shown.get(k) == "edit"},
            "overrides": {"calc": visible((review.overrides if review else {}).get("calc", {}))},
            "row_version": review.row_version if review else 0,
            "last": _last(review)}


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
def save(actor, b: Booking, answers: Any, calc: Any, row_version: Any) -> BookingReview:
    """Save Review answers (only those sent change) and Calculation overwrites, checked like
    any form (field access, types, rules) except that a required question may still be empty;
    Calculations worked out again; each change logged."""
    if not isinstance(answers, dict):
        raise fail("INVALID_ANSWERS", "answers must be an object.")
    b = Booking.objects.select_for_update().get(pk=b.pk)
    if b.stage != OPENS_AT:
        raise fail("REVIEW_NOT_OPEN", "The Review opens once the booking is Completed.", 409)
    if b.conflict:                    # two inspections: which one the Review reads isn't settled
        raise fail("CONFLICT_OPEN", "Choose which inspection to keep before the Review.", 409)
    version = _version(b)
    review = BookingReview.objects.select_for_update().filter(booking=b).first() \
        or BookingReview(booking=b, version=version)
    review.version = version                  # an unapproved Review follows the newest form
    check_row_version(review, row_version, "STALE_REVIEW",
                      "Someone changed this Review since you opened it.", who=True)
    # answers to questions the newer form dropped are left behind, not refused
    review.answers = _current(version, review.answers)
    levels = levels_for(version, actor.role, b.stage)
    # unknown keys are left to validation
    locked = sorted(k for k, v in answers.items() if k in levels and (
        levels[k] == "hidden" or (levels[k] != "edit" and v != review.answers.get(k))))
    if locked:
        raise fail("FIELD_ACCESS", "You cannot change these fields.", 403, keys=locked)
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


@transaction.atomic
def recalc(b: Booking) -> None:
    """Something the Review reads changed (the booking, the inspection Ops keep, its
    answers): work its Calculations out again so the stored fee is never stale."""
    review = BookingReview.objects.select_for_update().filter(booking=b).first()
    if review is None:
        return
    version = _version(b)                     # the newest form until approved, as the tab shows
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
