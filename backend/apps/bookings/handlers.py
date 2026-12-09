"""Reacts to domain events from the layers below (forms)."""
from apps.core import tasks as core_tasks
from apps.forms.models import FormType


def on_event(name: str, payload: dict) -> None:
    if name == "user.travel_changed":
        from .tasks import recalc_reviews

        # an expert's ₹ per km changed: their open Reviews' stored conveyance follows it
        expert = payload["user"]
        core_tasks.after_commit(lambda: recalc_reviews.delay(expert))
    if name == "form.published" and payload["form_type"] == FormType.REVIEW:
        from .tasks import recalc_reviews

        # open Reviews follow the newest Review form: their stored fees must follow it too
        core_tasks.after_commit(lambda: recalc_reviews.delay())
