from django.conf import settings
from django.db import models
from django.utils import timezone


class ReportTemplate(models.Model):
    """What a report holds: its columns, its saved bookings-list filters and its sort.

    columns: [{"ref": "review.total_fee", "header": "Total Inspection Fee"}] (every cell is text)
    filters: the bookings list's query parameters, e.g. {"stage": "completed"}
    sort: up to two column refs, rows ascending by the first, then the second."""

    name = models.CharField(max_length=120, unique=True)
    columns = models.JSONField(default=list)
    filters = models.JSONField(default=dict)
    sort = models.JSONField(default=list)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    row_version = models.PositiveIntegerField(default=0)
    last_download_at = models.DateTimeField(null=True, blank=True)
    last_download_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                         on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["name"]
