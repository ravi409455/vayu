"""A report for a span of inspection dates: the template's bookings, one row each, written to an
Excel file: a bold frozen header (no filter arrows) and fitted widths; every cell is text, as the
app shows it (owner, 2026-12-02: converting is done in the sheet)."""
import io
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import xlsxwriter
from rest_framework.exceptions import PermissionDenied

from apps.accounts.permissions import scope_for
from apps.bookings.filters import filtered
from apps.bookings.models import Booking
from apps.bookings.submissions import own_filter
from apps.forms.labels import Names

from .columns import Values, catalog, cell, file_links
from .models import ReportTemplate

MAX_DAYS = 366                    # one download covers at most a year (owner, 2026-12-02)
MAX_WIDTH = 50                    # characters: a long answer wraps instead of a huge column


def bookings(user, t: ReportTemplate, start: date, end: date) -> list[Booking]:
    """The template's bookings inspected between the dates that this person may see, with its
    saved filters applied exactly as the bookings list applies them."""
    scope = scope_for(user, "bookings.view")
    if scope is None:                         # deny by default: no bookings, no report
        raise PermissionDenied("You may not see bookings.")
    qs = Booking.objects.select_related("assigned_expert")
    if scope != "all":
        qs = qs.filter(own_filter(user)).distinct()
    params = {**(t.filters or {}), "date_from": start.isoformat(), "date_to": end.isoformat()}
    return list(filtered(qs, user, params).order_by("inspection_date", "booking_id"))


def rows(user, t: ReportTemplate, found: list[Booking]) -> tuple[list[dict], list[list[Any]]]:
    """(the columns this person gets, each booking's cells), sorted as the template says, by the
    answers themselves (a date sorts as a date, not as its text)."""
    choices = catalog(user)
    cols = [c for c in t.columns if c["ref"] in choices]
    values = Values(user, found)
    raw = [[values.raw(b, c["ref"]) for c in cols] for b in found]
    for ref in reversed(t.sort or []):                    # the last key first: a stable sort
        i = next((n for n, c in enumerate(cols) if c["ref"] == ref), None)
        if i is not None:
            raw.sort(key=_by(i))
    files = [choices[c["ref"]].files for c in cols]
    links = file_links([r[i] for r in raw for i in range(len(cols)) if files[i]])
    names = Names()
    return cols, [[cell(files[i], choices[c["ref"]].field, r[i], names, links)
                   for i, c in enumerate(cols)] for r in raw]


def _by(i: int) -> Callable[[list[Any]], tuple[bool, Any]]:
    """Sort key on column [i]: empty cells last."""
    return lambda r: (r[i] is None, _sortable(r[i]))


def _sortable(v: Any) -> Any:
    """A stored answer as a sort key: a moment by time, a number by size, else its text (dates
    are stored as YYYY-MM-DD, so their text sorts right)."""
    if isinstance(v, datetime):
        return v.timestamp()
    return v if isinstance(v, int | float) else str(v or "").lower()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def workbook(name: str, cols: list[dict], out: list[list[Any]]) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    # Excel's rules: up to 31 characters, none of []:*?/\\ and no apostrophe at either end
    sheet = name.translate(str.maketrans("[]:*?/\\", "       "))[:31].strip("' ")
    ws = wb.add_worksheet(sheet or "Report")
    head = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#374151",
                          "text_wrap": True, "valign": "vcenter", "align": "center",
                          "border": 1})
    text = wb.add_format({"text_wrap": True, "valign": "top"})
    widths = [len(c["header"]) + 2 for c in cols]
    for i, c in enumerate(cols):
        ws.write(0, i, c["header"], head)
    for r, row in enumerate(out, start=1):
        for i, v in enumerate(row):
            if v is not None:
                ws.write_string(r, i, v, text)
                widths[i] = max(widths[i], max(len(x) for x in v.split("\n")) + 2)
    for i, w in enumerate(widths):
        ws.set_column(i, i, min(w, MAX_WIDTH))
    ws.set_row(0, 30)
    ws.freeze_panes(1, 0)
    wb.close()
    return buf.getvalue()
