"""Reacts to domain events from the layers below (forms)."""
from apps.core import tasks as core_tasks
from apps.forms.models import FormType


def on_event(name: str, payload: dict) -> None:
    if name == "form.published" and payload["form_type"] == FormType.REVIEW:
        from .tasks import recalc_reviews

        # open Reviews follow the newest Review form: their stored fees must follow it too
        core_tasks.after_commit(lambda: recalc_reviews.delay())
