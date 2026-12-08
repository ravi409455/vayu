"""PDFs of entries (forms filled on their own; docs/plan-custom-forms-impl.md, "Entry PDF"): the
same templates, parts and renderer as inspection reports, fed from one entry instead of a booking
and its inspection. Made fresh each time it is asked for; nothing is stored. Its values: the
entry's answers ({{entry.<question>}}) and its own facts ({{sys.entry_id}}, {{sys.filled_by}},
{{sys.submitted_at}}, {{sys.generated_at}}, {{sys.photos_url}} / {{sys.videos_url}} with their
counts). Inspection-only values (Booking ID, expert, ratings, Key Checks, verify link) are not
there."""
from typing import Any

from django.utils import timezone

from apps.core import links
from apps.forms.models import Field
from apps.forms.rules import evaluate_form, spec_from_version

from . import context, definition, render, shared
from .definition import field_ref
from .models import PdfTemplateVersion

MAIN = "entry"
KINDS = {"photos": "photo", "videos": "video"}


class EntrySource(context.Source):
    """context.Source for one entry: what the report parts read, from the entry."""

    def __init__(self, entry: Any, token: str = "") -> None:   # noqa: D107 - not a dataclass init
        self.entry, self.token, self.revision, self.main = entry, token, 0, MAIN
        self.booking = self.insp = None                         # type: ignore[assignment]
        self._values, self._hidden = None, None
        self.version = entry.version
        self.fields = {MAIN: {f.key: f for f in Field.objects.filter(version=entry.version)
                              .select_related("section__page")}}
        self.answers = {MAIN: dict(entry.answers)}
        result = evaluate_form(spec_from_version(entry.version), self.answers,
                               timezone.localdate().isoformat())
        self.visible = result.visible
        self.defects = [d.split(".", 1)[1] for d in result.defects]

    @property
    def customer_hidden(self) -> set[str]:
        if self._hidden is None:
            self._hidden = {k for k, f in self.fields[MAIN].items()
                            if f.config.get("hide_from_customer")}
        return self._hidden

    def shown(self, ref: str) -> bool:
        form, key = field_ref(ref)
        return form != MAIN or self.visible.get(key, True)

    def key_checks(self) -> dict[str, str]:
        return {}

    def ratings(self) -> dict[str, str]:
        return {}

    def data(self) -> dict:
        return {**self.answers, "_defects": [f"{MAIN}.{k}" for k in self.defects],
                "_today": timezone.localdate().isoformat()}

    def _all_values(self) -> dict:
        e = self.entry
        out: dict[str, dict] = {MAIN: {k: self.cell(f"{MAIN}.{k}").text
                                       for k in self.fields[MAIN]}}
        out["sys"] = {"entry_id": e.entry_id, "form": e.form.name,
                      "title": f"{e.entry_id} {e.form.name}",
                      "filled_by": e.created_by.shown_name,
                      "submitted_at": timezone.localtime(e.submitted_at).strftime("%d-%m-%Y %H:%M")
                      if e.submitted_at else "",
                      "generated_at": timezone.localtime().strftime("%d-%m-%Y %H:%M")}
        for link, kind in KINDS.items():
            keys = [k for k, f in self.fields[MAIN].items()
                    if f.type == kind and k not in self.customer_hidden]
            n = sum(len(self.media(f"{MAIN}.{k}")) for k in keys)
            out["sys"][f"{kind}_count"] = str(n)
            # opened through Vayu: works for the days set in Settings from when this PDF was made
            out["sys"][f"{link}_url"] = links.url("entry-zip", f"{e.id}:{kind}") if n else ""
        return out


def live_template(form: Any) -> PdfTemplateVersion | None:
    """The newest published layout of an entry form (an entry is always printed on it)."""
    return PdfTemplateVersion.objects.filter(template__form=form, status="published") \
        .order_by("-number").first()


def build(entry: Any, tv: PdfTemplateVersion, edge: int = render.PRINT_EDGE,
          d: dict | None = None) -> tuple[bytes, str]:
    """(pdf bytes, file name) of one entry on a layout ([d]: an unpublished one, the designer)."""
    d = shared.resolve(d if d is not None else tv.definition)
    src = EntrySource(entry)
    pages = context.build(src, d)
    values = src.values()
    return render.render_pdf(render.render_html(pages, d, values, edge=edge)), \
        definition.filename_for(d, values)
