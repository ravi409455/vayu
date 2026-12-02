"""Migration 0024: old "Rating (automatic)" fields go, reports point at the Ratings tab."""
import importlib

from django.apps import apps

from apps.forms.models import Field, FieldKey, Page, Section
from apps.reports.models import SharedItem, SharedRevision


def test_old_rating_fields_are_removed_and_reports_repointed(db, make_form):
    form = make_form()
    v = form["draft_version"]["id"]
    keep = Page.objects.create(version_id=v, title="Body", order=5)
    body = Section.objects.create(version_id=v, page=keep, title="Body", key="body", order=0)
    Field.objects.create(version_id=v, section=body, key="door", label="Door", type="short_text")
    page = Page.objects.create(version_id=v, title="Ratings", order=9)
    sec = Section.objects.create(version_id=v, page=page, title="Ratings", key="ratings", order=0)
    Field.objects.create(version_id=v, section=sec, key="rating_body", label="Body rating",
                         type="rating", config={"category": "body"})
    Field.objects.create(version_id=v, section=body, key="grade", label="G", type="rating",
                         config={"category": "engine"}, order=1)
    item = SharedItem.objects.create(kind="snippet", key="cover", name="Cover", revision=1)
    rev = SharedRevision.objects.create(item=item, revision=1, content={
        "cells": [{"field": "inspection.rating_body"}, {"field": "inspection.door"}],
        "html": "<p>{{ inspection.grade }} {{ inspection.rating_body_2 }}</p>"})

    importlib.import_module("apps.forms.migrations.0024_no_rating_fields").drop(apps, None)

    assert not Field.objects.filter(type="rating").exists()
    assert not Page.objects.filter(pk=page.pk).exists()             # left empty: gone
    assert list(body.fields.values_list("key", flat=True)) == ["door"]
    assert not FieldKey.objects.filter(type="rating").exists()
    rev.refresh_from_db()
    assert rev.content == {
        "cells": [{"field": "rating.body"}, {"field": "inspection.door"}],
        "html": "<p>{{ rating.engine }} {{ inspection.rating_body_2 }}</p>"}
