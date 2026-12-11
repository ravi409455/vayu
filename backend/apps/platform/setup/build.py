"""Puts a converted spec (apps/platform/setup/clappia.py) into a form: builds a draft, publishes it.
Running it again with the same spec changes nothing; a different spec publishes a new version
(inspections already started keep theirs)."""
import json

from django.db import transaction

from apps.forms import library as form_library
from apps.forms import services as form_services
from apps.forms.formula import parse
from apps.forms.models import (
    Field,
    Form,
    FormVersion,
    LibraryItem,
    LibraryKind,
    Page,
    Section,
    VersionStatus,
)

# access too: a change of who may see or change a field is a change (2026-12-10: the Slack
# thread field's Admin access changed and setup called the forms "unchanged")
FIELD_ATTRS = ("key", "label", "type", "config", "required", "show_if", "helper_text", "access")
EMPTY_IS_NONE = ("show_if", "helper_text", "access")


def _spec_rows(spec: dict, extra: dict) -> list:
    rows: list[tuple] = []
    for p in spec["pages"]:
        for s in p["sections"]:
            rows.append(("section", p["title"], s["title"], s.get("show_if")))
            for f in s["fields"]:
                rows.append(("field",) + tuple(json.dumps(
                    f.get(a) or None if a in EMPTY_IS_NONE else f.get(a), sort_keys=True)
                    for a in FIELD_ATTRS))
    return rows + [("extra", json.dumps(extra, sort_keys=True))]


def _version_rows(v: FormVersion, extra_keys: tuple[str, ...]) -> list:
    rows: list[tuple] = []
    for p in Page.objects.filter(version=v).order_by("order", "id"):
        for s in Section.objects.filter(page=p).order_by("order", "id"):
            rows.append(("section", p.title, s.title, s.show_if))
            for f in s.fields.order_by("order", "id"):
                rows.append(("field",) + tuple(json.dumps(
                    getattr(f, a) or None if a in EMPTY_IS_NONE else getattr(f, a),
                    sort_keys=True) for a in FIELD_ATTRS))
    extra = {k: getattr(v, k) for k in extra_keys}
    return rows + [("extra", json.dumps(extra, sort_keys=True))]


def _norm(spec: dict) -> dict:
    """The spec as it will be stored (system fields keep their own type, config and rules)."""
    out = json.loads(json.dumps(spec))
    for p in out["pages"]:
        for s in p["sections"]:
            for f in s["fields"]:
                f.setdefault("show_if", None)
                f["helper_text"] = f.get("helper_text") or None
                if f.get("type") == "calc":          # stored read, as the builder saves it
                    f["config"]["ast"] = parse(f["config"]["formula"])
    return out


@transaction.atomic
def apply(admin, form: Form, spec: dict, extra: dict | None = None, force: bool = False) -> str:
    """Publish `spec` on a form that has no live version yet ("published v<n>"). A form already
    live is the Admin's: it is kept as it is ("kept") unless [force] (H-11), which publishes the
    spec as a new version from a fresh draft (live inspections keep theirs) and never takes over
    a draft the Admin has open. `extra`: version settings such as key_checks and rating_config.
    A spec field whose key is a system field of the form takes that field's place (relabelled,
    moved), keeping its locked type."""
    extra = extra or {}
    spec = _norm(spec)
    live = form.versions.filter(status=VersionStatus.PUBLISHED).order_by("-number").first()
    if live is not None and not force:
        return "kept"
    system = {f.key: f for f in Field.objects.filter(version=live, is_system=True)} if live \
        else {}
    if live is not None:
        if "rating_config" in extra:          # it goes live by section key (F-045)
            from apps.scoring.service import section_keys

            extra = {**extra, "rating_config": section_keys(live, extra["rating_config"])}
        want = _spec_rows(_with_system(spec, system), extra)
        if want == _version_rows(live, tuple(extra)):
            return "unchanged"
    draft = form.versions.filter(status=VersionStatus.DRAFT).first()
    if live is not None and draft is not None:
        raise SetupRefused(f"{form.name} has a draft open in the builder: publish or discard it "
                           "first. Nothing was changed.")
    if draft is None:
        draft = form_services.create_draft(admin, form) if live else form.versions.get()
    _fill(admin, draft, spec)
    for k, val in extra.items():
        setattr(draft, k, val)
    draft.save()
    draft.refresh_from_db()
    v = form_services.publish_version(admin, draft.id, draft.row_version)
    return f"published v{v.number}"


def _with_system(spec: dict, system: dict[str, Field]) -> dict:
    """What a system field looks like once placed: its own type/config/rules, the spec's label.
    One the spec does not place sits at the end of the first section (as _fill puts it)."""
    out = json.loads(json.dumps(spec))
    placed = {f["key"] for p in out["pages"] for s in p["sections"] for f in s["fields"]}
    first = out["pages"][0]["sections"][0]["fields"] if out["pages"] else []
    for key in sorted(set(system) - placed):
        sf = system[key]
        first.append({"key": key, "label": sf.label, "config": sf.config})
    for p in out["pages"]:
        for s in p["sections"]:
            for f in s["fields"]:
                found = system.get(f["key"])
                if found is not None:
                    cfg = found.config
                    if f["config"].get("options") and found.config.get("options") is not None:
                        cfg = {**found.config, "options": f["config"]["options"]}
                    f.update(type=found.type, config=cfg, required=found.required,
                             show_if=found.show_if, helper_text=found.helper_text or None)
    return out


class SetupRefused(Exception):
    """Something the Admin owns stands in the way of a forced re-run."""


def library(admin, lib: dict, force: bool = False) -> dict[str, int]:
    """The library sections and fields the forms link to: made when missing; one already there
    is the Admin's and is kept, unless [force]d and different (then saved as a new revision)."""
    made = {"sections": 0, "fields": 0}
    for group, kind in (("sections", LibraryKind.SECTION), ("fields", LibraryKind.FIELD)):
        for key, item in lib[group].items():
            found = LibraryItem.objects.filter(kind=kind, key=key).first()
            if found is None:
                form_library.create_item(admin, kind=kind, key=key, name=item.get("name"),
                                         definition=item["definition"])
                made[group] += 1
            elif force and found.definition != item["definition"]:
                form_library.update_item(admin, found, definition=item["definition"],
                                         revision=found.revision)
                made[group] += 1
    return made


def _fill(admin, v: FormVersion, spec: dict) -> None:
    system = {f.key: f for f in Field.objects.filter(version=v, is_system=True)}
    Field.objects.filter(version=v, is_system=False).delete()
    old_sections = list(Section.objects.filter(version=v))
    for s in old_sections:            # out of the way: the new sections keep their own keys
        Section.objects.filter(pk=s.pk).update(key=f"old_{s.pk}")
    old_pages = list(Page.objects.filter(version=v))
    placed: set[str] = set()
    for pn, p in enumerate(spec["pages"]):
        page = Page.objects.create(version=v, title=p["title"], order=1000 + pn,
                                   gate=p.get("gate", False))
        for sn, s in enumerate(p["sections"]):
            if s.get("library"):               # a library section: linked, the library's content
                item = LibraryItem.objects.get(kind=LibraryKind.SECTION, key=s["library"])
                sec = form_library.add_section(admin, page, item, link=True)
                Section.objects.filter(pk=sec.pk).update(order=sn)
                continue
            sec = Section.objects.create(version=v, page=page, title=s["title"], order=sn,
                                         show_if=s.get("show_if"), access=s.get("access") or {})
            for fn, f in enumerate(s["fields"]):
                _place(admin, v, sec, fn, f, system, placed)
    missing = set(system) - placed
    if missing:      # a system field the spec does not place: keep it on the first page
        first = Section.objects.filter(version=v, page__order=1000).order_by("order").first()
        for n, key in enumerate(sorted(missing)):
            Field.objects.filter(pk=system[key].pk).update(section=first, order=900 + n)
    for s in old_sections:
        s.delete()
    for p in old_pages:
        p.delete()
    for n, page in enumerate(Page.objects.filter(version=v).order_by("order", "id")):
        Page.objects.filter(pk=page.pk).update(order=n)


def _place(admin, v: FormVersion, sec: Section, order: int, f: dict, system: dict[str, Field],
           placed: set[str]) -> None:
    """One question of the spec in its section: a library field (linked), a system field (moved
    and relabelled), or the form's own."""
    if f.get("library"):
        item = LibraryItem.objects.get(kind=LibraryKind.FIELD, key=f["library"])
        linked = form_library.add_field(admin, sec, item, link=True)
        Field.objects.filter(pk=linked.pk).update(order=order)
        return
    sf = system.get(f["key"])
    if sf is not None:
        # required only ever added: the spec may ask for a system field the type leaves optional
        keep = {"section": sec, "order": order, "label": f["label"],
                "required": sf.required or f["required"]}
        if f["config"].get("options") and sf.config.get("options") is not None:
            keep["config"] = {**sf.config, "options": f["config"]["options"]}
        Field.objects.filter(pk=sf.pk).update(**keep)
        placed.add(sf.key)
        return
    Field.objects.create(version=v, section=sec, order=order, key=f["key"], label=f["label"],
                         type=f["type"], config=f["config"], required=f["required"],
                         show_if=f.get("show_if"), required_if=f.get("required_if"),
                         helper_text=f.get("helper_text") or "", access=f.get("access") or {})


def ensure_form(admin, *, key: str, name: str, itype: str) -> Form:
    form = Form.objects.filter(key=key).first()
    return form or form_services.create_form(admin, key=key, name=name, inspection_type=itype)


def system_form(ftype: str) -> Form:
    form_services.ensure_system_forms()
    return Form.objects.get(type=ftype)


