"""Reports (owner, 2026-12-02): templates of booking columns, downloaded as an Excel file for a
span of inspection dates. Called "exports" in code so it never mixes with the PDF reports."""
from django.apps import AppConfig


class ExportsConfig(AppConfig):
    name = "apps.exports"
    default_auto_field = "django.db.models.BigAutoField"
