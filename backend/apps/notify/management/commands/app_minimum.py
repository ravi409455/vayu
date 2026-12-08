"""`manage.py app_minimum <version code>`: which build is the required update. Older apps may
finish what they started but not start a new lead. `0`: no build is required (the way back when a
required build turns out bad). The "publish app" workflow sets it with its "Required update" tick;
this is for doing it by hand."""
from django.core.management.base import BaseCommand, CommandError

from apps.notify.models import AppRelease, min_app_version


class Command(BaseCommand):
    help = "Make one published build the required update (0: none)."

    def add_arguments(self, parser):
        parser.add_argument("version_code", type=int)

    def handle(self, version_code, **_):
        if version_code and not AppRelease.objects.filter(version_code=version_code).exists():
            raise CommandError(f"No published build has version code {version_code}: publish it "
                               "first, or nobody could update to it.")
        AppRelease.objects.exclude(version_code=version_code).update(required=False)
        AppRelease.objects.filter(version_code=version_code).update(required=True)
        from apps.accounts import audit

        audit.record(None, "app.minimum", "app_release", version_code,
                     f"Required app build set to {version_code or 'none'}")
        self.stdout.write(f"Apps older than build {min_app_version()} cannot start new leads."
                          if min_app_version() else "No app update is required.")
