"""Links that leave Vayu (a webhook's PDF link, file and ZIP download links, the links printed in
a PDF): signed by Vayu, opened through Vayu, and working for the days Admin sets on the Settings
page (owner, 2026-12-08). The age is checked when a link is opened, so a new setting applies to
links already sent. The report's verify link and QR are not these: they never expire."""
from django.conf import settings
from django.core import signing

from . import app_settings

DAY = 86400


def days() -> int:
    return int(app_settings.get("links")["days"])


def sign(kind: str, value: str) -> str:
    """A token for [value] that only [kind]'s door opens."""
    return signing.TimestampSigner(salt=f"vayu.link.{kind}").sign(value)


def unsign(kind: str, token: str) -> str | None:
    """The value, or None when the token is forged, for another door, or older than the
    setting allows."""
    try:
        return signing.TimestampSigner(salt=f"vayu.link.{kind}").unsign(
            token, max_age=days() * DAY)
    except signing.BadSignature:              # SignatureExpired is one too
        return None


def url(kind: str, value: str) -> str:
    """The public address of a link; its door is /api/v1/l/<kind>/<token> (apps.media and
    apps.reports urls)."""
    return f"{settings.PUBLIC_BASE_URL}/api/v1/l/{kind}/{sign(kind, value)}"
