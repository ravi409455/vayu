"""`manage.py publish_apk`: upload a signed release APK and offer it as the latest app version."""
import hashlib
import os

from django.core.management.base import BaseCommand, CommandError

from apps.media import storage
from apps.notify.models import AppRelease


class Command(BaseCommand):
    help = "Upload a signed release APK and offer it as the latest app version."

    def add_arguments(self, parser):
        parser.add_argument("apk")
        parser.add_argument("--version-code", type=int, required=True)
        parser.add_argument("--version-name", required=True)
        parser.add_argument("--notes", default="", help="What's new, one change per line")
        parser.add_argument("--required", action="store_true",
                            help="older apps may finish started work but not start a new lead")

    def handle(self, apk, version_code, version_name, notes, required=False, **_):
        if not os.path.isfile(apk) or not apk.endswith(".apk"):
            raise CommandError(f"Not an APK file: {apk}")
        latest = AppRelease.objects.order_by("-version_code").first()
        if latest and version_code <= latest.version_code:
            raise CommandError(f"Version code must be above {latest.version_code}.")
        digest = hashlib.sha256()
        with open(apk, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
        key = f"app/vayu-{version_code}.apk"
        storage.upload_file(apk, key, "application/vnd.android.package-archive")
        AppRelease.objects.create(version_code=version_code, version_name=version_name,
                                  file_key=key, size=os.path.getsize(apk),
                                  sha256=digest.hexdigest(), notes=notes.replace("\\n", "\n"),
                                  required=required)
        from apps.accounts import audit

        audit.record(None, "app.publish", "app_release", version_code,         # F-232
                     f"Published Vayu {version_name} ({version_code})"
                     + (", a required update" if required else ""))
        told = tell_old_phones(version_code, version_name, notes, required)
        self.stdout.write(f"Published Vayu {version_name} ({version_code})"
                          + (": a required update." if required else ".")
                          + f" Update push to {told} people.")


def tell_old_phones(code: int, name: str, notes: str, required: bool) -> int:
    """One push to each person with a signed-in phone below this build (a phone that never said
    its build is older than the build that started saying it)."""
    from apps.accounts.models import Device
    from apps.notify.handlers import _send

    users = set()
    for user_id, seen in Device.objects.filter(
            revoked_at__isnull=True, user__is_active=True).exclude(push_token="").values_list(
            "user_id", "app_version"):
        if not (seen.isdigit() and int(seen) >= code):
            users.add(user_id)
    first = next((x.strip() for x in notes.replace("\\n", "\n").splitlines() if x.strip()), "")
    if required:
        title, body = f"Update Vayu to {name}", ("Needed before your next lead. Leads you "
                                                 "started can still be finished.")
    else:
        title, body = f"Vayu {name} is ready", first or "Tap to update."
    _send(sorted(users), None, "update", title, body)
    return len(users)
