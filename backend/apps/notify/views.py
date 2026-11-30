"""Notify API: the phone's push token, the bell list and read marks, and the latest app download."""
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers as s_
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Device
from apps.core.errors import CodedError
from apps.platform.schema import obj

from .models import Notification, min_app_version

LIMIT = 50


def _device_id(request):
    return request.auth.get("device_id") if hasattr(request.auth, "get") else None


class PushTokenView(APIView):
    """The phone's Firebase token, saved on this signed-in device only (never anyone else's row).
    If an earlier person's device on the same phone still holds it, pushes go only to the device
    that sent it last (tasks.push skips a device whose token a newer device holds), so their
    notices never reach whoever uses the phone now (F-061, F-141)."""

    allow_password_change_pending = True

    def post(self, request):
        device_id = _device_id(request)
        if not device_id:
            raise CodedError("NOT_A_DEVICE", "Only the app sends a push token.", 400)
        token = request.data.get("token") if isinstance(request.data, dict) else None
        if not isinstance(token, str) or not 0 < len(token) <= 4096:
            raise CodedError("INVALID_TOKEN", "Send the phone's push token.", 400)
        Device.objects.filter(pk=device_id, user=request.user).update(push_token=token,
                                                                    push_token_at=timezone.now())
        return Response(status=204)


def _row(n: Notification) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body,
            "booking": str(n.booking_id) if n.booking_id else None,
            "created_at": n.created_at, "read": n.read_at is not None}


@extend_schema(responses=obj("Notifications", unread=s_.IntegerField(),
                             results=s_.ListField(child=s_.DictField())))
class NotificationsView(APIView):
    """The bell: the person's latest notifications, newest first, and how many are unread."""

    def get(self, request):
        mine = Notification.objects.filter(user=request.user)
        return Response({"unread": mine.filter(read_at__isnull=True).count(),
                         "results": [_row(n) for n in mine.order_by("-created_at")[:LIMIT]]})


class ReadView(APIView):
    """Mark some ({"ids": [...]}) or all ({"all": true}) of your notifications read."""

    def post(self, request):
        body = request.data if isinstance(request.data, dict) else {}
        mine = Notification.objects.filter(user=request.user, read_at__isnull=True)
        ids = body.get("ids")
        if body.get("all") is not True:
            if not isinstance(ids, list) or not all(type(i) is int for i in ids):
                raise CodedError("INVALID_IDS", "Send the ids to mark read, or all: true.", 400)
            mine = mine.filter(pk__in=ids)
        mine.update(read_at=timezone.now())
        return Response({"unread": Notification.objects.filter(
            user=request.user, read_at__isnull=True).count()})


def _latest():
    from .models import AppRelease

    return AppRelease.objects.order_by("-version_code").first()


@extend_schema(responses=obj(
    "AppLatest", version_code=s_.IntegerField(allow_null=True), version_name=s_.CharField(
        required=False), size=s_.IntegerField(required=False), sha256=s_.CharField(
        required=False), notes=s_.ListField(child=s_.CharField(), required=False),
    url=s_.CharField(required=False), min_version=s_.IntegerField()))
class AppLatestView(APIView):
    """What the phone needs to offer an update: the newest build, its checksum, and the oldest
    version still allowed to start jobs."""

    allow_password_change_pending = True

    def get(self, request):
        from apps.media import storage

        r = _latest()
        if r is None:
            return Response({"version_code": None, "min_version": min_app_version()})
        return Response({"version_code": r.version_code, "version_name": r.version_name,
                         "size": r.size, "sha256": r.sha256,
                         "notes": [x for x in r.notes.splitlines() if x.strip()],
                         "url": storage.presign_get(r.file_key, f"vayu-{r.version_name}.apk"),
                         "min_version": min_app_version()})


class AppDownloadView(APIView):
    """The download link (public: the /welcome pages' button): sends the browser to the newest APK.
    Nothing in the APK is secret (the code is public) and the app still needs a sign-in; the link
    it sends to expires in an hour. Rate-limited like the other public pages."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    def get(self, request):
        from django.http import HttpResponseRedirect

        from apps.media import storage

        r = _latest()
        if r is None:
            raise CodedError("NO_APP", "No app build has been published yet.", 404)
        return HttpResponseRedirect(storage.presign_get(r.file_key, f"vayu-{r.version_name}.apk"))


# ---- notices (notices.py) ----

class NoticesView(APIView):
    """Your notices: live ones first (most important first), then ones ended in the last 30 days."""

    def get(self, request):
        from . import notices

        return Response({"results": notices.for_user(request.user)})


class NoticeMarkView(APIView):
    """POST notices/<id>/seen when the app first shows it; notices/<id>/done for × or Got it."""

    def post(self, request, pk: int, what: str):
        from . import notices

        if not notices.mark(request.user, pk, done=what == "done"):
            raise CodedError("NOT_FOUND", "No such notice for you.", 404)
        return Response(status=204)


class NoticeSerializer(s_.Serializer):
    level = s_.ChoiceField(["info", "important", "urgent"])
    title = s_.CharField(max_length=60)
    body = s_.CharField(max_length=400)
    audience = s_.ChoiceField(["all", "expert", "ops"])
    cities = s_.ListField(child=s_.CharField(max_length=64), required=False, default=list)
    excluded = s_.ListField(child=s_.IntegerField(), required=False, default=list,
                            max_length=500)
    starts_at = s_.DateTimeField()
    ends_at = s_.DateTimeField()
    push = s_.BooleanField(required=False, default=False)

    def validate_cities(self, value):
        from apps.forms.models import MasterListItem

        value = list(dict.fromkeys(value))
        known = set(MasterListItem.objects.filter(list__key="city", key__in=value)
                    .values_list("key", flat=True))
        if unknown := [c for c in value if c not in known]:
            raise s_.ValidationError(f"Not in the City list: {', '.join(unknown)}.")
        return value

    def validate_excluded(self, value):
        return sorted(set(value))

    def validate(self, attrs):
        from datetime import timedelta

        from .notices import MAX_DAYS

        if attrs["ends_at"] <= attrs["starts_at"]:
            raise s_.ValidationError({"ends_at": "Until must be after From."})
        if attrs["ends_at"] <= timezone.now():
            raise s_.ValidationError({"ends_at": "Until is already over."})
        if attrs["ends_at"] - attrs["starts_at"] > timedelta(days=MAX_DAYS):
            raise s_.ValidationError({"ends_at": f"A notice shows for {MAX_DAYS} days at most."})
        # urgent always pushes; info never does
        attrs["push"] = {"urgent": True, "info": False}.get(attrs["level"], attrs["push"])
        return attrs


def _manage():
    from apps.accounts.permissions import perm

    return [perm("notices.manage")()]


class AdminNoticesView(APIView):
    """Admin: every notice with its counts (GET), or a new one (POST); a push due now goes now."""

    declared_permissions = ("notices.manage",)

    def get_permissions(self):
        return _manage()

    @extend_schema(operation_id="admin_notices_list")
    def get(self, request):
        from . import notices
        from .models import Notice

        return Response({"results": [notices.report(n) for n in
                                     Notice.objects.select_related("created_by")
                                     .order_by("-starts_at")[:100]]})

    def post(self, request):
        from apps.accounts import audit

        from . import notices
        from .models import Notice

        data = NoticeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        n = Notice.objects.create(created_by=request.user, **data.validated_data)
        audit.record(request.user, "notice.create", "notice", n.pk,
                     f"Notice \"{n.title}\" ({n.level}) for {n.audience}"
                     + (f" in {', '.join(n.cities)}" if n.cities else ""))
        from apps.core import tasks as core_tasks

        core_tasks.after_commit(notices.push_due)
        return Response(notices.report(n), status=201)


class AdminNoticeView(APIView):
    """Admin: one notice, with the names of the people who haven't read it yet."""

    declared_permissions = ("notices.manage",)

    def get_permissions(self):
        return _manage()

    def get(self, request, pk: int):
        from . import notices
        from .models import Notice

        n = Notice.objects.filter(pk=pk).first()
        if n is None:
            raise CodedError("NOT_FOUND", "No such notice.", 404)
        from apps.accounts.models import User

        left_out = sorted(u.shown_name for u in User.objects.filter(pk__in=n.excluded))
        return Response({**notices.report(n), "waiting": notices.waiting(n), "left_out": left_out})


class AdminNoticeEndView(APIView):
    """Admin: end a live or scheduled notice now; it disappears from everyone's app."""

    declared_permissions = ("notices.manage",)

    def get_permissions(self):
        return _manage()

    def post(self, request, pk: int):
        from apps.accounts import audit

        from . import notices
        from .models import Notice

        n = Notice.objects.filter(pk=pk).first()
        if n is None:
            raise CodedError("NOT_FOUND", "No such notice.", 404)
        if not notices.withdraw(n):
            raise CodedError("NOT_LIVE", "That notice has already ended.", 409)
        audit.record(request.user, "notice.end", "notice", pk, "Notice ended early")
        return Response(notices.report(Notice.objects.get(pk=pk)))


class AdminNoticeReachView(APIView):
    """Admin: how many people a notice for this audience and these cities would reach."""

    declared_permissions = ("notices.manage",)

    def get_permissions(self):
        return _manage()

    def get(self, request):
        from . import notices

        audience = request.query_params.get("audience", "all")
        if audience not in notices.ROLES:
            raise CodedError("INVALID_AUDIENCE", "Audience is all, expert or ops.", 400)
        cities = [c for c in request.query_params.get("cities", "").split(",") if c]
        excluded = [int(x) for x in request.query_params.get("excluded", "").split(",")
                    if x.isdigit()]
        return Response({"people": notices.people(audience, cities, excluded).count()})
