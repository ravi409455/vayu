"""Booking and inspection bodies; answers are filtered to what the caller's role may see at the
booking's stage."""
from rest_framework import serializers

from apps.accounts.permissions import scope_for
from apps.forms.access import hidden_inspection_forms, levels_by_stage, visible_answers
from apps.forms.rules import settings_facts

from . import lead_answers, timing
from .models import Booking, Inspection, RescheduleLog


class RescheduleSerializer(serializers.ModelSerializer):
    by = serializers.CharField(source="by.shown_name")

    class Meta:
        model = RescheduleLog
        fields = ["old_date", "old_time", "new_date", "new_time", "reason", "by", "at"]


class BookingSerializer(serializers.ModelSerializer):
    last_edited_by = serializers.CharField(source="last_edited_by.shown_name", default=None)
    released_by = serializers.CharField(source="released_by.shown_name", default=None)
    reschedules = RescheduleSerializer(many=True, read_only=True)
    # when the expert pressed Submit; only the booking list fills it (see BookingViewSet)
    finished_at = serializers.DateTimeField(read_only=True, required=False)
    # the expert's Accept / Deny (lead_answers.py): {state, since, why} | {state, at} | null
    answer = serializers.SerializerMethodField()
    # who denied it last and why, until the next assign: Ops and Admin only
    last_deny = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = ["id", "booking_id", "stage", "ops_status", "inspection_type", "assigned_expert",
                  # began_at null on an in-progress booking: checked in, not started yet
                  "answers", "row_version", "started_at", "arrived_at", "began_at",
                  "finished_at", "cancel_reason",
                  "released_by", "released_draft_expected", "last_edited_by", "last_edited_at",
                  "reschedules", "created_at", "conflict", "alerts", "withdrawn_expert",
                  "unverified_time", "answer", "last_deny"]

    def get_answer(self, obj) -> dict | None:
        return lead_answers.state(obj)

    def _ops(self) -> bool:
        """Ops and Admin only: an expert never sees who denied, or why."""
        request = self.context.get("request")
        return request is not None and request.user.role != "expert"

    def get_last_deny(self, obj) -> dict | None:
        return lead_answers.deny_shown(obj) if self._ops() else None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not hasattr(instance, "finished_at"):       # not annotated: leave the key out
            data.pop("finished_at", None)
        request = self.context.get("request")
        if request is not None:
            cache = self.context.setdefault("_levels", {})
            role = request.user.role
            if role == "expert":           # why Ops cancelled: Ops and Admin only (beta #11)
                data.pop("cancel_reason", None)
            if "version" not in cache:
                from .services import booking_form_version

                cache["version"] = booking_form_version()
            key = (role, instance.stage)
            if key not in cache:
                cache[key] = levels_by_stage(cache["version"], role)[instance.stage]
            data["answers"] = visible_answers(cache[key], data["answers"], role)
            if "timing" not in cache:               # Admin / Ops only, never Experts
                allowed = scope_for(request.user, "bookings.review_timing", request) is not None
                cache["timing"] = timing.config() if allowed else None
            if cache["timing"] is not None:
                data["timing"] = timing.flags(instance, cache["timing"])
        return data


class BookingDetailSerializer(BookingSerializer):
    """One booking: also each expert who denied it, with his latest deny (Ops and Admin only)."""
    denials = serializers.SerializerMethodField()

    class Meta(BookingSerializer.Meta):
        fields = [*BookingSerializer.Meta.fields, "denials"]

    def get_denials(self, obj) -> list[dict]:
        return lead_answers.denials(obj) if self._ops() else []


class InspectionSerializer(serializers.ModelSerializer):
    last_edited_by = serializers.CharField(source="last_edited_by.shown_name", default=None)
    form_version = serializers.IntegerField(source="form_version_id")
    start_version = serializers.IntegerField(source="start_version_id", allow_null=True)
    end_version = serializers.IntegerField(source="end_version_id", allow_null=True)
    booking = serializers.UUIDField(source="booking_id")
    # what its forms' rules read as settings.<key> (beta #13): the check-in shows as on the phone
    settings = serializers.SerializerMethodField()

    class Meta:
        model = Inspection
        fields = ["id", "booking", "expert", "status", "answers", "scores", "overrides",
                  "row_version", "form_version", "start_version", "end_version", "submitted_at",
                  "last_edited_by", "last_edited_at", "created_at", "unverified_time",
                  "progress_at", "checkin_late_minutes", "taken_over_by", "taken_over_at",
                  "settings"]

    def get_settings(self, obj) -> dict:
        cache = self.context.setdefault("_settings", {})
        if "facts" not in cache:
            cache["facts"] = settings_facts()
        return cache["facts"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        if request is not None:
            role, stage = request.user.role, instance.booking.stage
            if "_hidden_forms" not in self.context:          # once per request, not per row
                self.context["_hidden_forms"] = hidden_inspection_forms(request.user)
            hidden = self.context["_hidden_forms"]
            if instance.form_version.form_id in hidden:        # not theirs to see
                data["answers"], data["scores"], data["overrides"] = {}, None, None
                return data
            if role == "expert":                       # experts never see ratings or Key Checks
                data.pop("scores", None)
                data.pop("overrides", None)
            if "scores" in data and role != "admin":
                self._hide_scores(data["scores"], self._levels(instance.form_version, role, stage))
            for part, version in instance.pinned().items():
                calc = (data.get("overrides") or {}).get("calc") or {}
                if part in calc and role != "admin":      # typed-over values follow access too
                    shown = self._levels(version, role, stage) if version is not None else {}
                    calc[part] = {k: v for k, v in calc[part].items()
                                  if shown.get(k, "hidden") != "hidden"}
                if part not in data["answers"]:
                    continue
                if version is not None:
                    data["answers"][part] = visible_answers(
                        self._levels(version, role, stage), data["answers"][part], role)
                elif role != "admin":   # no form to say what is visible: fail closed
                    del data["answers"][part]
        return data

    def _levels(self, version, role: str, stage: str) -> dict:
        """levels_for, once per version, role and stage in a request (F-090)."""
        cache = self.context.setdefault("_inspection_levels", {})
        if (version.id, role, stage) not in cache:
            cache[(version.id, role, stage)] = levels_by_stage(version, role)[stage]
        return cache[(version.id, role, stage)]

    @staticmethod
    def _hide_scores(scores: dict, levels: dict) -> None:
        """Key Checks follow the same field access as answers."""

        def shown(key: str) -> bool:
            return levels.get(key, "hidden") != "hidden"

        scores["derived"] = {k: v for k, v in scores.get("derived", {}).items() if shown(k)}
        scores["defects"] = [d for d in scores.get("defects", [])
                             if shown(d.split(".", 1)[-1])]
