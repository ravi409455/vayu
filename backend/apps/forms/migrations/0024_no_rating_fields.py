"""Ratings live in one place: the form's Ratings tab (owner, 2026-12-02). The "Rating
(automatic)" fields that copied each category into the form are removed, with the section and
page they leave empty, and reports read `rating.<category>` in place of `inspection.<field>`."""
import json
import re

from django.db import migrations, models


def drop(apps, schema_editor):
    Field = apps.get_model("forms", "Field")
    Section = apps.get_model("forms", "Section")
    Page = apps.get_model("forms", "Page")
    rating = Field.objects.filter(type="rating")
    # ponytail: one key -> category map for every form (the setup names them rating_<category>);
    # per-form maps if two forms ever gave one key to different categories
    to = {f.key: f.config.get("category", "") for f in rating}
    if to:
        ref = re.compile(r"\binspection\.(" + "|".join(map(re.escape, to)) + r")\b")
        for model, col in ((apps.get_model("reports", "PdfTemplateVersion"), "definition"),
                           (apps.get_model("reports", "SharedRevision"), "content")):
            for row in model.objects.all():
                old = json.dumps(getattr(row, col))
                new = ref.sub(lambda m: f"rating.{to[m[1]]}", old)
                if new != old:
                    model.objects.filter(pk=row.pk).update(**{col: json.loads(new)})
    sections = set(rating.values_list("section_id", flat=True))
    pages = set(Section.objects.filter(pk__in=sections).values_list("page_id", flat=True))
    rating.delete()
    Section.objects.filter(pk__in=sections, fields__isnull=True).delete()
    Page.objects.filter(pk__in=pages, sections__isnull=True).delete()
    apps.get_model("forms", "FieldKey").objects.filter(type="rating").delete()


class Migration(migrations.Migration):

    dependencies = [
        ('forms', '0023_master_list_allow_typed'),
        ('reports', '0010_f247_history'),
    ]

    operations = [
        migrations.RunPython(drop, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='field',
            name='type',
            field=models.CharField(choices=[('single_choice', 'Single Choice'), ('multi_choice', 'Multi Choice'), ('yes_no', 'Yes No'), ('master_list', 'Master List'), ('user_picker', 'User Picker'), ('short_text', 'Short Text'), ('long_text', 'Long Text'), ('number', 'Number'), ('currency', 'Currency'), ('phone', 'Phone'), ('date', 'Date'), ('time', 'Time'), ('datetime', 'Datetime'), ('gps', 'Gps'), ('photo', 'Photo'), ('video', 'Video'), ('file', 'File'), ('signature', 'Signature'), ('form_choice', 'Form Choice'), ('image', 'Image'), ('derived', 'Derived')], max_length=20),
        ),
        migrations.AlterField(
            model_name='fieldkey',
            name='type',
            field=models.CharField(choices=[('single_choice', 'Single Choice'), ('multi_choice', 'Multi Choice'), ('yes_no', 'Yes No'), ('master_list', 'Master List'), ('user_picker', 'User Picker'), ('short_text', 'Short Text'), ('long_text', 'Long Text'), ('number', 'Number'), ('currency', 'Currency'), ('phone', 'Phone'), ('date', 'Date'), ('time', 'Time'), ('datetime', 'Datetime'), ('gps', 'Gps'), ('photo', 'Photo'), ('video', 'Video'), ('file', 'File'), ('signature', 'Signature'), ('form_choice', 'Form Choice'), ('image', 'Image'), ('derived', 'Derived')], max_length=20),
        ),
    ]
