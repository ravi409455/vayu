"""Promotion: one form version (with the library items, master lists and PDF template it depends
on) leaves one environment as a JSON bundle and enters another as a DRAFT. Nothing is published
by an import, and nothing is written if anything conflicts. No ids travel: everything is matched
by key."""
from typing import Any

from django.db import transaction
from django.db.models import Max

from apps.accounts import audit
from apps.core.errors import fail

from .access import validate_access
from .fieldtypes import validate_config as validate_field_config
from .legacy import OldBundleError, upgrade_v1
from .models import (
    ENTRY_PREFIX,
    KEY_RE,
    SYSTEM_TYPES,
    EntryAction,
    Field,
    FieldKey,
    FieldType,
    Form,
    FormAsset,
    FormType,
    FormVersion,
    LibraryItem,
    MasterList,
    MasterListItem,
    OpsSee,
    Page,
    Section,
    VersionCheck,
    VersionStatus,
)
from .rules import rule_syntax_issues
from .system_fields import SYSTEM_FIELDS

SCHEMA = 2



# ------------------------------------------------------------------ export

def _field(f: Field) -> dict:
    link = f.library_item
    return {"key": f.key, "label": f.label, "helper_text": f.helper_text, "type": f.type,
            "config": f.config, "required": f.required, "required_if": f.required_if,
            "show_if": f.show_if, "visible": f.visible, "order": f.order, "access": f.access,
            "is_system": f.is_system,
            "library": {"key": link.key, "revision": f.library_revision} if link else None}


def _lists_in(definition: dict) -> set[str]:
    """Master list keys used by fields inside a library definition."""
    fields = definition.get("fields", [definition])
    return {f["config"]["list"] for f in fields
            if f.get("type") == "master_list" and f.get("config", {}).get("list")}


def export_bundle(version: FormVersion) -> dict:
    from apps.reports import transfer
    from apps.reports.models import PdfTemplate

    pages, items, lists = [], {}, set()
    for page in Page.objects.filter(version=version):
        sections = []
        for s in Section.objects.filter(page=page).select_related("library_item"):
            fields = list(Field.objects.filter(section=s).select_related("library_item"))
            for f in fields:
                if f.library_item:
                    items[(f.library_item.kind, f.library_item.key)] = f.library_item
                if f.type == "master_list":
                    lists.add(f.config.get("list", ""))
            if s.library_item:
                items[(s.library_item.kind, s.library_item.key)] = s.library_item
            link = s.library_item
            sections.append({
                "key": s.key, "title": s.title, "order": s.order, "visible": s.visible,
                "show_if": s.show_if,
                "access": s.access,
                "library": {"key": link.key, "revision": s.library_revision} if link else None,
                "fields": [_field(f) for f in fields]})
        pages.append({"title": page.title, "order": page.order, "visible": page.visible,
                      "gate": page.gate, "show_if": page.show_if,
                      "access": page.access, "sections": sections})
    library = [{"kind": i.kind, "key": i.key, "name": i.name, "definition": i.definition,
                "revision": i.revision, "archived": i.archived}
               for _, i in sorted(items.items())]
    for i in library:
        lists |= _lists_in(i["definition"])
    master_lists = [{"key": m.key, "name": m.name, "allow_typed": m.allow_typed,
                     "items": [{"key": it.key, "label": it.label, "order": it.order,
                                "archived": it.archived} for it in m.items.all()]}
                    for m in MasterList.objects.filter(key__in=lists).order_by("key")]
    template = PdfTemplate.objects.filter(form=version.form).first()
    last = template.versions.order_by("-number").first() if template else None
    return {
        "schema": SCHEMA,
        "form": {"key": version.form.key, "type": version.form.type, "name": version.form.name,
                 "inspection_type": version.form.inspection_type,
                 "submission_roles": version.form.submission_roles,
                 # a form filled on its own: its entry ID prefix and who may do what
                 **({"entry_prefix": version.form.entry_prefix,
                     "entry_access": version.form.entry_access, "ops_see": version.form.ops_see,
                     "allow_clone": version.form.allow_clone}
                    if version.form.type == FormType.ENTRY else {})},
        "version": {"rating_config": version.rating_config, "key_checks": version.key_checks,
                    "pages": pages,
                    "use_start": version.use_start, "use_end": version.use_end,
                    "checks": [{"rule": c.rule, "message": c.message, "fields": c.fields,
                                "order": c.order}
                               for c in VersionCheck.objects.filter(version=version)]},
        "library": library, "master_lists": master_lists,
        # the layout with its shared theme and parts and its pictures (logo, watermark)
        "pdf_template": transfer.export_payload(last.definition) if last else None,
        "assets": _export_assets(pages, library),
    }


def _image_ids(pages: list, library: list) -> set[str]:
    """Picture ids used by image fields (in the form itself and in library definitions)."""
    out = {f["config"].get("asset") for p in pages for s in p["sections"] for f in s["fields"]
           if f["type"] == "image"}
    for item in library:
        d = item["definition"]
        out |= {f["config"].get("asset") for f in d.get("fields", [d]) if f.get("type") == "image"}
    return {i for i in out if i}


def _export_assets(pages: list, library: list) -> dict:
    from . import assets

    ids = _image_ids(pages, library)
    return {str(a.id): assets.export(a) for a in FormAsset.objects.filter(pk__in=ids)}


def _remap_assets(b: dict, mapping: dict[str, str]) -> None:
    """Point every image field at the picture's new id on this server."""
    def fix(f):
        if f.get("type") == "image" and f.get("config", {}).get("asset") in mapping:
            f["config"]["asset"] = mapping[f["config"]["asset"]]

    for p in b["version"]["pages"]:
        for s in p["sections"]:
            for f in s["fields"]:
                fix(f)
    for item in b["library"]:
        d = item["definition"]
        for f in d.get("fields", [d]):
            fix(f)


def _import_assets(actor, b: dict) -> dict[str, str]:
    from . import assets

    payload = b.get("assets") or {}
    if not isinstance(payload, dict):
        raise fail("INVALID_BUNDLE", "The bundle's pictures are not valid.")
    return {old: str(assets.import_from_bundle(actor, p, same_as=old).id)
            for old, p in payload.items()}


# ------------------------------------------------------------------ import

def _check_shape(b: Any) -> None:
    if not isinstance(b, dict):
        raise fail("INVALID_BUNDLE", "The bundle must be a JSON object.")
    if isinstance(b.get("schema"), int) and b["schema"] > SCHEMA:
        raise fail("BUNDLE_TOO_NEW", "This bundle comes from a newer version of Vayu; upgrade "
                   "this server first.")
    form, version = b.get("form"), b.get("version")
    if (b.get("schema") not in (1, SCHEMA) or not isinstance(form, dict)
            or not isinstance(version, dict)
            or not isinstance(version.get("pages"), list)
            or not isinstance(b.get("library"), list) or not isinstance(b.get("master_lists"), list)
            or form.get("type" if b.get("schema") == SCHEMA else "kind")
            not in (FormType.values if b.get("schema") == SCHEMA else
                    ("booking", "inspection", "ops"))
            or not all(isinstance(form.get(k), str) and form[k] or k == "inspection_type"
                       for k in ("key", "name"))):
        raise fail("INVALID_BUNDLE", "This is not a valid Vayu form bundle.")
    known = {(i.get("kind"), i.get("key")) for i in b["library"] if isinstance(i, dict)}
    for p in version["pages"]:
        for s in p.get("sections", []):
            links = [s.get("library")] + [f.get("library") for f in s.get("fields", [])]
            for link in links:
                kind = "section" if link is s.get("library") else "field"
                if link and (kind, link.get("key")) not in known:
                    raise fail("INVALID_BUNDLE", f"Library item '{link.get('key')}' is missing "
                               "from the bundle.")


def _check_content(b: dict) -> None:
    """Same checks as the normal editing paths: a bundle is not a way around them."""
    from apps.reports.definition import validate_definition
    from apps.scoring.engine import validate_config as validate_rating

    def rules(*pairs):
        for name, rule in pairs:
            if rule_syntax_issues(rule, name):
                raise ValueError(f"{name} is not a valid rule.")

    def field(f):
        if f["type"] not in FieldType.values or not KEY_RE.fullmatch(f["key"]):
            raise ValueError(f"Field '{f['key']}' has an invalid key or type.")
        validate_field_config(f["type"], f["config"])
        validate_access(f["access"])
        rules(("show_if", f["show_if"]), ("required_if", f["required_if"]))

    try:
        if not KEY_RE.fullmatch(b["form"]["key"]):
            raise ValueError("Invalid form key.")
        validate_rating(b["version"].get("rating_config", {}))
        from apps.scoring.keychecks import validate as validate_key_checks

        validate_key_checks(b["version"].get("key_checks", []))
        roles = b["form"].get("submission_roles", ["expert", "ops"])
        if not isinstance(roles, list) or set(roles) - {"expert", "ops"}:
            raise ValueError("submission_roles may only name expert and ops.")
        if not all(isinstance(b["version"].get(k, True), bool) for k in ("use_start", "use_end")):
            raise ValueError("use_start and use_end must be true or false.")
        seen_sections: set = set()
        for p in b["version"]["pages"]:
            if not isinstance(p.get("gate", False), bool):
                raise ValueError("A page's gate must be true or false.")
            validate_access(p["access"])
            rules(("page.show_if", p["show_if"]))
            for s in p["sections"]:
                if s.get("key") and not KEY_RE.fullmatch(s["key"]):
                    raise ValueError(f"Section '{s['title']}' has an invalid key.")
                if s.get("key"):
                    if s["key"] in seen_sections:
                        raise ValueError(f"Two sections share the key '{s['key']}'.")
                    seen_sections.add(s["key"])
                validate_access(s["access"])
                rules(("section.show_if", s["show_if"]))
                for f in s["fields"]:
                    field(f)
        for c in b["version"].get("checks", []):
            rules(("check.rule", c["rule"]))
        for it in b["library"]:
            if it["kind"] == "field":
                field({"key": "lib_field", "access": {}, "show_if": None, "required_if": None,
                       "config": {}, **it["definition"]})
        if b.get("pdf_template"):
            validate_definition(b["pdf_template"]["definition"])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise fail("INVALID_BUNDLE", f"The bundle's content is not valid: {e}") from e


def _conflicts(b: dict, existing: Form | None) -> list[str]:
    out: list[str] = []
    form = b["form"]
    if existing and existing.type != form["type"]:
        out.append(f"Form '{form['key']}' is a {existing.type} form here; the bundle's is a "
                   f"{form['type']} form.")
    if form["type"] == FormType.CUSTOM and form["inspection_type"]:
        clash = Form.objects.filter(type=FormType.CUSTOM, is_active=True,
                                    inspection_type=form["inspection_type"])
        if existing:
            clash = clash.exclude(pk=existing.pk)
        other = clash.first()
        if other is not None:
            out.append(f"The inspection type '{form['inspection_type']}' is already handled by "
                       f"form '{other.key}'.")
    if form["type"] == FormType.ENTRY and existing is None:
        prefix = form.get("entry_prefix")
        other = Form.objects.filter(type=FormType.ENTRY, entry_prefix=prefix).first() \
            if isinstance(prefix, str) and ENTRY_PREFIX.fullmatch(prefix) else None
        if not isinstance(prefix, str) or not ENTRY_PREFIX.fullmatch(prefix):
            out.append("A form filled on its own needs an entry ID prefix of 2 to 4 capital "
                       "letters.")
        elif other is not None:
            out.append(f"The entry ID prefix '{prefix}' is used by form '{other.key}' here; "
                       "import it as a copy with another prefix.")
    if existing:
        reserved = dict(FieldKey.objects.filter(form=existing).values_list("key", "type"))
        for p in b["version"]["pages"]:
            for s in p["sections"]:
                for f in s["fields"]:
                    if reserved.get(f["key"], f["type"]) != f["type"]:
                        out.append(f"Field '{f['key']}' was used before as {reserved[f['key']]}; "
                                   f"the bundle has {f['type']}.")
    for it in b["library"]:
        have = LibraryItem.objects.filter(kind=it["kind"], key=it["key"]).first()
        if have and it["kind"] == "field" and have.definition.get("type") != \
                it["definition"].get("type"):
            out.append(f"Library field '{it['key']}' exists with type "
                       f"{have.definition.get('type')}; the bundle has "
                       f"{it['definition'].get('type')}.")
    return out


def _import_lists(b: dict, notes: list[str]) -> int:
    created = 0
    for m in b["master_lists"]:
        ml, _ = MasterList.objects.get_or_create(
            key=m["key"], defaults={"name": m["name"], "allow_typed": m.get("allow_typed", False)})
        for it in m["items"]:
            item, made = MasterListItem.objects.get_or_create(
                list=ml, key=it["key"], defaults={"label": it["label"], "order": it["order"],
                                                  "archived": it["archived"]})
            created += made
            if not made and item.label != it["label"]:
                notes.append(f"List {m['key']}/{it['key']}: kept label '{item.label}' "
                             f"(bundle has '{it['label']}').")
    return created


def _import_library(b: dict, notes: list[str]) -> tuple[dict, int]:
    items, created = {}, 0
    for it in b["library"]:
        obj = LibraryItem.objects.filter(kind=it["kind"], key=it["key"]).first()
        if obj is None:
            obj = LibraryItem.objects.create(kind=it["kind"], key=it["key"], name=it["name"],
                                             definition=it["definition"], revision=it["revision"],
                                             archived=it["archived"])
            created += 1
        elif obj.definition != it["definition"]:
            notes.append(f"Library {it['kind']} '{it['key']}' already exists here with different "
                         f"content (revision {obj.revision} vs the bundle's {it['revision']}); "
                         "kept it. Accept updates in the draft if you want the newer one.")
        items[(it["kind"], it["key"])] = obj
    return items, created


def _is_system(version, f: dict) -> bool:
    """Only the platform's own fields are system fields; a bundle cannot grant that flag."""
    return any(f["key"] == spec["key"] for spec in SYSTEM_FIELDS.get(version.form.type, []))


def _build_field(version, section, f: dict, items: dict) -> None:
    link = f.get("library")
    Field(version=version, section=section, key=f["key"], label=f["label"],
          helper_text=f["helper_text"], type=f["type"], config=f["config"],
          required=f["required"], required_if=f["required_if"], show_if=f["show_if"],
          visible=f["visible"], order=f["order"], access=f["access"],
          is_system=_is_system(version, f),
          library_item=items[("field", link["key"])] if link else None,
          library_revision=link["revision"] if link else None).save()


def _as_new(b: dict, as_new: dict) -> dict:
    """The bundle as a brand-new form with this key and name (a copy, never an overwrite); a
    form filled on its own also takes a new entry ID prefix."""
    key, name = as_new.get("key"), as_new.get("name")
    if b["form"]["type"] not in (FormType.CUSTOM, FormType.ENTRY):
        raise fail("NOT_DUPLICABLE", "The booking, check-in and wrap-up forms are the only ones "
                   "of their kind, so they can't be copied.")
    key = _new_key(key, name)
    name = str(name).strip()
    if b["form"]["type"] == FormType.ENTRY:
        return {**b, "form": {**b["form"], "key": key, "name": name,
                              "entry_prefix": as_new.get("prefix")}}
    return {**b, "form": {**b["form"], "key": key, "name": name, "inspection_type": key}}


def _new_key(key: Any, name: Any) -> str:
    if not isinstance(key, str) or not KEY_RE.fullmatch(key) \
            or not isinstance(name, str) or not name.strip():
        raise fail("INVALID_BUNDLE", "A new form needs a name and a key (a-z, 0-9, _).")
    if Form.objects.filter(key=key).exists():
        raise fail("KEY_TAKEN", f"A form with the key '{key}' already exists.", 409)
    return key


def _entry_settings(form: dict) -> dict:
    """A new form filled on its own: the file's prefix (checked in _conflicts) and its access;
    anything odd there falls back to Admin only, which Admin then opens up."""
    access = form.get("entry_access")
    ops = access.get("ops") if isinstance(access, dict) else None
    ops = ops if isinstance(ops, list) and set(ops) <= set(EntryAction.values) else None
    return {"entry_prefix": form["entry_prefix"],
            "entry_access": {"ops": sorted(set(ops))} if ops is not None else {},
            "ops_see": form.get("ops_see") if form.get("ops_see") in OpsSee.values else OpsSee.ALL,
            "allow_clone": form.get("allow_clone") is True}


def import_bundle(actor, b: Any, as_new: dict | None = None) -> dict:
    """A hand-edited bundle of the wrong shape anywhere is a 400, never a 500 (F-059)."""
    try:
        return _import_bundle(actor, b, as_new)
    except (KeyError, TypeError, AttributeError) as e:
        raise fail("INVALID_BUNDLE", "This is not a valid Vayu form bundle.") from e


def _import_bundle(actor, b: Any, as_new: dict | None) -> dict:
    _check_shape(b)
    if b["schema"] == 1:
        try:
            b = upgrade_v1(b)
        except OldBundleError as e:
            raise fail("OLD_BUNDLE", str(e)) from e
    from apps.reports.models import PdfTemplate, PdfTemplateVersion

    if as_new is not None:
        b = _as_new(b, as_new)
    form_data = b["form"]
    # the booking, start and end forms are found by type; custom forms by key
    existing = (Form.objects.filter(type=form_data["type"]).first()
                if form_data["type"] in SYSTEM_TYPES
                else Form.objects.filter(key=form_data["key"]).first())
    conflicts = _conflicts(b, existing)
    if conflicts:
        raise fail("IMPORT_CONFLICTS", "This bundle conflicts with what is already here.",
                   conflicts=conflicts)
    if existing and existing.versions.filter(status=VersionStatus.DRAFT).exists():
        raise fail("DRAFT_EXISTS", "This form already has a draft; publish or discard it first.",
                   409)
    template = PdfTemplate.objects.filter(form=existing).first() if existing else None
    if template and template.versions.filter(status="draft").exists() and b.get("pdf_template"):
        raise fail("DRAFT_EXISTS", "This form's PDF template already has a draft.", 409)
    notes: list[str] = []
    with transaction.atomic():
        _remap_assets(b, _import_assets(actor, b))
        list_items = _import_lists(b, notes)
        items, library_created = _import_library(b, notes)
        _check_content(b)       # needs the lists; failure rolls all back
        form = existing or Form.objects.create(
            key=form_data["key"], type=form_data["type"], name=form_data["name"],
            inspection_type=form_data["inspection_type"],
            submission_roles=form_data.get("submission_roles", ["expert", "ops"]),
            **(_entry_settings(form_data) if form_data["type"] == FormType.ENTRY else {}))
        number = (form.versions.aggregate(n=Max("number"))["n"] or 0) + 1
        version = FormVersion.objects.create(
            form=form, number=number, rating_config=b["version"].get("rating_config", {}),
            key_checks=b["version"].get("key_checks", []),
            use_start=b["version"].get("use_start", True),
            use_end=b["version"].get("use_end", True))
        for p in b["version"]["pages"]:
            page = Page.objects.create(version=version, title=p["title"], order=p["order"],
                                       visible=p["visible"], gate=p.get("gate", False),
                                       show_if=p["show_if"],
                                       access=p["access"])
            for s in p["sections"]:
                link = s.get("library")
                section = Section.objects.create(
                    version=version, page=page, title=s["title"], order=s["order"],
                    key=s.get("key", ""),                     # older bundles: made from the title
                    visible=s["visible"], show_if=s["show_if"], access=s["access"],
                    library_item=items[("section", link["key"])] if link else None,
                    library_revision=link["revision"] if link else None)
                for f in s["fields"]:
                    _build_field(version, section, f, items)
        for c in b["version"].get("checks", []):
            VersionCheck.objects.create(version=version, rule=c["rule"], message=c["message"],
                                        fields=c["fields"], order=c["order"])
        if b.get("pdf_template") and form.type in (FormType.CUSTOM, FormType.ENTRY):
            from apps.reports import transfer

            try:
                definition, template_notes = transfer.load_payload(actor, b["pdf_template"])
            except ValueError as e:
                raise fail("INVALID_BUNDLE", f"The bundle's PDF template is not valid: {e}") from e
            notes += template_notes
            t, _ = PdfTemplate.objects.get_or_create(form=form)
            last = t.versions.order_by("-number").first()
            PdfTemplateVersion.objects.create(template=t, number=(last.number + 1) if last else 1,
                                              definition=definition)
        audit.record(actor, "form.promote_import", "form", form.id,
                     f"Imported {form.key} as draft v{number}")
    return {"form": form.id, "draft_version": version.id,
            "created": {"form": existing is None, "master_list_items": list_items,
                        "library_items": library_created},
            "notes": notes}
