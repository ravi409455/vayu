"""One filled entry form (an entry) and its change log."""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class EntryStatus(models.TextChoices):
    DRAFT = "draft"            # private to whoever made it; no entry ID yet
    SUBMITTED = "submitted"
    ARCHIVED = "archived"      # hidden from the list, read-only until restored


class Entry(models.Model):
    """[entry_id]: the form's prefix + a number, given at submit (SH0001); empty on a draft.
    [version]: the form version it was last saved on (an edit moves it to the newest).
    [archived_answers]: answers to questions a newer version dropped, never lost (owner):
    {key: {"value", "label", "version", "at"}}. [search_text]: the entry ID and the text, choice
    and list answers, for the list's search."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    form = models.ForeignKey("forms.Form", on_delete=models.PROTECT, related_name="entries")
    version = models.ForeignKey("forms.FormVersion", on_delete=models.PROTECT, related_name="+")
    entry_id = models.CharField(max_length=12, blank=True)
    status = models.CharField(max_length=10, choices=EntryStatus.choices,
                              default=EntryStatus.DRAFT)
    answers = models.JSONField(default=dict)
    archived_answers = models.JSONField(default=dict, blank=True)
    search_text = models.TextField(blank=True)
    row_version = models.PositiveIntegerField(default=0)
    last_change = models.JSONField(default=dict)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    submitted_at = models.DateTimeField(null=True, blank=True)
    last_edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                       on_delete=models.PROTECT, related_name="+")
    last_edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["entry_id"], condition=~Q(entry_id=""),
                                    name="one_entry_per_entry_id"),
            models.CheckConstraint(condition=Q(status="draft") | ~Q(entry_id=""),
                                   name="submitted_entry_has_id"),
        ]
        indexes = [models.Index(fields=["form", "status", "submitted_at"],
                                name="entry_list"),
                   models.Index(fields=["form", "created_by"], name="entry_by_maker")]


class EntryActivity(models.Model):
    """What happened to an entry, for its Changes tab. Append-only; goes with the entry.
    kind: created | submitted | edited | archived | restored | answer_archived."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="activity")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=24)
    changes = models.JSONField(default=dict)   # {key: [old, new]}, values cut like bookings'
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]


class EntryColumns(models.Model):
    """The entries-list columns one person picked for one form (owner, 2026-12-08: each person
    their own, kept on the server so they follow the person to any device). Question keys."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    form = models.ForeignKey("forms.Form", on_delete=models.CASCADE, related_name="+")
    keys = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "form"],
                                               name="one_column_choice_per_person_and_form")]
