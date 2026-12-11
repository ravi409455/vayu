"""What an integration can send: the picker's list of values and the filling of {{ref}} tokens.

One string syntax is used in the URL path, query, headers and body values: text with `{{ref}}`
tokens. A value that is exactly one token keeps its type; anything else becomes text."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from apps.forms.fieldtypes import NOT_VALUES

# {{ref}}; {{ref | text}} sends the value as text; {{ref | label}} as people read it (a choice's
# label, a list item's or a person's name, a date as dd-mm-yyyy), like the Excel reports
TOKEN = re.compile(
    r"\{\{\s*([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_\-]+)+)(\s*\|\s*(text|label))?\s*\}\}")
LABEL = "|label"          # a ref asked for as a label reaches `get` as "<ref>|label"


def _asked(m: re.Match[str]) -> str:
    """The ref `get` is asked for: with LABEL when the token says `| label`."""
    return m.group(1) + (LABEL if m.group(3) == "label" else "")
MAX_NODES, MAX_HEADERS, MAX_QUERY, MAX_DEPTH = 500, 20, 30, 8

GROUPS = {"booking": "Booking form", "start": "Check-in (start)", "inspection": "Inspection",
          "end": "Wrap-up (end)", "job": "Booking details", "checkin": "Check-in details",
          "result": "Results", "link": "Links", "event": "Event", "entry": "Answers",
          "record": "Entry details"}
# a form filled on its own: the entry's own facts ({{record.…}}); its answers are {{entry.<key>}}
RECORD = {"record.entry_id": ("Entry ID", "text"), "record.id": ("Internal id", "text"),
          "record.status": ("Status", "text"), "record.filled_by": ("Filled by", "text"),
          "record.submitted_at": ("Submitted at", "datetime")}
JOB = {"job.booking_id": ("Booking ID", "text"),
       "job.previous_booking_id": ("Previous Booking ID", "text"),
       "job.id": ("Internal id", "text"), "job.type": ("Inspection type", "text"),
       "job.stage": ("Stage", "text"), "job.city": ("City", "text"),
       "job.expert": ("Expert", "text"), "job.form": ("Inspection form", "text"),
       "job.created_at": ("Created at", "datetime"),
       "job.submitted_at": ("Submitted at", "datetime"), "job.revision": ("Revision", "number"),
       # timing, as Ops see it on the booking (apps.bookings.timing): None until it applies
       "job.late_minutes": ("Minutes late (arrival against the booked time)", "number"),
       "job.late": ("Arrived late (past the grace minutes)", "boolean"),
       "job.duration_minutes": ("Inspection minutes (start to finish)", "number"),
       "job.min_minutes": ("Shortest allowed inspection, in minutes", "number"),
       "job.too_quick": ("Finished too quickly", "boolean"),
       "job.link": ("Booking page in Vayu", "text")}
TIMING = {"job.late_minutes": "late_minutes", "job.late": "late",
          "job.duration_minutes": "duration_minutes", "job.min_minutes": "min_minutes",
          "job.too_quick": "quick"}
# checkin.completed: facts of that one check-in (docs/plan-checkin-event.md)
CHECKIN = {"checkin.number": ("Check-in number (1st, 2nd …)", "number"),
           "checkin.expert": ("Expert who checked in", "text"),
           "checkin.expert_phone": ("Expert's phone", "text"),
           "checkin.time": ("Check-in time (phone)", "datetime"),
           "checkin.received_at": ("Reached Vayu at", "datetime"),
           "checkin.late_minutes": ("Minutes late against the booked time", "number"),
           "checkin.unverified_time": ("Phone clock not trusted", "boolean"),
           "checkin.missing_files": ("Files still missing", "list")}
# a field's picker type; photos, videos, files, signatures and pictures are links, not values
HIDDEN = NOT_VALUES
TYPES = {"number": "number", "currency": "number", "calc": "number", "yes_no": "boolean",
         "derived": "boolean", "date": "date", "datetime": "datetime", "multi_choice": "list"}

_BASE = {"booking", "job", "event"}
_START = _BASE | {"start"}
_DONE = _START | {"inspection", "end", "result"}
_ALL = _DONE | {"zip", "pdf"}
AVAILABLE = {"booking.created": _BASE, "booking.updated": _ALL, "booking.deleted": {"event"},
             "inspection.started": _START, "checkin.completed": _START | {"checkin"},
             "inspection.submitted": _DONE,
             "media.completed": _DONE | {"zip"}, "pdf.ready": _ALL,
             "alert.conflict": _BASE, "alert.stuck_upload": _BASE}


class MissingPathValue(ValueError):
    pass


# ------------------------------------------------------------------ the picker's list

def _live(form: Any, override: dict[str, Any]) -> Any:
    from apps.bookings.submissions import latest_published

    return override[form.id] if form.id in override else latest_published(form)


def versions(form: Any, override: dict[str, Any] | None = None) -> dict[str, Any]:
    """part -> the version whose fields the picker offers (the latest published one)."""
    from apps.forms.models import Form, FormType

    override = override or {}
    booking = Form.objects.filter(type=FormType.BOOKING).first()
    out: dict[str, Any] = {"booking": _live(booking, override) if booking else None}
    if form.type == FormType.START:
        out["start"] = _live(form, override)
    if form.type == FormType.CUSTOM:
        out["inspection"] = _live(form, override)
        for part, ftype in (("start", FormType.START), ("end", FormType.END)):
            sys_form = Form.objects.filter(type=ftype).first()
            used = out["inspection"] is None or getattr(out["inspection"], f"use_{part}")
            out[part] = _live(sys_form, override) if sys_form and used else None
    return out


def _fields(version: Any) -> list[Any]:
    from apps.forms.models import Field

    if version is None:
        return []
    return list(Field.objects.filter(version=version).order_by(
        "section__page__order", "section__order", "order", "id"))


def _entry_catalogue(form: Any, event: str | None,
                     override: dict[str, Any] | None) -> list[dict[str, Any]]:
    """An entry form's values: its answers and the entry's facts (a deleted entry: its ID)."""
    out = [{"group": "event", "ref": r, "label": label, "type": t} for r, label, t in (
        ("event.name", "Event name", "text"), ("event.delivery", "Delivery id", "text"),
        ("event.time", "Event time", "datetime"))]
    if event in (None, "entry.updated"):
        out.append({"group": "event", "ref": "event.changed_fields", "label": "Changed fields",
                    "type": "list"})
    if event == "entry.deleted":
        return [*out, {"group": "record", "ref": "record.entry_id", "label": "Entry ID",
                       "type": "text"}]
    out += [{"group": "record", "ref": r, "label": label, "type": t}
            for r, (label, t) in RECORD.items()]
    out += [{"group": "entry", "ref": f"entry.{f.key}", "label": f.label,
             "type": TYPES.get(f.type, "text")}
            for f in _fields(_live(form, override or {})) if f.type not in HIDDEN]
    return out


def catalogue(form: Any, event: str | None = None,
              override: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """[{group, ref, label, type}] for this form. `event` hides what can never be filled for it;
    None lists everything (used to find values whose field has gone)."""
    from apps.forms.models import FormType

    if form.type == FormType.ENTRY:
        return _entry_catalogue(form, event, override)
    if event == "booking.deleted":
        keep = AVAILABLE[event]
    elif event is None:
        keep = _ALL
    else:
        keep = AVAILABLE.get(event, _ALL)
    if form.type == FormType.BOOKING:
        keep = keep & (_BASE | {"event"})
    if form.type == FormType.START:              # it has one event
        keep = AVAILABLE["checkin.completed"]
    vers = versions(form, override)
    out: list[dict[str, Any]] = []

    def add(group: str, ref: str, label: str, type_: str) -> None:
        out.append({"group": group, "ref": ref, "label": label, "type": type_})

    for part in ("booking", "start", "inspection", "end"):
        if part not in keep:
            continue
        for f in _fields(vers.get(part)):
            if f.type not in HIDDEN:
                add(part, f"{part}.{f.key}", f.label, TYPES.get(f.type, "text"))
    if "job" in keep:
        for ref, (label, type_) in JOB.items():
            add("job", ref, label, type_)
    else:                                     # a deleted booking: its ID only
        add("job", "job.booking_id", JOB["job.booking_id"][0], "text")
    if "checkin" in keep:
        for ref, (label, type_) in CHECKIN.items():
            add("checkin", ref, label, type_)
    if "result" in keep and vers.get("inspection") is not None:
        add("result", "result.overall", "Overall rating", "text")
        add("result", "result.average", "Average rating", "number")
        add("result", "result.ratings", "Ratings by category", "list")
        for c in (vers["inspection"].rating_config or {}).get("categories", []):
            add("result", f"result.rating.{c['key']}", f"Rating: {c['label']}", "number")
        add("result", "result.key_checks", "Key Check results", "list")
        for kc in vers["inspection"].key_checks or []:
            add("result", f"result.key_check.{kc['key']}", f"Key Check: {kc['label']}",
                {"number": "number", "date": "date"}.get(kc["type"], "text"))
        add("result", "result.defects", "Fields with defects", "list")
        add("result", "result.text", "Whole inspection as text (no photos or files)", "text")
    if "pdf" in keep and form.type == FormType.CUSTOM:
        add("link", "link.pdf", "PDF link", "text")
    if "zip" in keep and form.type == FormType.CUSTOM:
        add("link", "link.image_zip", "Image ZIP link", "text")
        add("link", "link.video_zip", "Video ZIP link", "text")
    for part in ("start", "inspection", "end"):
        if part in keep:
            for f in _fields(vers.get(part)):
                if f.type == "photo":
                    add("link", f"link.photos.{f.key}", f"{f.label} (photo links)", "list")
    add("event", "event.name", "Event name", "text")
    add("event", "event.delivery", "Delivery id", "text")
    add("event", "event.time", "Event time", "datetime")
    if event in (None, "booking.updated"):
        add("event", "event.changed_fields", "Changed fields", "list")
    if event is None or (event or "").startswith("alert."):
        add("event", "event.alert", "Alert code", "text")
    return out


# ------------------------------------------------------------------ strings with {{ref}}

def check_syntax(text: str) -> bool:
    """False when a '{{' or '}}' is left that is not a whole {{ref}}."""
    rest = TOKEN.sub("", text)
    return "{{" not in rest and "}}" not in rest


def refs_in(text: str) -> list[str]:
    return [m.group(1) for m in TOKEN.finditer(text)]


def _kc_value(kc: dict[str, Any], scores: dict[str, Any]) -> Any:
    """A Key Check's value for an integration: a number when it is a Number one that reads as a
    number, else the text."""
    text = ((scores.get("key_checks") or {}).get(kc["key"]) or {}).get("value")
    if kc["type"] == "number" and text:
        try:
            n = float(text.replace(",", ""))
            return int(n) if n.is_integer() else n
        except ValueError:
            pass
    return text


def text_of(v: Any, sep: str = ", ") -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, list):
        return sep.join(text_of(x, sep) for x in v if x is not None)
    if isinstance(v, dict):
        return json.dumps(v, separators=(",", ":"))
    return str(v)


def render(text: str, get: Callable[[str], Any], *, as_text: bool = False, sep: str = ", ",
           encode: bool = False) -> Any:
    """Fill the tokens. Exactly one token and nothing else: the value keeps its type (null when
    empty) unless `as_text`. `encode` is for the URL path: values are percent-encoded and an empty
    one is an error."""
    one = TOKEN.fullmatch(text)
    # `| text` forces text; `| label` keeps a list a list (e.g. result.defects as labels)
    as_text = as_text or bool(one and one.group(3) == "text")
    if one and not as_text and not encode:
        v = get(_asked(one))
        return None if v == "" else v

    def fill(m: re.Match[str]) -> str:
        s = text_of(get(_asked(m)), sep)
        if encode:
            if not s:
                raise MissingPathValue(m.group(1))
            return quote(s, safe="")
        return s

    out = TOKEN.sub(fill, text)
    if one and as_text and get(_asked(one)) is None:
        return None
    return out


def render_json(node: Any, get: Callable[[str], Any]) -> Any:
    """A custom body is a JSON document: every string in it is filled like any other text (a
    string that is exactly one {{ref}} becomes the value itself); other JSON stays as it is."""
    if isinstance(node, str):
        return render(node, get)
    if isinstance(node, dict):
        return {k: render_json(v, get) for k, v in node.items()}
    if isinstance(node, list):
        return [render_json(v, get) for v in node]
    return node


def json_strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in json_strings(v)]
    if isinstance(node, list):
        return [s for v in node for s in json_strings(v)]
    return []


def used_refs(integ: Any) -> set[str]:
    texts = [integ.url, *(q.get("value", "") for q in integ.query),
             *(h.get("value", "") for h in integ.headers)]
    if integ.body_mode == "custom":
        texts += json_strings(integ.body)
    return {r for t in texts for r in refs_in(t)}


def broken_refs(integ: Any, override: dict[str, Any] | None = None,
                cache: dict[Any, Any] | None = None) -> list[str]:
    """Values the integration uses whose field is not in the form's live version any more.
    [cache]: shared by a list, so each form's values are worked out once (F-089)."""
    cache = {} if cache is None else cache
    if ("refs", integ.form_id) not in cache:
        cache[("refs", integ.form_id)] = {e["ref"] for e in catalogue(integ.form, None, override)}
    have = cache[("refs", integ.form_id)]
    broken = {r for r in used_refs(integ) if r not in have}
    if integ.body_mode == "standard" and integ.include_data and integ.fields:
        if ("keys", integ.form_id) not in cache:
            from apps.forms.models import FormType

            # the parts the standard body's field list scopes (the Check-in form: its own)
            parts = ("booking", "start") if integ.form.type == FormType.START \
                else ("booking", "inspection")
            cache[("keys", integ.form_id)] = {
                f.key for v in versions(integ.form, override).items()
                if v[0] in parts for f in _fields(v[1])}
        keys = cache[("keys", integ.form_id)]
        broken |= {f"field.{k}" for k in integ.fields if k not in keys}
    return sorted(broken)


def publish_warnings(version: Any, *, published: bool) -> list[dict[str, Any]]:
    """Integrations whose values the version breaks. `published`: the version is live already,
    so "before" is the one it replaced; otherwise it is a draft that would replace the live one."""
    from apps.forms.models import VersionStatus

    from .models import Integration

    if published:
        prev = version.form.versions.filter(
            status=VersionStatus.PUBLISHED, number__lt=version.number).order_by("-number").first()
        before, after = {version.form_id: prev}, {}
    else:
        before, after = {}, {version.form_id: version}
    out = []
    for i in Integration.objects.select_related("form"):
        if not used_refs(i) and not (i.fields and i.body_mode == "standard"):
            continue
        new = sorted(set(broken_refs(i, after)) - set(broken_refs(i, before)))
        if new:
            out.append({"code": "INTEGRATION_FIELD_MISSING", "integration": str(i.id),
                        "name": i.name, "keys": new,
                        "message": f"Integration '{i.name}' uses {', '.join(new)}, which this "
                                   "version does not have; it will send nothing for it."})
    return out


# ------------------------------------------------------------------ a job's values

def sample(type_: str, ref: str) -> Any:
    if type_ == "number":
        return 42
    if type_ == "boolean":
        return True
    if type_ == "date":
        return "2026-01-15"
    if type_ == "datetime":
        return "2026-01-15T10:30:00+05:30"
    if type_ == "list":
        return ["sample 1", "sample 2"]
    return {"job.booking_id": "SAMPLE-001"}.get(ref, "sample")


class Resolver:
    """Looks up {{ref}} values for one delivery, only when a token asks for them.

    mode "send": real values. "preview": the same, but ZIP links are examples (nothing is built).
    "sample": made-up values from each value's type (a form without jobs)."""

    def __init__(self, d: Any, mode: str = "send", types: dict[str, str] | None = None) -> None:
        from apps.bookings.models import Booking

        self.d, self.mode, self.types = d, mode, types or {}
        self.booking = Booking.objects.filter(pk=d.booking_uuid).first() if d.booking_uuid else None
        # nothing of a deleted (or vanished) booking leaves except its ID
        self.limited = self.booking is None or d.event == "booking.deleted"
        self._cache: dict[str, Any] = {}
        self._insp: Any = False
        self._names: Any = None                 # forms.labels.Names, loaded at the first | label
        self._fields: dict[str, Any] = {}       # part -> {key: question}, read once per part
        self._timing: Any = None                # timing.flags, worked out once
        # a check-in's delivery, or the Test button of a check-in integration
        integ = getattr(d, "integration", None)
        self.checkin = "checkin.completed" in (d.event, getattr(integ, "event", None))
        # an entry's delivery: its entry, as it is now (none once deleted)
        self.entry: Any = None
        if str(d.event).startswith("entry.") and d.event != "entry.deleted" \
                and d.context.get("entry"):
            from apps.entries.models import Entry

            self.entry = Entry.objects.filter(pk=d.context["entry"]) \
                .select_related("created_by").first()

    def get(self, ref: str) -> Any:
        if ref not in self._cache:
            v = self._get(ref)
            self._cache[ref] = None if v == "" else v
        return self._cache[ref]

    def _booking(self) -> Any:
        assert self.booking is not None  # noqa: S101 - callers run only while the booking exists
        return self.booking

    def inspection(self) -> Any:
        if self._insp is False and self.checkin and self.booking:
            # that check-in's own inspection (a 2nd check-in sends its own answers and expert);
            # a preview names none: the newest one with a check-in
            named = self.d.context.get("inspection")
            rows = self.booking.inspections.filter(start_version__isnull=False)
            self._insp = (rows.filter(pk=named).first() if named
                          else rows.order_by("-created_at").first())
        if self._insp is False:
            b = self.booking
            # before any submission, the running draft (inspection.started); never past a
            # conflict, where nothing counts until Ops choose
            self._insp = (b.counted_inspection() or (
                None if b.conflict else b.inspections.order_by("-created_at").first())
            ) if b else None
        return self._insp

    def _get(self, ref: str) -> Any:
        if ref.endswith(LABEL):
            return self._label(ref[: -len(LABEL)])
        head, _, rest = ref.partition(".")
        if head == "event":
            return self._event(rest)
        if self.mode == "sample":
            return sample(self.types.get(ref, "text"), ref)
        if head in ("entry", "record"):
            return self._entry(head, rest)
        if self.limited:
            return self.d.booking_ref if ref == "job.booking_id" else None
        if head == "job":
            return self._job(rest)
        if head == "booking":
            return self._booking().answers.get(rest)
        if head in ("start", "inspection", "end"):
            return self._answer(head, rest)
        if head == "result":
            return self._result(rest)
        if head == "checkin":
            return self._checkin(rest)
        if head == "link":
            return self._link(rest)
        return None

    def _entry(self, head: str, name: str) -> Any:
        e = self.entry
        if e is None:                         # deleted, or gone: its ID only
            return self.d.context.get("entry_id") if f"{head}.{name}" == "record.entry_id" \
                else None
        if head == "entry":
            return e.answers.get(name)
        return {"entry_id": e.entry_id, "id": str(e.id), "status": e.status,
                "filled_by": e.created_by.shown_name,
                "submitted_at": e.submitted_at.isoformat() if e.submitted_at else None}.get(name)

    def _event(self, name: str) -> Any:
        d = self.d
        return {"name": d.event, "delivery": str(d.id), "time": d.created_at.isoformat(),
                "changed_fields": d.context.get("changed_keys"),
                "alert": d.context.get("alert")}.get(name)

    def _job(self, name: str) -> Any:
        b, insp = self._booking(), None
        if f"job.{name}" in TIMING:
            from apps.bookings import timing

            if self._timing is None:
                f = timing.flags(b, timing.config())
                # unknown before the arrival / the finish (as the Review reads them)
                f["late"] = f["late"] if b.late_minutes is not None else None
                f["quick"] = f["quick"] if b.duration_minutes is not None else None
                self._timing = f
            return self._timing[TIMING[f"job.{name}"]]
        if name == "link":
            from django.conf import settings

            return f"{settings.PUBLIC_BASE_URL}/booking/{b.id}"
        if name == "previous_booking_id":
            return (self.d.context.get("booking_id_change") or [None])[0]
        if name == "submitted_at":
            insp = self.inspection()
            return insp.submitted_at.isoformat() if insp and insp.submitted_at else None
        if name == "revision":
            return self.d.context.get("revision")
        if name == "expert":
            return (b.assigned_expert.name or b.assigned_expert.username) if b.assigned_expert \
                else None
        if name == "created_at":
            return b.created_at.isoformat()
        if name == "form":
            insp = self.inspection()
            return f"{insp.form_version.form.name} v{insp.form_version.number}" if insp else None
        return {"booking_id": b.booking_id, "id": str(b.id), "type": b.inspection_type,
                "stage": b.stage, "city": b.city}.get(name)

    def _checkin(self, name: str) -> Any:
        from apps.bookings import timing

        insp, ctx = self.inspection(), self.d.context
        if name == "number":
            return ctx.get("number")
        if name == "missing_files":
            return ctx.get("missing", [])
        if insp is None:
            return None
        if name == "late_minutes":
            booked = timing.slot(self._booking())
            # the check-in moment Start stored (timing.moment): the same minutes Ops see
            at = insp.checked_in_at or insp.created_at
            return round((at - booked).total_seconds() / 60) if booked else None
        return {"expert": insp.expert.shown_name, "expert_phone": insp.expert.phone or None,
                "time": insp.client_started_at.isoformat() if insp.client_started_at else None,
                "received_at": insp.created_at.isoformat(),
                "unverified_time": insp.unverified_time}.get(name)

    def part(self, name: str) -> dict[str, Any]:
        """One part's answers as stored ("booking" or a form part), for the standard body."""
        if self.mode == "sample":
            return {r.split(".", 1)[1]: sample(t, r) for r, t in self.types.items()
                    if r.startswith(name + ".")}
        if name == "booking":         # only built while the booking exists (build_payload)
            return dict(self._booking().answers)
        insp = self.inspection()
        return dict((insp.answers.get(name) or {}) if insp else {})

    def photo_refs(self, part: str) -> list[str]:
        """link.photos.<key> for each photo field of a part of this delivery's inspection."""
        from apps.forms.models import Field

        if self.mode == "sample":
            return [r for r in self.types if r.startswith("link.photos.")]
        insp = None if self.limited else self.inspection()
        version = insp.pinned()[part] if insp else None
        return [f"link.photos.{k}" for k in Field.objects.filter(
            version=version, type="photo").order_by("id").values_list("key", flat=True)] \
            if version else []

    # question types whose stored value is a key or a format people do not read as it is
    NAMED = ("single_choice", "multi_choice", "master_list", "user_picker", "form_choice", "lookup",
             "gps", "date", "datetime")

    def _label(self, ref: str) -> Any:
        """An answer as people read it, as the Excel reports write it; any other value as text.
        A booking answer reads its labels from the latest published booking form (bookings do
        not pin a version), as the picker does."""
        v = self.get(ref)
        if v is None:
            return None
        if ref == "result.defects" and isinstance(v, list) and self.mode != "sample":
            # the questions with a defect answer, by their labels
            return [getattr(self._field(*(str(r).split(".", 1) + [""])[:2]), "label", r)
                    for r in v] or None
        part, _, key = ref.partition(".")
        field = self._field(part, key) if self.mode != "sample" else None
        if field is None or field.type not in self.NAMED:
            return text_of(v) or None
        if self._names is None:             # every person, list item and type: once, when needed
            from apps.forms.labels import Names

            self._names = Names()
        return self._names.text(field, v) or None

    def _field(self, part: str, key: str) -> Any:
        """The question behind an answer ref (booking / start / inspection / end / entry); one
        query per part, however many defects or labels are asked for."""
        from apps.forms.models import Field

        if part not in self._fields:
            version = self._version(part)
            self._fields[part] = {f.key: f for f in Field.objects.filter(version=version)} \
                if version else {}
        return self._fields[part].get(key)

    def _version(self, part: str) -> Any:
        """The form version a part's labels come from (called once per part, by _field)."""
        if part == "booking":
            from apps.bookings.submissions import latest_published
            from apps.forms.models import Form, FormType

            form = Form.objects.filter(type=FormType.BOOKING).first()
            return latest_published(form) if form else None
        if part in ("start", "inspection", "end") and not self.limited:
            insp = self.inspection()
            return {"inspection": insp.form_version, "start": insp.start_version,
                    "end": insp.end_version}[part] if insp else None
        if part == "entry" and self.entry is not None:
            return self.entry.version
        return None

    def _answer(self, part: str, key: str) -> Any:
        insp = self.inspection()
        if insp is None:
            return None
        field = self._field(part, key)              # one query per part, not per answer
        ftype = field.type if field else None
        scores = insp.scores or {}
        if ftype == "derived":
            return scores.get("derived", {}).get(key)
        v = (insp.answers.get(part) or {}).get(key)
        if ftype == "gps" and isinstance(v, dict):
            return f"{v.get('lat')},{v.get('lng')}"
        return v

    def _result(self, name: str) -> Any:
        from apps.forms.models import Field

        insp = self.inspection()
        if name == "text":
            return self._text() if insp else None
        s = (insp.scores or {}) if insp else {}
        if not s:
            return None
        if name == "overall":
            return s.get("overall", {}).get("word")
        if name == "average":
            return s.get("overall", {}).get("average")
        if name == "defects":
            return s.get("defects", [])
        if name == "ratings":
            labels = {c["key"]: c["label"]
                      for c in (insp.form_version.rating_config or {}).get("categories", [])}
            return [{"category": labels.get(k, k), "rating": r["value"]}
                    for k, r in s.get("ratings", {}).items()]
        if name == "key_checks" and insp.form_version.key_checks:
            return [{"name": kc["label"], "value": _kc_value(kc, s)}
                    for kc in insp.form_version.key_checks]
        if name.startswith("key_check."):
            kc = next((k for k in insp.form_version.key_checks or [] if k["key"] == name[10:]),
                      None)
            return _kc_value(kc, s) if kc else None
        if name == "key_checks":                  # forms from before Key Checks were a list
            derived = s.get("derived", {})
            return [{"name": f.label, "result": derived.get(f.key)} for f in
                    Field.objects.filter(version=insp.form_version, type="derived").order_by("id")]
        if name.startswith("rating."):
            return s.get("ratings", {}).get(name[7:], {}).get("value")
        return None

    def _text(self) -> str:
        """The whole inspection as the report reads it, for an AI summary (rockwell, P4): each
        section's answered questions Ops may see and the rules show, then the results. No
        photos, videos, files or signatures (links, not values)."""
        from django.utils import timezone

        from apps.forms.access import LEVELS, levels_for
        from apps.forms.models import Field
        from apps.forms.rules import evaluate_form, spec_from_version
        from apps.reports.context import display

        insp, b = self.inspection(), self._booking()
        version, scores = insp.form_version, insp.scores or {}
        # what Ops may see on a completed booking: the system's own notes (Slack thread) and
        # anything an Admin hid from Ops never reach rockwell or the AI
        seen = levels_for(version, "ops", "completed")
        answers = {"booking": b.answers, **{p: dict(insp.answers.get(p) or {})
                                            for p in ("start", "inspection", "end")}}
        # what the rules show today, as the report decides it (reports.context)
        shown = evaluate_form(spec_from_version(version), answers,
                              timezone.localdate().isoformat()).visible
        lines = [f"Booking ID: {b.booking_id}", f"Inspection: {version.form.name}"]
        section = None
        for f in Field.objects.filter(version=version).exclude(type__in=HIDDEN) \
                .select_related("section").order_by("section__page__order", "section__order",
                                                    "order", "id"):
            if seen.get(f.key, LEVELS[0]) == LEVELS[0] or not shown.get(f.key, True):
                continue
            # choices, lists and people by their names; numbers, money, Yes/No and worked-out
            # checks as the report prints them (units, ₹, the check's own words)
            v = self.get(f"inspection.{f.key}{LABEL}") if f.type in self.NAMED else \
                display(f, self.get(f"inspection.{f.key}"))[0] or None
            if v is None:
                continue
            if f.section.title != section:
                section = f.section.title
                lines.append(f"\n{section}")
            lines.append(f"{f.label}: {text_of(v)}")
        ratings = scores.get("ratings") or {}
        checks = scores.get("key_checks") or {}
        results = [("Overall rating", self.get("result.overall")),
                   *((f"Rating: {c['label']}", f"{ratings[c['key']]['value']}/5")
                     for c in (version.rating_config or {}).get("categories", [])
                     if c["key"] in ratings),
                   *((f"Key Check: {kc['label']}", (checks.get(kc["key"]) or {}).get("value"))
                     for kc in version.key_checks or [] if kc.get("in_report", True)),
                   # forms from before Key Checks were a list: their worked-out checks
                   *((f"Key Check: {k['name']}", k["result"]) for k in
                     ([] if version.key_checks else self.get("result.key_checks") or [])),
                   ("Questions with defects", self.get(f"result.defects{LABEL}"))]
        results = [(k, text_of(v)) for k, v in results if text_of(v)]
        if results:
            lines += ["\nResults", *(f"{k}: {v}" for k, v in results)]
        return "\n".join(lines)

    def _files(self) -> set[str]:
        """The files this event may send: its inspection's (a check-in: that check-in's own),
        never another attempt's or a replaced one; none while a conflict is open."""
        from apps.bookings import checkin

        insp = self.inspection()
        if insp is None:
            return set()
        return checkin.files(insp) if self.checkin else checkin.submitted_files(insp)

    def _link(self, name: str) -> Any:
        from django.conf import settings

        from apps.core import links
        from apps.media import zips
        from apps.media.models import MediaAsset
        from apps.reports.models import Report

        b = self._booking()
        if name == "pdf":
            report = Report.objects.filter(booking=b, status="ready").first()
            return (links.url("pdf", f"booking:{b.id}") if report
                    else (f"{settings.PUBLIC_BASE_URL}/example/report.pdf"
                          if self.mode == "preview" else None))
        if name in ("image_zip", "video_zip"):
            kind = name[:5]
            if self.mode == "preview":
                return f"{settings.PUBLIC_BASE_URL}/zip/example-{kind}-link"
            z = zips.integration_zip(b, kind, self._files())
            return f"{settings.PUBLIC_BASE_URL}/zip/{zips.token_for(z.id)}" if z else None
        if name.startswith("photos."):
            # integrations get "Hide from customer" photos too (owner, 2026-11-28)
            rows = MediaAsset.objects.filter(booking=b, status="verified", kind="photo",
                                             field_key=name[7:], pk__in=self._files())
            return [links.url("file", str(a.id)) for a in rows.order_by("created_at")]
        return None
