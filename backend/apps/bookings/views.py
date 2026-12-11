"""Bookings API: the list (filters, search, counts), detail, Ops actions, inspections and the
expert app's sync."""
import uuid

from django.db.models import DateTimeField, OuterRef, Subquery, Value
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, status, viewsets
from rest_framework import serializers as s_
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.permissions import perm, scope_for
from apps.core.errors import fail
from apps.forms.access import hidden_inspection_forms
from apps.platform.schema import obj

from . import lead_answers, services, submissions, sync
from .filters import filtered
from .models import Booking, Inspection
from .serializers import BookingDetailSerializer, BookingSerializer, InspectionSerializer

ACTION_PERMISSIONS = {
    "list": "bookings.view", "retrieve": "bookings.view", "create": "bookings.create",
    "partial_update": "bookings.edit", "change_type": "bookings.edit",
    "assign": "bookings.assign", "reschedule": "bookings.reschedule", "cancel": "bookings.cancel",
    "force_release": "bookings.force_release", "destroy": "bookings.delete",
    "resolve_conflict": "bookings.edit", "activity": "bookings.view",
    "start": "submissions.fill", "forms": "submissions.fill", "submit": "submissions.fill",
    "lookup": "submissions.fill",
    "inspections": "submissions.view", "timing_review": "bookings.review_timing",
    "begin": "submissions.fill", "start_time": "bookings.review_timing",
    "answer_fields": "submissions.view", "clear_alert": "bookings.edit",
    "count": "bookings.view", "review": "review.fill",
    "progress": "submissions.fill", "complete": "submissions.edit", "take_over": "submissions.edit",
    "give_back": "submissions.edit", "answer": "submissions.fill",
}


def _pinned_form(version, role):
    return submissions.form_for_role(version, role, "in_progress") if version else None


def _when(raw, name="client_started_at"):
    """A time from the phone: a date-time without a zone is read in the server's zone; an
    impossible one is a 400, never a 500 the phone retries for ever."""
    if not isinstance(raw, str):
        return None
    try:
        at = parse_datetime(raw)
    except ValueError:                      # looks like one, but e.g. month 13
        raise fail("INVALID", f"{name} is not a real date-time.") from None
    if at is None:
        return None
    return at if timezone.is_aware(at) else timezone.make_aware(at)


def _minutes(raw) -> int | None:
    """How late the phone saw the check-in (beta #13): whole minutes, else unknown (None)."""
    ok = isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= 100_000
    return raw if ok else None


class BookingViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                     mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = BookingSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    declared_permissions = tuple(sorted(set(ACTION_PERMISSIONS.values())))

    def get_permissions(self):
        key = ACTION_PERMISSIONS.get(self.action)
        return [perm(key)()] if key else [perm("bookings.view")()]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # the OpenAPI generator
            return Booking.objects.none()
        qs = Booking.objects.select_related(
            "last_edited_by", "released_by", "late_reviewed_by", "quick_reviewed_by",
            "last_deny__expert",
        ).prefetch_related("reschedules__by")
        key = ACTION_PERMISSIONS.get(self.action, "bookings.view")
        if key == "review.fill":        # the Review: only of bookings this person may see at all
            key = "bookings.view"
        scoped = ("bookings.view", "bookings.edit", "submissions.fill", "submissions.view")
        if key in scoped and scope_for(self.request.user, key, self.request) == "own":
            # start / submit: also a job moved away while its expert worked offline
            rule = (submissions.deliver_filter if self.action in ("start", "submit", "answer")
                    else submissions.own_filter)
            qs = qs.filter(rule(self.request.user)).distinct()
        if self.action not in ("list", "count"):
            return qs
        # only submissions this user may see, the same rule as the `inspections` action
        done = Inspection.objects.filter(booking=OuterRef("pk"), status="submitted").exclude(
            form_version__form_id__in=hidden_inspection_forms(self.request.user))
        scope = scope_for(self.request.user, "submissions.view", self.request)
        if scope is None:                           # may not see submissions at all: no time
            return self._filtered(qs).annotate(
                finished_at=Value(None, output_field=DateTimeField()))
        if scope == "own":
            done = done.filter(expert_id=self.request.user.pk)
        return self._filtered(qs).annotate(finished_at=Subquery(
            done.order_by("-submitted_at").values("submitted_at")[:1]))

    def _filtered(self, qs):
        return filtered(qs, self.request.user, self.request.query_params, self.request)

    def get_serializer_class(self):
        # one booking also says who denied it (the Assign picker's "Denied this at …")
        return BookingDetailSerializer if self.action == "retrieve" else BookingSerializer

    def create(self, request, *args, **kwargs):
        b = services.create(request.user, request.data.get("answers") or {})
        return Response(self.get_serializer(b).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        if "row_version" not in request.data:
            raise ValidationError({"row_version": "This field is required."})
        b = services.edit(request.user, self.get_object(), request.data.get("answers") or {},
                          request.data["row_version"])
        return Response(self.get_serializer(b).data)

    def destroy(self, request, *args, **kwargs):
        services.delete(request.user, self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _out(self, b):
        return Response(self.get_serializer(Booking.objects.get(pk=b.pk)).data)

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        return self._out(services.assign(request.user, self.get_object(),
                                         request.data.get("expert")))

    @action(detail=True, methods=["post"])
    def reschedule(self, request, pk=None):
        d = request.data
        return self._out(services.reschedule(request.user, self.get_object(), d.get("date"),
                                             d.get("time"), d.get("reason")))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self._out(services.cancel(request.user, self.get_object(),
                                         request.data.get("reason")))

    @action(detail=False, methods=["get"])
    def count(self, request):
        """How many bookings the list would give for the same filters, without loading them (the
        Bookings filter's counts, F-085)."""
        return Response({"count": self.get_queryset().count()})

    @action(detail=False, methods=["get"], url_path="answer-fields")
    def answer_fields(self, request):
        """Fields Bookings can be filtered by (choice and yes/no answers this person may see)."""
        from . import answers_filter
        return Response(answers_filter.fields_for(request.user, request.query_params.get("type")))

    @action(detail=True, methods=["post"], url_path="force-release")
    def force_release(self, request, pk=None):
        return self._out(services.force_release(request.user, self.get_object()))

    @action(detail=True, methods=["post"], url_path="resolve-conflict")
    def resolve_conflict(self, request, pk=None):
        # keeping the other expert's inspection hands them the booking: that is an assignment too
        if scope_for(request.user, "bookings.assign", request) is None:
            raise PermissionDenied("Resolving a conflict also needs the assign permission.")
        return self._out(submissions.resolve_conflict(request.user, self.get_object(),
                                                      request.data.get("inspection")))

    @action(detail=True, methods=["post"], url_path="timing-review")
    def timing_review(self, request, pk=None):
        """Mark one flag ({"flag": "late"} or "quick") as looked at: it leaves "Needs you"."""
        return self._out(services.review_timing(request.user, self.get_object(),
                                                request.data.get("flag")))

    @action(detail=True, methods=["post"], url_path="start-time")
    def start_time(self, request, pk=None):
        """Correct when the inspection began ({"began_at": iso, "reason": text}): between the
        check-in and the wrap-up; the reason is kept in the booking's history."""
        return self._out(services.correct_start(request.user, self.get_object(),
                                                _when(request.data.get("began_at"), "began_at"),
                                                request.data.get("reason")))

    @action(detail=True, methods=["post"], url_path="clear-alert")
    def clear_alert(self, request, pk=None):
        """Ops looked at an alert ({"code": "TYPE_CHANGE_REJECTED"}): it leaves "Needs you" and
        the timeline says who cleared it (F-221)."""
        return self._out(services.clear_alert(request.user, self.get_object(),
                                              request.data.get("code")))

    @action(detail=True, methods=["post"], url_path="change-type")
    def change_type(self, request, pk=None):
        return self._out(services.change_type(request.user, self.get_object(),
                                              request.data.get("inspection_type")))


    def _uuid(self, name):
        try:
            return uuid.UUID(str(self.request.data.get(name)))
        except ValueError as e:
            raise ValidationError({name: "A UUID is required."}) from e

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        """Start a lead with its check-in. ``form_version``, ``start_version``, ``end_version``:
        the versions the phone pinned when the expert started, kept if each was the latest
        published one at ``client_started_at`` (give or take 10 minutes); an older one is refused
        (409 ``FORM_VERSION_OLD``, Ops alerted). Left out: the latest published versions."""
        raw = request.headers.get("X-App-Version", "")
        app_version = int(raw) if raw.isdigit() else None
        started = request.data.get("client_started_at")
        b, insp = submissions.start(
            request.user, self.get_object(), self._uuid("client_uuid"),
            _when(started),
            request.data.get("inspection_type"), app_version, request.data.get("start_answers"),
            {part: request.data.get(key) for part, key in (
                ("inspection", "form_version"), ("start", "start_version"),
                ("end", "end_version"))},
            unverified_time=request.data.get("unverified_time") is True,
            late=_minutes(request.data.get("late_minutes")))
        ctx = self.get_serializer_context()
        return Response({
            "booking": BookingSerializer(Booking.objects.get(pk=b.pk), context=ctx).data,
            "inspection": InspectionSerializer(insp, context=ctx).data,
            **self._forms(insp.pinned(), request.user.role),
            "server_time": timezone.now().isoformat()})

    @extend_schema(
        request=obj("LeadAnswerBody", client_uuid=s_.UUIDField(),
                    answer=s_.ChoiceField(choices=["accept", "deny"]),
                    slot_date=s_.CharField(), slot_time=s_.CharField(),
                    answered_at=s_.DateTimeField(required=False),
                    asked_at=s_.DateTimeField(required=False),
                    reason=s_.CharField(required=False, allow_blank=True),
                    voice=s_.UUIDField(required=False),
                    voice_seconds=s_.IntegerField(required=False, min_value=1,
                                                  max_value=lead_answers.VOICE_MAX_SECONDS)),
        responses={200: BookingSerializer, 204: None})
    @action(detail=True, methods=["post"])
    def answer(self, request, pk=None):
        """The expert's Accept or Deny ({"client_uuid", "answer": "accept"|"deny", "slot_date",
        "slot_time": the time the phone showed, "answered_at", "asked_at": the ask it answers (the
        lead's answer.since), deny: "reason" and / or "voice" (a _deny_voice audio upload) with
        "voice_seconds"}). Accept answers the lead; deny 204.
        Repeating a client_uuid changes nothing."""
        d = request.data
        if d.get("answer") not in ("accept", "deny"):
            raise fail("INVALID", "answer must be accept or deny.")
        reply = lead_answers.Reply(self._uuid("client_uuid"),
                                   (str(d.get("slot_date") or ""), str(d.get("slot_time") or "")),
                                   _when(d.get("answered_at"), "answered_at"),
                                   _when(d.get("asked_at"), "asked_at"))
        if d["answer"] == "deny":
            lead_answers.deny(request.user, self.get_object(), reply, lead_answers.DenyReason(
                d.get("reason"), d.get("voice"), d.get("voice_seconds")))
            return Response(status=status.HTTP_204_NO_CONTENT)
        return self._out(lead_answers.accept(request.user, self.get_object(), reply))

    @action(detail=True, methods=["post"])
    def begin(self, request, pk=None):
        """The expert tapped "Start inspection" after the check-in ({"client_began_at": iso,
        "unverified_time": bool}). Repeating it changes nothing."""
        b = submissions.begin(request.user, self.get_object(),
                              _when(request.data.get("client_began_at"), "client_began_at"),
                              request.data.get("unverified_time") is True)
        return Response({
            "booking": BookingSerializer(Booking.objects.get(pk=b.pk),
                                         context=self.get_serializer_context()).data,
            "server_time": timezone.now().isoformat()})

    def _forms(self, pinned, role):
        return {"form": submissions.form_for_role(pinned["inspection"], role, "in_progress"),
                # the start form (check-in) and end form (wrap-up) an inspection goes through;
                # null when the form does not use it. Pinned at start: they never change after.
                "start_form": _pinned_form(pinned["start"], role),
                "end_form": _pinned_form(pinned["end"], role)}

    @action(detail=True, methods=["get"])
    def forms(self, request, pk=None):
        """The forms the expert fills in, before the job is started (it only becomes in progress
        once the check-in is done)."""
        b = self.get_object()
        return Response(self._forms(submissions.current_versions(b), request.user.role))

    @extend_schema(request=obj("LookupAsk", part=s_.CharField(), key=s_.CharField(),
                               answers=s_.DictField()),
                   responses={200: {"type": "array",
                                    "items": {"type": "object", "additionalProperties": {}}}})
    @action(detail=True, methods=["post"])
    def lookup(self, request, pk=None):
        """What a Lookup question lists for the person filling in this booking's forms on the
        web ({"part": "start", "key": ..., "answers": the part's answers so far}); a read, sent
        as POST so the answers never go in a URL. Their own entries only, as on the phone."""
        return Response(submissions.lookup_for_filler(request.user, self.get_object(),
                                                      request.data))

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        version = request.data.get("form_version")
        b, insp = submissions.submit(
            request.user, self.get_object(), self._uuid("client_submission_uuid"),
            request.data.get("answers") or {}, version if isinstance(version, int) else None,
            _when(request.data.get("client_submitted_at"), "client_submitted_at"),
            request.data.get("unverified_time") is True)
        if request.data.get("unverified_time") is True:        # sent on every submit (F-222)
            submissions.mark_unverified_time(b, insp)
            insp.refresh_from_db()
        ctx = self.get_serializer_context()
        return Response({
            "booking": BookingSerializer(Booking.objects.get(pk=b.pk), context=ctx).data,
            "inspection": InspectionSerializer(insp, context=ctx).data,
            "server_time": timezone.now().isoformat()})

    @action(detail=True, methods=["post"])
    def progress(self, request, pk=None):
        """A progress copy of the inspection answers from the expert's phone (beta #19)."""
        insp = submissions.save_progress(request.user, self.get_object(),
                                         request.data.get("answers") or {})
        return Response({"kept": insp is not None})

    @action(detail=True, methods=["post"], url_path="take-over")
    def take_over(self, request, pk=None):
        """Ops take a half-done inspection over from the expert, before changing or completing it
        (the expert's phone can no longer send it)."""
        return self._out(submissions.take_over(request.user, self.get_object()))

    @action(detail=True, methods=["post"], url_path="give-back")
    def give_back(self, request, pk=None):
        """Undo a take-over: the expert's phone may send the inspection again."""
        return self._out(submissions.give_back(request.user, self.get_object()))

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        """Ops complete a half-done inspection for the expert (beta #19)."""
        return self._out(submissions.complete_progress(request.user, self.get_object()))

    @action(detail=True, methods=["get"])
    def activity(self, request, pk=None):
        """The booking's timeline, newest first (field keys hidden from this person left out).
        Every old / new value goes to the web only; the phone (signed in with a token) gets the
        timeline as before."""
        from apps.accounts.authentication import DeviceJWTAuthentication

        from . import activity

        phone = isinstance(request.successful_authenticator, DeviceJWTAuthentication)
        return Response(activity.for_user(self.get_object(), request.user, values=not phone))

    @extend_schema(request=obj("ReviewSave", answers=s_.DictField(), calc=s_.DictField(),
                               row_version=s_.IntegerField(), sources=s_.DictField()),
                   responses=obj("Review", open=s_.BooleanField(), version=s_.IntegerField(),
                                 answers=s_.DictField(), defaults=s_.DictField(),
                                 overrides=s_.DictField(),
                                 row_version=s_.IntegerField(), who=s_.DictField(),
                                 editable_sources=s_.ListField(child=s_.CharField()),
                                 view_only=s_.ListField(child=s_.CharField()),
                                 expert=s_.DictField()))
    @action(detail=True, methods=["get", "patch"])
    def review(self, request, pk=None):
        """Ops' Review of a completed booking (never experts: review.fill is not theirs)."""
        from . import review

        if scope_for(request.user, "bookings.view", request) is None:
            raise PermissionDenied("Seeing bookings is needed for their Review.")
        b = self.get_object()
        if request.method == "PATCH":
            if request.data.get("row_version") is None:     # None would skip the check
                raise ValidationError({"row_version": "This field is required."})
            review.save(request.user, b, request.data.get("answers") or {},
                        request.data.get("calc"), request.data["row_version"],
                        request.data.get("sources"))
        return Response(review.read(request.user, b))

    @action(detail=True, methods=["get"])
    def inspections(self, request, pk=None):
        qs = self.get_object().inspections.select_related(
            "booking", "form_version__form", "start_version__form", "end_version__form",
            "last_edited_by",
        ).exclude(form_version__form_id__in=hidden_inspection_forms(request.user))
        if scope_for(request.user, "submissions.view", request) == "own":
            qs = qs.filter(expert_id=request.user.pk)
        return Response(InspectionSerializer(qs, many=True,
                                             context=self.get_serializer_context()).data)


class InspectionDetail(generics.RetrieveUpdateAPIView):
    serializer_class = InspectionSerializer
    http_method_names = ["get", "patch", "head", "options"]
    declared_permissions = ("submissions.view", "submissions.edit")

    def get_permissions(self):
        return [perm("submissions.view", "submissions.edit")()]

    def get_queryset(self):
        qs = Inspection.objects.select_related("booking", "form_version", "last_edited_by").exclude(
            form_version__form_id__in=hidden_inspection_forms(self.request.user))
        key = "submissions.view" if self.request.method == "GET" else "submissions.edit"
        if scope_for(self.request.user, key, self.request) == "own":
            qs = qs.filter(expert_id=self.request.user.pk)
        return qs

    def partial_update(self, request, *args, **kwargs):
        if "row_version" not in request.data:
            raise ValidationError({"row_version": "This field is required."})
        insp = submissions.edit_inspection(request.user, self.get_object(),
                                           request.data.get("answers") or {},
                                           request.data["row_version"])
        return Response(InspectionSerializer(insp, context=self.get_serializer_context()).data)


class InspectionLookup(InspectionDetail):
    """GET: what a Lookup question of this inspection may pick, for Ops changing the answer
    (the phone builds the same list from its own jobs)."""
    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [perm("submissions.edit")()]

    @extend_schema(responses={200: {"type": "array",
                                    "items": {"type": "object", "additionalProperties": {}}}})
    def get(self, request, *args, **kwargs):
        return Response(submissions.lookup_options(self.get_object(), kwargs["part"],
                                                   kwargs["key"]))


class InspectionOverrides(generics.GenericAPIView):
    permission_classes = [perm("ratings.override")]
    serializer_class = InspectionSerializer
    http_method_names = ["patch", "head", "options"]

    def patch(self, request, pk):
        if "row_version" not in request.data:
            raise ValidationError({"row_version": "This field is required."})
        insp = get_object_or_404(Inspection.objects.exclude(
            form_version__form_id__in=hidden_inspection_forms(request.user)), pk=pk)
        body = {k: v for k, v in request.data.items() if k != "row_version"}
        insp = submissions.set_overrides(request.user, insp, body, request.data["row_version"])
        return Response(InspectionSerializer(insp, context=self.get_serializer_context()).data)


@extend_schema(responses=obj(  # the phone's main call: its shape must not drift (F-161)
    "SyncJobs", server_time=s_.DateTimeField(), jobs=s_.ListField(child=s_.DictField()),
    types=s_.DictField(child=s_.CharField()), forms=s_.DictField(child=s_.DictField()),
    lists=s_.DictField(child=s_.ListField(child=s_.DictField())),
    changes=s_.ListField(child=s_.DictField())))
class SyncJobs(generics.GenericAPIView):
    """The expert's jobs and everything needed to inspect them offline (see apps/bookings/sync.py).
    ``have`` lists form version ids the phone already holds; ``drafts`` the ones its open drafts
    are pinned to (sent when missing, even if no listed job uses them); ``since`` is the last
    sync's ``server_time`` (returns what Ops changed after it)."""

    permission_classes = [perm("submissions.fill")]

    def get(self, request):
        since_raw = request.query_params.get("since")
        since = parse_datetime(since_raw) if since_raw else None
        have, drafts = ([p for p in request.query_params.get(name, "").split(",") if p]
                        for name in ("have", "drafts"))
        if (since_raw and since is None) or not all(p.isdigit() for p in have + drafts):
            raise fail("INVALID_QUERY",
                       "have and drafts must be version ids, since a date-time.")
        return Response(sync.payload(request.user, {int(p) for p in have}, since,
                                     self.get_serializer_context(), {int(p) for p in drafts}))
