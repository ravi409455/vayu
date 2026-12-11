"""Bookings, their reschedule history, the inspections experts submit, and the activity timeline."""
import uuid
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models.fields.json import KeyTransform
from django.db.models.functions import Lower
from django.utils import timezone

from .stages import STAGES, AskedWhy, InspectionStatus


class Booking(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # internal ID
    booking_id = models.CharField(max_length=64)  # the ID Ops type; editable, unique ignoring case
    stage = models.CharField(max_length=12, choices=[(s, s) for s in STAGES], default="draft")
    ops_status = models.CharField(max_length=64, blank=True)
    inspection_type = models.CharField(max_length=64, blank=True)
    assigned_expert = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="assigned_bookings")
    answers = models.JSONField(default=dict)       # booking form answers (cleaned)
    # copies of locked system fields, for search, filters and dashboards
    customer_name = models.CharField(max_length=200, blank=True)
    customer_phone = models.CharField(max_length=20, blank=True)
    city = models.CharField(max_length=64, blank=True)
    car_make_model = models.CharField(max_length=64, blank=True)
    inspection_date = models.DateField(null=True, blank=True)
    row_version = models.PositiveIntegerField(default=0)
    last_change = models.JSONField(default=dict)   # {"by": shown name, "at": iso, "keys": [...]}
    last_edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                       on_delete=models.PROTECT, related_name="+")
    last_edited_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)        # server: check-in arrived
    # the three times the flags use (timing.py): the phone's, or the server's when its clock was
    # not checked. arrived = check-in sent, began = "Start inspection" tapped, ended = wrap-up sent
    arrived_at = models.DateTimeField(null=True, blank=True)
    began_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    # minutes, compared to the settings at read time
    late_minutes = models.IntegerField(null=True, blank=True)       # arrived after the booked time
    duration_minutes = models.IntegerField(null=True, blank=True)   # began -> ended
    # who looked at each flag, and when (two different problems, reviewed apart)
    late_reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                         on_delete=models.PROTECT, related_name="+")
    late_reviewed_at = models.DateTimeField(null=True, blank=True)
    quick_reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                          on_delete=models.PROTECT, related_name="+")
    quick_reviewed_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")
    released_at = models.DateTimeField(null=True, blank=True)
    released_draft_expected = models.BooleanField(default=False)
    cancel_reason = models.CharField(max_length=64, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    conflict = models.CharField(max_length=40, blank=True)  # TWO_EXPERTS, RELEASED_DRAFT_ARRIVED
    withdrawn_expert = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                         on_delete=models.PROTECT, related_name="+")
    alerts = models.JSONField(default=list)        # [{"code": ..., "at": ..., "detail": ...}]
    # an inspection on it was done while the phone's clock was not checked (F-222)
    unverified_time = models.BooleanField(default=False)
    # the expert's Accept / Deny (lead_answers.py, docs/plan-booking-acknowledgement.md).
    # asked_at: when the current expert was asked (null: no expert, or assigned before asking
    # existed: counts as accepted); accepted_at: his Accept for that ask reached us
    asked_at = models.DateTimeField(null=True, blank=True)
    asked_why = models.CharField(max_length=12, blank=True, choices=AskedWhy.choices)
    accepted_at = models.DateTimeField(null=True, blank=True)
    reminded_at = models.DateTimeField(null=True, blank=True)     # the 1 h reminder went
    # the deny Ops see on Unassigned, until the next assign
    last_deny = models.ForeignKey("LeadAnswer", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(Lower("booking_id"), name="booking_id_ci_unique")]
        ordering = ["-created_at"]
        # the list filters (Today, Bookings) (R-17); search by trigram index when it slows
        indexes = [models.Index(fields=["stage", "inspection_date"], name="booking_stage_date"),
                   models.Index(fields=["city"], name="booking_city"),
                   models.Index(fields=["inspection_type"], name="booking_type"),
                   models.Index(fields=["assigned_expert", "inspection_date"],
                                name="booking_expert_date"),
                   # "Mine": the Lead owner answer (dashboards, Bookings list; beta #9)
                   models.Index(KeyTransform("lead_owner", "answers"), name="booking_lead_owner")]

    def set_expert(self, expert: Any) -> None:
        """The expert lives in two places: the column (lists, scope) and the answer (fee
        formulas, Excel columns, the phone heading). Change them only together."""
        self.assigned_expert = expert
        self.answers = {**self.answers, "assigned_expert": expert.pk}

    def counted_inspection(self) -> "Inspection | None":
        """The inspection that counts: what the report, its ZIPs, webhooks and the external API
        use. Normally the newest submitted one. During a conflict, the one that counted before it
        arrived (the earlier), so the customer keeps the old report; none when the conflict came
        with the first submission (no report until Ops choose)."""
        done = list(self.inspections.filter(status="submitted").order_by("submitted_at"))
        if self.conflict:
            return done[0] if len(done) > 1 else None
        return done[-1] if done else None


class LeadAnswer(models.Model):
    """An expert's Accept or Deny of a lead, kept as long as its booking (who, when asked, when
    answered, for which slot, whether he was reminded); deleting the booking takes them, like its
    reschedules. A deny has a typed reason or a voice note (or both)."""

    class Answer(models.TextChoices):
        ACCEPTED = "accepted"
        DENIED = "denied"

    # the (booking, -received_at) index below serves lookups by booking
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="lead_answers",
                                db_index=False)
    expert = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                               related_name="+")
    answer = models.CharField(max_length=8, choices=Answer.choices)
    reason = models.TextField(blank=True)
    voice = models.ForeignKey("media.MediaAsset", null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="+")
    voice_seconds = models.PositiveSmallIntegerField(null=True, blank=True)
    asked_at = models.DateTimeField(null=True, blank=True)    # null: asked before asking existed
    reminded = models.BooleanField(default=False)             # the 1 h reminder went first
    slot_date = models.CharField(max_length=10, blank=True)     # the slot the phone showed
    slot_time = models.CharField(max_length=5, blank=True)
    answered_at = models.DateTimeField()                        # the phone's time
    received_at = models.DateTimeField(default=timezone.now)
    client_uuid = models.UUIDField(unique=True)

    class Meta:
        ordering = ["-received_at", "-id"]
        indexes = [models.Index(fields=["booking", "-received_at"], name="lead_answer_booking")]
        constraints = [models.CheckConstraint(
            # voice_seconds, not voice: the file may go before the row (a booking's delete)
            condition=models.Q(answer="accepted") | ~models.Q(reason="")
            | models.Q(voice_seconds__isnull=False), name="deny_has_reason")]


class RescheduleLog(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="reschedules")
    old_date = models.CharField(max_length=10)
    old_time = models.CharField(max_length=5)
    new_date = models.CharField(max_length=10)
    new_time = models.CharField(max_length=5)
    reason = models.CharField(max_length=64)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["at", "id"]


class Inspection(models.Model):
    """One expert's inspection of a booking. A booking can have several only in a conflict
    (two experts); Ops then choose which one counts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="inspections")
    expert = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                               related_name="inspections")
    form_version = models.ForeignKey("forms.FormVersion", on_delete=models.PROTECT,
                                     related_name="+")  # frozen at start
    # the start / end forms this inspection goes through, frozen at start (null: not used)
    start_version = models.ForeignKey("forms.FormVersion", null=True, blank=True,
                                      on_delete=models.PROTECT, related_name="+")
    end_version = models.ForeignKey("forms.FormVersion", null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=InspectionStatus.choices,
                              default=InspectionStatus.DRAFT)
    # {"inspection": {...}, "start": {...}, "end": {...}} (cleaned)
    answers = models.JSONField(default=dict)
    scores = models.JSONField(default=dict)     # computed: Key Checks, ratings, overall
    overrides = models.JSONField(default=dict)  # Ops overrides: ratings, derived, overall
    row_version = models.PositiveIntegerField(default=0)
    last_change = models.JSONField(default=dict)
    last_edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                       on_delete=models.PROTECT, related_name="+")
    last_edited_at = models.DateTimeField(null=True, blank=True)
    client_started_at = models.DateTimeField(null=True, blank=True)
    # when the expert's phone last sent its answers before submit (a progress copy, beta #19)
    progress_at = models.DateTimeField(null=True, blank=True)
    # how late the phone saw the check-in, in minutes: the check-in's rules read it (beta #13)
    checkin_late_minutes = models.IntegerField(null=True, blank=True)
    # Ops took a half-done inspection over from the expert: only then may they change or complete
    # it, and the expert's phone may no longer send it (beta #19, owner review)
    taken_over_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                      on_delete=models.PROTECT, related_name="+")
    taken_over_at = models.DateTimeField(null=True, blank=True)
    # the phone's clock was not checked against the server at some point (true wins, F-222)
    unverified_time = models.BooleanField(default=False)
    client_start_uuid = models.UUIDField(null=True, blank=True, unique=True)
    client_submission_uuid = models.UUIDField(null=True, blank=True, unique=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    # checkin.completed (checkin.py): when the wait for the check-in files ends (null: no
    # check-in, or made before the event existed) and when it was sent
    checkin_due_at = models.DateTimeField(null=True, blank=True)
    checkin_sent_at = models.DateTimeField(null=True, blank=True)
    # inspection.submitted waits the same way for the inspection's files (checkin.py)
    submitted_due_at = models.DateTimeField(null=True, blank=True)
    submitted_sent_at = models.DateTimeField(null=True, blank=True)
    # when this check-in happened (the booking's arrived_at as Start set it): kept per check-in,
    # because the booking's own is cleared on release and overwritten by the next check-in; the
    # outside API's date filter and last-of-day read it (docs/plan-expert-day-api.md)
    checked_in_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(fields=["booking", "expert"],
                                               condition=models.Q(status="draft"),
                                               name="one_open_draft_per_expert")]
        indexes = [models.Index(fields=["checkin_due_at"], name="checkin_waiting",
                                condition=models.Q(checkin_sent_at__isnull=True)),
                   models.Index(fields=["submitted_due_at"], name="submitted_waiting",
                                condition=models.Q(submitted_sent_at__isnull=True))]

    def pinned(self) -> dict:
        """part -> the form version this inspection was started on (None: part not used)."""
        return {"inspection": self.form_version, "start": self.start_version,
                "end": self.end_version}


class BookingReview(models.Model):
    """Ops' Review of a completed booking (docs/plan-review-and-calculation.md): the answers to
    the Review form, kept apart from the inspection's so they can never reach an expert's phone.
    One per booking; [version]: the newest Review form until approved, then the one it was
    approved on."""

    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="review")
    version = models.ForeignKey("forms.FormVersion", on_delete=models.PROTECT, related_name="+")
    answers = models.JSONField(default=dict)    # cleaned, Calculations worked out
    overrides = models.JSONField(default=dict)  # {"calc": {key: number}}: Ops typed over
    row_version = models.PositiveIntegerField(default=0)
    last_change = models.JSONField(default=dict)
    last_edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                       on_delete=models.PROTECT, related_name="+")
    last_edited_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)


class BookingActivity(models.Model):
    """What happened to a booking, for its timeline and the "edited by Ops" filter.
    Append-only. Every change keeps its old and new value (long text cut, files counted), shown
    only to people who may see that field; a deleted booking's rows keep only the schedule /
    stage / assignment values (activity.forget_values)."""

    # kept when the booking is deleted, for metrics (F-247): then only booking_ref names it
    booking = models.ForeignKey(Booking, null=True, on_delete=models.SET_NULL,
                                related_name="activity")
    booking_ref = models.CharField(max_length=64, blank=True)    # the Booking ID as it was
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.PROTECT, related_name="+")  # null: the system
    # created | changed | edited | inspection_edited | ratings_changed | review_edited
    kind = models.CharField(max_length=24)
    changes = models.JSONField(default=dict)   # {key: [old, new]}, see activity.log
    keys = models.JSONField(default=list)      # every changed key ("part.key" for inspections)
    inspection = models.ForeignKey(Inspection, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-at", "-id"]
