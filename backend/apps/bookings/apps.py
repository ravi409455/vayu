"""The bookings app: a new Review form makes open Reviews work their Calculations out again."""
from django.apps import AppConfig


class BookingsConfig(AppConfig):
    name = "apps.bookings"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from apps.core import events

        from . import handlers

        events.subscribe(handlers.on_event)
