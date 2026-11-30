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
