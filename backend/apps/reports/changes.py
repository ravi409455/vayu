"""What changed since a booking's PDF was made: the "Out of date" pop-up (beta round 2, point 1).

Read from the booking's activity as this person may see it (activity.for_user hides fields they
may not see), so nothing new is stored. Each item is ready to print: the question's label, its
old and new answer as the report would show them, who and when."""
from datetime import datetime

from apps.bookings import activity
from apps.forms.models import Field

from .context import MEDIA, display

PART = {"booking": "Booking", "start": "Check-in", "inspection": "Inspection",
        "end": "Wrap-up", "review": "Review"}
# what a report shows (handlers.CHANGES); stage, schedule and the other rows are not in it
KINDS = ("edited", "inspection_edited", "ratings_changed", "key_checks_changed",
         "media_added", "media_replaced", "review_edited")
MAX_ITEMS = 50


def _text(f: Field | None, v) -> str | None:
    if v is None or v == "" or v == []:
        return None
    if f is not None and f.type in MEDIA:
        return v if isinstance(v, str) else None     # the log keeps "2 files", never the ids
    try:
        return display(f, v)[0] or str(v) if f is not None else str(v)
    except (TypeError, ValueError, KeyError):         # a value cut short by the log
        return str(v)


def _items(row: dict, field, checks: dict) -> list[dict]:
    """The lines of one activity row: one per question it changed."""
    who = {"by": row["by"]["name"] if row["by"] else "The system", "at": row["at"]}
    kind = row["kind"]
    if kind == "ratings_changed":
        return [{"part": "Ratings", "label": "Ratings", "old": None, "new": None,
                 "note": "changed", **who}]
    out = []
    if kind in ("media_added", "media_replaced"):
        for k in row["keys"]:
            part, f = field(k)
            out.append({"part": PART.get(part, part), "label": f.label if f else k,
                        "old": None, "new": None,
                        "note": "file added" if kind == "media_added" else "file replaced", **who})
        return out
    for k, (old, new) in row["changes"].items():
        if k.startswith("check."):
            out.append({"part": "Key Checks", "label": checks.get(k[6:], k[6:]),
                        "old": old or None, "new": new or None, "note": None, **who})
            continue
        part, f = field(k)
        out.append({"part": PART.get(part, part), "label": f.label if f else k,
                    "old": _text(f, old), "new": _text(f, new), "note": None, **who})
    return out


def since_report(b, user, report) -> list[dict]:
    """The changes after this report was made, newest first; [] when it is not out of date."""
    if not report.stale or report.generated_at is None:
        return []
    from apps.bookings.review import _inspection
    from apps.bookings.services import booking_form_version

    insp = _inspection(b)
    versions = {"booking": booking_form_version(), **(insp.pinned() if insp else {})}
    review = getattr(b, "review", None)
    if review is not None:
        versions["review"] = review.version
    fields: dict[tuple[str, str], Field] = {}
    for part, v in versions.items():
        for f in Field.objects.filter(version=v) if v else []:
            fields[(part, f.key)] = f
    checks = {kc["key"]: kc.get("label") or kc["key"]
              for kc in (insp.form_version.key_checks or [] if insp else [])}

    def field(key: str, part: str = "booking") -> tuple[str, Field | None]:
        if "." in key:
            part, _, key = key.partition(".")
        return part, fields.get((part, key))

    out: list[dict] = []
    for row in activity.for_user(b, user):
        if datetime.fromisoformat(row["at"]) <= report.generated_at:
            break                                    # newest first: the rest are older
        if row["kind"] in KINDS:
            out.extend(_items(row, field, checks))
        if len(out) >= MAX_ITEMS:
            break
    return out[:MAX_ITEMS]
