"""Paths whose next part is a secret code (a customer's link): one list for the access log and
Sentry, so a code never lands in either. No Django import: gunicorn.conf.py loads it."""
import re

SECRET_PATHS = ("verify", "zips", "zip", "l/pdf", "l/file", "l/entry-zip")
_ALTS = "|".join(re.escape(p) for p in SECRET_PATHS)
TOKEN = re.compile(rf"/({_ALTS})/[^/?#]+")


def mask(path: str) -> str:
    """/api/v1/l/pdf/AbC:1 -> /api/v1/l/pdf/<token>"""
    return TOKEN.sub(r"/\1/<token>", path)
