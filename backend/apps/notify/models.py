"""Bell notifications and Android app releases."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    """One line in a person's bell list. The same row is what a push shows."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="notifications")
    kind = models.CharField(max_length=20)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=300, blank=True)
    booking = models.ForeignKey("bookings.Booking", null=True, blank=True,
                                on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)
    # push outcome, for metrics (F-247): phones reached, and dead tokens dropped
    pushed = models.PositiveSmallIntegerField(default=0)
    push_failed = models.PositiveSmallIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["user", "-created_at"])]


class AppRelease(models.Model):
    """One Android build people can install. The newest row is what "Update available" offers;
    the file lives in the file store (see the publish_apk command)."""

    version_code = models.PositiveIntegerField(unique=True)
    version_name = models.CharField(max_length=40)
    file_key = models.CharField(max_length=300)
    size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    notes = models.TextField(blank=True)               # one change per line
    # a required update: an older app may finish what it started but not start a new lead
    # (database default too: the server release before this column can still add a build)
    required = models.BooleanField(default=False, db_default=False)
    created_at = models.DateTimeField(default=timezone.now)


def min_app_version() -> int:
    """The oldest build that may start new leads: the newest build published as a required
    update, or the server's own floor (MIN_APP_VERSION) when that is higher."""
    from django.conf import settings

    newest = (AppRelease.objects.filter(required=True).order_by("-version_code")
              .values_list("version_code", flat=True).first())
    return max(settings.MIN_APP_VERSION, newest or 0)


class Notice(models.Model):
    """A message an Admin writes for everyone's app (notices.py): shown at the top of the home
    screen from starts_at until ends_at, to the chosen people. Important and urgent ones stay
    until the person taps Got it; urgent ones also send a push."""

    class Level(models.TextChoices):
        INFO = "info"
        IMPORTANT = "important"
        URGENT = "urgent"

    class Audience(models.TextChoices):
        EVERYONE = "all"
        EXPERTS = "expert"
        OPS = "ops"

    title = models.CharField(max_length=60)
    body = models.CharField(max_length=400)
    level = models.CharField(max_length=10, choices=Level.choices)
    audience = models.CharField(max_length=10, choices=Audience.choices)
    cities = models.JSONField(default=list, blank=True)     # City list keys; [] = all cities
    excluded = models.JSONField(default=list, blank=True)   # user ids left out by name
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    push = models.BooleanField(default=False)
    pushed_at = models.DateTimeField(null=True, blank=True)  # set once its push went out
    # ended early by Admin (End now): withdrawn, so gone from everyone's app and bell list
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["ends_at"])]


class NoticeRead(models.Model):
    """What one person did with one notice: first shown (seen_at), closed or Got it (done_at)."""

    notice = models.ForeignKey(Notice, on_delete=models.CASCADE, related_name="reads")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    seen_at = models.DateTimeField(default=timezone.now)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["notice", "user"],
                                               name="one_read_per_notice_user")]
