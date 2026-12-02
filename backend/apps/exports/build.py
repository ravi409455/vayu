"""A report for a span of inspection dates: the template's bookings, one row each, written to a
formatted Excel file (bold frozen header, filter arrows, fitted widths, real dates, ₹ as numbers,
a Total row for number and money columns)."""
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

from .columns import Names, Values, catalog, cell, file_links
from .models import ReportTemplate

MAX_DAYS = 366                    # one download covers at most a year (owner, 2026-12-02)
MAX_WIDTH = 50                    # characters: a long answer wraps instead of a huge column
FORMATS = {"date": "dd-mm-yyyy", "datetime": "dd-mm-yyyy hh:mm AM/PM",
           "money": '"₹"#,##0', "money_paise": '"₹"#,##0.00', "number": "#,##0.##"}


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
    """(the columns this person gets, each booking's cells), sorted as the template says."""
    choices = catalog(user)
    cols = [c for c in t.columns if c["ref"] in choices]
    values = Values(user, found)
    raw = [[values.raw(b, c["ref"]) for c in cols] for b in found]
    links = file_links([r[i] for r in raw for i, c in enumerate(cols) if c["type"] == "links"])
    names = Names()
    out = [[cell(c["type"], choices[c["ref"]].field, r[i], names, links)
            for i, c in enumerate(cols)] for r in raw]
    for ref in reversed(t.sort or []):                    # the last key first: a stable sort
        i = next((n for n, c in enumerate(cols) if c["ref"] == ref), None)
        if i is not None:
            out.sort(key=_by(i))
    return cols, out


def _by(i: int) -> Callable[[list[Any]], tuple[bool, Any]]:
    """Sort key on column [i]: empty cells last."""
    return lambda r: (r[i] is None, _sortable(r[i]))


def _sortable(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.timestamp()
    if isinstance(v, date):
        return v.toordinal()
    return v if isinstance(v, int | float) else str(v or "").lower()


def workbook(name: str, cols: list[dict], out: list[list[Any]]) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    # Excel's rules: up to 31 characters, none of []:*?/\ and no apostrophe at either end
    sheet = name.translate(str.maketrans("[]:*?/\\", "       "))[:31].strip("' ")
    ws = wb.add_worksheet(sheet or "Report")
    head = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#374151",
                          "text_wrap": True, "valign": "vcenter", "align": "center",
                          "border": 1})
    fmt = {k: wb.add_format({"num_format": v, "valign": "top"}) for k, v in FORMATS.items()}
    text = wb.add_format({"text_wrap": True, "valign": "top"})
    bold = wb.add_format({"bold": True, "top": 1})
    total_fmt = {k: wb.add_format({"bold": True, "top": 1, "num_format": FORMATS[k]})
                 for k in ("money", "money_paise", "number")}
    widths = [len(c["header"]) + 2 for c in cols]
    for i, c in enumerate(cols):
        ws.write(0, i, c["header"], head)
    for r, row in enumerate(out, start=1):
        for i, (c, v) in enumerate(zip(cols, row, strict=True)):
            kind = c["type"]
            if v is None:
                continue
            if kind in ("date", "datetime"):
                ws.write_datetime(r, i, v, fmt[kind])
                shown = 10 if kind == "date" else 19
            elif kind in ("number", "money"):
                key = "money_paise" if kind == "money" and v % 1 else kind
                ws.write_number(r, i, v, fmt[key])
                shown = len(f"{v:,.2f}") + 1
            else:
                ws.write_string(r, i, str(v), text)
                shown = max(len(x) for x in str(v).split("\n"))
            widths[i] = max(widths[i], shown + 2)
    sums = [i for i, c in enumerate(cols) if c["type"] in ("number", "money")]
    if out and sums:
        last = len(out) + 1
        if 0 not in sums:
            ws.write(last, 0, "Total", bold)
        for i in sums:
            total = sum(v for v in (row[i] for row in out) if v is not None)
            kind = cols[i]["type"]
            key = "money_paise" if kind == "money" and total % 1 else kind
            ws.write_number(last, i, total, total_fmt[key])
    for i, w in enumerate(widths):
        ws.set_column(i, i, min(w, MAX_WIDTH))
    ws.set_row(0, 30)
    ws.freeze_panes(1, 0)
    ws.autofilter(0, 0, max(len(out), 1), max(len(cols) - 1, 0))
    wb.close()
    return buf.getvalue()
