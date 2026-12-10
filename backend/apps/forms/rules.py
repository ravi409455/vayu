"""Vayu's form logic on top of JsonLogic. Semantics: /shared/rule-vectors/SCHEMA.md (normative;
the TypeScript and Kotlin adapters implement the same thing and run the same test cases)."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import jsonlogic_rs

from .fieldtypes import (
    CHOICES,
    NOT_VALUES,
    WORKED_OUT,
    AnswerError,
    ConfigError,
    clean_answer,
    is_empty,
    validate_config,
)
from .fieldtypes import SYSTEM_FILLED as TYPE_SYSTEM_FILLED
from .formula import Choice, Outcome
from .formula import evaluate as evaluate_formula
from .formula import refs as formula_refs

FORMS = ("booking", "start", "end", "inspection", "review", "timing", "settings", "entry",
         "expert")
# what Vayu itself knows about a booking's timing (bookings/timing.py), for the Review's formulas
TIMING_FACTS = {"late": "yes_no", "late_minutes": "number", "quick": "yes_no",
                "duration_minutes": "number"}
# what the Review knows of the booking's assigned expert (their profile, Admin › Users), for
# its formulas: ₹ per km for the conveyance (docs/plan-clappia-coexistence.md §2.4)
EXPERT_FACTS = {"travel_rate": "number"}
# what a check-in knows of its timing: how late the phone saw the arrival (beta #13)
CHECKIN_FACTS = {"late_minutes": "number"}
# Settings values any form's rules may read (owner, 2026-12-07): settings.<key>
SETTINGS_FACTS = {"late_grace_minutes": "number", "min_minutes_default": "number"}


def settings_facts() -> dict:
    """The values of SETTINGS_FACTS now (core/app_settings.py)."""
    from apps.core import app_settings

    timing = app_settings.get("timing")
    return {k: timing[k] for k in SETTINGS_FACTS}
# Deliberately small. Everything form logic needs (conditions, "is empty", defect counts) fits in
# these. Arithmetic other than "+" (used to count inside reduce), string and min/max operators are
# banned: the Python and JS libraries disagree on null handling there, and no form needs them.
ALLOWED_OPS = {"var", "==", "!=", "===", "!==", "<", "<=", ">", ">=", "!", "!!", "and", "or", "if",
               "in", "some", "all", "none", "filter", "reduce", "+"}
BANNED_OPS = {"missing", "missing_some", "-", "*", "/", "%", "min", "max", "cat", "substr", "map"}
ITERATING_OPS = {"some", "all", "none", "filter", "reduce"}
CHOICE_TYPES = CHOICES
SYSTEM_FILLED = TYPE_SYSTEM_FILLED
SPECIAL_VARS = {"_today", "_defects"}
# what a Calculation may use (docs/plan-review-and-calculation.md, "Values")
FORMULA_TYPES = {"number", "currency", "calc", "yes_no", "single_choice", "short_text",
                 "long_text", "phone", "date", "time", "datetime", "master_list", "form_choice",
                 "user_picker"}
MEDIA = NOT_VALUES   # not checks: a photo cannot show one (the field-type registry)


# ------------------------------------------------------------------ evaluation

def evaluate(rule: Any, data: Any) -> Any:
    """Never raises: a rule that cannot apply to the data (wrong types, nulls) yields null, the
    same as the TypeScript adapter. (jsonlogic-rs raises ValueError where json-logic-js returns a
    value; found by differential fuzzing.)"""
    try:
        return jsonlogic_rs.apply(rule, _read_by(rule, data))
    except Exception:  # noqa: BLE001
        return None
    except BaseException as e:  # a Rust panic must not take the worker down
        if type(e).__name__ == "PanicException":
            return None
        raise


def _read_by(rule: Any, data: Any) -> Any:
    """The part of [data] the rule reads: jsonlogic-rs turns all it is given into JSON on every
    call, and a form has hundreds of rules over the whole inspection's answers. All of it when a
    path is not a plain one ("", a number, worked out)."""
    if not isinstance(data, dict):
        return data
    out: dict = {}
    todo = [rule]
    while todo:
        node = todo.pop()
        if isinstance(node, list):
            todo += node
        elif isinstance(node, dict):
            for op, args in node.items():
                if op in ITERATING_OPS and isinstance(args, list):
                    todo += args[:1] + args[2:]       # the second runs on each item, not on data
                    continue
                todo.append(args)
                if op != "var":
                    continue
                path = args[0] if isinstance(args, list) and args else args
                if not isinstance(path, str) or not path:
                    return data
                root, _, rest = path.partition(".")
                if root not in data:
                    continue
                inner, key = data[root], rest.partition(".")[0]
                if not isinstance(inner, dict) or not key:
                    out[root] = inner                         # whole
                elif out.get(root) is not inner:
                    part = out.setdefault(root, {})
                    if key in inner:
                        part[key] = inner[key]
    return out


def truthy(rule: Any, data: dict) -> bool:
    return True if rule is None else bool(evaluate({"!!": [rule]}, data))


@dataclass
class Container:
    id: str
    kind: str
    parent: str | None = None
    visible: bool = True
    show_if: Any = None


@dataclass
class FieldSpec:
    key: str
    type: str
    section: str
    visible: bool = True
    show_if: Any = None
    required: bool = False
    required_if: Any = None
    options: list = field(default_factory=list)
    rule: Any = None
    photo_of: str | None = None       # a photo of this check: shown only while the check is
    tree: Any = None                  # a Calculation's formula, read (formula.py)
    decimals: int = 0                 # a Calculation's places


@dataclass
class CheckSpec:
    rule: Any
    message: str
    fields: list[str]
    id: Any = None


@dataclass
class FormSpec:
    form: str
    containers: list[Container]
    fields: list[FieldSpec]
    checks: list[CheckSpec] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> FormSpec:
        return cls(form=d["form"],
                   containers=[Container(**c) for c in d.get("containers", [])],
                   fields=[FieldSpec(**f) for f in d.get("fields", [])],
                   checks=[CheckSpec(**c) for c in d.get("checks", [])])


@dataclass
class Result:
    visible: dict[str, bool]
    required: dict[str, bool]
    errors: dict[str, str]
    derived: dict[str, Any]
    defects: list[str]
    data: dict = field(default_factory=dict)      # what the rules saw (Key Checks reuse it)
    calc: dict[str, Outcome | None] = field(default_factory=dict)  # None: the question is hidden


def _is_defect(f: FieldSpec, value: Any) -> bool:
    if f.type not in CHOICE_TYPES or value is None:
        return False
    defect_keys = {o["key"] for o in f.options if o.get("is_defect")}
    chosen = value if isinstance(value, list) else [value]
    return any(v in defect_keys for v in chosen)


def evaluate_form(spec: FormSpec, answers: dict, today: str,
                  overrides: dict | None = None, *, labels: dict | None = None,
                  calc_overrides: dict | None = None) -> Result:
    own = spec.form
    base = {f: {k: (None if is_empty(v) else v) for k, v in (answers.get(f) or {}).items()}
            for f in FORMS}
    values = {f.key: base[own].get(f.key) for f in spec.fields}
    containers = {c.id: c for c in spec.containers}

    def build_data(vis: dict[str, bool]) -> dict:
        shown = {k: (v if vis[k] else None) for k, v in values.items()}
        defects = sorted(f"{own}.{f.key}" for f in spec.fields
                         if vis[f.key] and _is_defect(f, values[f.key]))
        return {**base, own: shown, "_today": today, "_defects": defects}

    def container_visible(cid: str | None, data: dict, memo: dict[str, bool]) -> bool:
        if cid is None:
            return True
        if cid not in memo:
            c = containers[cid]
            memo[cid] = (c.visible and container_visible(c.parent, data, memo)
                         and truthy(c.show_if, data))
        return memo[cid]

    visible = {f.key: True for f in spec.fields}
    for _ in range(len(spec.fields) + len(spec.containers) + 2):
        data = build_data(visible)
        memo: dict[str, bool] = {}
        new = {f.key: f.visible and container_visible(f.section, data, memo)
               and truthy(f.show_if, data) and visible.get(f.photo_of or "", True)
               for f in spec.fields}
        if new == visible:
            break
        visible = new
    else:
        raise RuntimeError("Visibility did not settle: the form has a rule cycle.")

    data = build_data(visible)
    overrides = overrides or {}
    derived: dict[str, Any] = {}
    for f in spec.fields:
        if f.type == "derived":
            if not visible[f.key]:
                derived[f.key] = None
            elif overrides.get(f.key) is not None:
                derived[f.key] = overrides[f.key]
            else:
                derived[f.key] = truthy(f.rule, data)

    calc = _work_out(spec, visible, base, labels or {}, calc_overrides or {})
    required = {f.key: visible[f.key] and (f.required or (f.required_if is not None
                                                           and truthy(f.required_if, data)))
                for f in spec.fields}
    errors = {k: "required" for k, req in required.items() if req and values[k] is None}
    for check in spec.checks:
        if all(visible.get(k) and values.get(k) is not None for k in check.fields) \
                and not truthy(check.rule, data):
            for k in check.fields:
                errors.setdefault(k, "check_failed")
    return Result(visible=visible, required=required, errors=errors, derived=derived,
                  defects=data["_defects"], data=data, calc=calc)


def _work_out(spec: FormSpec, visible: dict[str, bool], base: dict, labels: dict,
              overrides: dict) -> dict[str, Outcome | None]:
    """Every Calculation of the form, in the order they need each other (the builder refuses
    loops). A hidden one is None and counts as empty for the others; an overwrite (Ops) wins."""
    own = spec.form
    choices = {f"{own}.{f.key}": {o["key"]: o.get("label", o["key"]) for o in f.options}
               for f in spec.fields if f.type in CHOICE_TYPES}
    choices = {**labels, **choices}

    def value(ref: str, done: dict[str, Outcome | None]) -> Any:
        form, _, key = ref.partition(".")
        key, _, deep = key.partition(".")            # deep: into a Lookup's copied answers
        if form == own and key in done:
            out = done[key]
            return out.value if out is not None else None
        v = base.get(form, {}).get(key)
        if form == own and not visible.get(key, True):
            v = None
        for step in deep.split(".") if deep else ():
            v = v.get(step) if isinstance(v, dict) else None
        if isinstance(v, list | dict):
            return None
        if v is not None and ref in choices:           # a choice, or a user by their username
            return Choice(str(v), choices[ref].get(str(v), str(v)))
        return v

    calcs = [f for f in spec.fields if f.type == "calc" and f.tree is not None]
    done: dict[str, Outcome | None] = {}
    for _ in range(len(calcs)):
        for f in calcs:
            mine = [r for r in formula_refs(f.tree) if r.startswith(own + ".")
                    and r.partition(".")[2] in {c.key for c in calcs}]
            if f.key in done or any(r.partition(".")[2] not in done for r in mine):
                continue
            if not visible[f.key]:
                done[f.key] = None
            elif overrides.get(f.key) is not None:
                done[f.key] = Outcome(value=overrides[f.key])
            else:
                done[f.key] = evaluate_formula(
                    f.tree, {r: value(r, done) for r in formula_refs(f.tree)}, f.decimals)
    return {f.key: done.get(f.key, Outcome(error="CYCLE")) for f in calcs}


# ------------------------------------------------------------------ from the database

def spec_from_version(version) -> FormSpec:
    """A published version never changes, so its spec is kept in memory (bounded, as access.py
    keeps its levels); treat it as read-only. A draft is read each time."""
    if version.status == "published":
        return _published_spec(version.id, f"{version.published_at}|{version.row_version}",
                               version.form.ns)
    return _read_spec(version.id, version.form.ns)


@lru_cache(maxsize=64)
def _published_spec(version_id: int, stamp: str, ns: str) -> FormSpec:
    return _read_spec(version_id, ns)


def _read_spec(version_id: int, ns: str) -> FormSpec:
    from .models import Field, Page, Section, VersionCheck

    containers = [Container(id=f"p{p.id}", kind="page", visible=p.visible, show_if=p.show_if)
                  for p in Page.objects.filter(version_id=version_id)]
    containers += [Container(id=f"s{s.id}", kind="section", parent=f"p{s.page_id}",
                             visible=s.visible, show_if=s.show_if)
                   for s in Section.objects.filter(version_id=version_id)]
    fields = [FieldSpec(key=f.key, type=f.type, section=f"s{f.section_id}", visible=f.visible,
                        show_if=f.show_if, required=f.required, required_if=f.required_if,
                        options=f.config.get("options", []), rule=f.config.get("rule"),
                        photo_of=f.config.get("photo_of") if f.type == "photo" else None,
                        tree=_tree(f) if f.type == "calc" else None,
                        decimals=f.config.get("decimals", 0) if f.type == "calc" else 0)
              for f in Field.objects.filter(version_id=version_id)]
    checks = [CheckSpec(rule=c.rule, message=c.message, fields=c.fields, id=c.id)
              for c in VersionCheck.objects.filter(version_id=version_id)]
    return FormSpec(form=ns, containers=containers, fields=fields, checks=checks)


def _tree(f) -> Any:
    """A Calculation's tree: stored when saved through the builder; read here when a copy (a
    library item, an older version) came without one. None: the formula can't be read."""
    from .formula import FormulaError, parse

    if f.config.get("ast"):
        return f.config["ast"]
    try:
        return parse(f.config.get("formula", ""))
    except FormulaError:
        return None


# what a value stored earlier may have become since: still accepted unchanged in an edit (H-07)
# INVALID_OPTION: a typed answer kept after Admin turned typed answers off (owner, 2026-12-02)
GONE_STALE = {"ARCHIVED_OPTION", "INVALID_USER", "INVALID_OPTION"}


# the words for the codes rules give (field checks bring their own words, AnswerError)
RULE_WORDS = {"required": "This is required.", "UNKNOWN_FIELD": "Not a field of this form.",
              "check_failed": "This answer does not pass the form's check."}


def validate_answers(version, answers: dict, today: str, overrides: dict | None = None,
                     kept: dict | None = None, messages: dict | None = None,
                     calc_overrides: dict | None = None, here: Any = None) -> tuple[dict, dict]:
    """Full server-side validation of one form's answers. Returns (cleaned, errors).
    [messages], when given, is filled with the words for each error (F-007): the field's own
    (a pattern's message), the Admin's check message, or the rule's, so no client rewrites them.
    Calculations are worked out here, from all the parts in [answers]: what a client sent for one
    is dropped, and [calc_overrides] (Ops' overwrites, {key: number}) win where allowed.

    Type errors win over rule errors; answers to hidden fields are dropped unchecked. [kept]: the
    values stored before an edit; one sent back unchanged whose option was archived or whose user
    was deactivated since is accepted (every other check, rules included, still runs).
    [here]: the entry being filled (lookup.Here: whose and when), which a Lookup's pick is
    checked for; unknown, a pick passes only rules that name no person."""
    from dataclasses import replace

    from . import lookup
    from .models import Field

    own = version.form.ns
    fields = {f.key: f for f in Field.objects.filter(version=version)}
    raw = {k: v for k, v in (answers.get(own) or {}).items()
           if k not in fields or fields[k].type not in WORKED_OUT}
    errors: dict[str, str] = {k: "UNKNOWN_FIELD" for k in raw if k not in fields}
    words: dict[str, str] = {}
    if errors:
        _say(messages, errors, words)
        return {}, errors
    cleaned: dict[str, Any] = {}
    type_errors: dict[str, str] = {}
    # Lookups last: their "same as" rules read the other answers as stored (an option's word
    # sent through the API is its key by then)
    for key, value in sorted(raw.items(), key=lambda kv: fields[kv[0]].type == "lookup"):
        if is_empty(value):
            continue
        try:
            if fields[key].type == "lookup":
                # sent back unchanged: what it copied at the pick stays (never changes after)
                cleaned[key] = value if kept is not None and kept.get(key) == value else \
                    lookup.pick(fields[key], clean_answer(fields[key], value),
                                replace(here or lookup.Here(None), answers={**raw, **cleaned}))
            else:
                cleaned[key] = clean_answer(fields[key], value)
        except AnswerError as e:
            if e.code in GONE_STALE and kept is not None and kept.get(key) == value:
                cleaned[key] = value
            else:
                type_errors[key], words[key] = e.code, str(e)
    calcs = [f for f in fields.values() if f.type == "calc"]
    result = evaluate_form(spec_from_version(version), {**answers, own: cleaned}, today,
                           overrides, labels=choice_labels(calcs, own) if calcs else {},
                           calc_overrides=_allowed(calcs, calc_overrides))
    visible_type_errors = {k: c for k, c in type_errors.items() if result.visible[k]}
    cleaned = {k: v for k, v in cleaned.items() if result.visible[k]}
    cleaned.update({k: out.value for k, out in result.calc.items()
                    if out is not None and out.value is not None})
    rule_errors = dict(result.errors)
    for check in spec_from_version(version).checks:       # a broken validation: Admin's words
        failed = [k for k in check.fields if rule_errors.get(k) == "check_failed"]
        if failed and check.message and not truthy(check.rule, result.data):
            for k in failed:
                rule_errors[k] = check.message
    out = {**rule_errors, **visible_type_errors}
    _say(messages, out, words)
    return cleaned, out


def _allowed(calcs: list, calc_overrides: dict | None) -> dict:
    """Ops' overwrites of the Calculations that allow one."""
    return {f.key: v for f in calcs if f.config.get("overwrite")
            and (v := (calc_overrides or {}).get(f.key)) is not None}


def calc_values(version, answers: dict, today: str,
                calc_overrides: dict | None = None) -> dict[str, Any]:
    """{key: value or None} for the version's Calculations, worked out from stored answers of
    every part, without checking anything else (an answer elsewhere changed)."""
    from .models import Field

    calcs = list(Field.objects.filter(version=version, type="calc"))
    if not calcs:
        return {}
    result = evaluate_form(spec_from_version(version), answers, today,
                           labels=choice_labels(calcs, version.form.ns),
                           calc_overrides=_allowed(calcs, calc_overrides))
    return {k: (out.value if out is not None else None) for k, out in result.calc.items()}


def choice_labels(calcs: list, own: str) -> dict[str, dict[str, str]]:
    """{ref: {option key: label}} for the "choose one" questions of other forms that these
    Calculations use (their latest versions), so a formula may name an option by its label."""
    from apps.accounts.models import User

    from .models import Field, Form, FormVersion

    wanted: dict[str, set[str]] = {}
    for f in calcs:
        for ref in formula_refs(f.config.get("ast") or {}):
            form, _, key = ref.partition(".")
            wanted.setdefault(form, set()).add(key)
    out: dict[str, dict[str, str]] = {}
    users: dict[str, str] | None = None                     # a user question: by username
    for form_ns, keys in wanted.items():
        ftype = "custom" if form_ns == "inspection" else form_ns
        for f in Field.objects.filter(version__form__type=ftype, key__in=keys,
                                      type="user_picker"):
            if users is None:
                users = {str(pk): name for pk, name in
                         User.objects.values_list("pk", "username")}
            out[f"{form_ns}.{f.key}"] = users
    wanted.pop(own, None)                               # this form's own choices: from its spec
    for form_ns, keys in wanted.items():
        ftype = "custom" if form_ns == "inspection" else form_ns
        versions = FormVersion.objects.filter(form__in=Form.objects.filter(type=ftype))
        for f in Field.objects.filter(version__in=versions, key__in=keys,
                                      type__in=CHOICE_TYPES).order_by("version__number"):
            out[f"{form_ns}.{f.key}"] = {o["key"]: o.get("label", o["key"])
                                         for o in f.config.get("options", [])}
    return out


def _say(messages: dict | None, errors: dict, words: dict) -> None:
    if messages is not None:
        messages.update({k: words.get(k) or RULE_WORDS.get(code, code)
                         for k, code in errors.items()})


# ------------------------------------------------------------------ design time

@dataclass
class Issue:
    path: str
    code: str
    message: str
    ref: str = ""  # for reference problems: the qualified name, e.g. booking.fuel_type


def rule_syntax_issues(rule: Any, path: str) -> list[Issue]:
    out: list[Issue] = []

    def walk(node: Any, p: str) -> None:
        if not isinstance(node, dict):  # scalars are literals; lists are handled by callers
            return
        if len(node) != 1:
            out.append(Issue(p, "INVALID_RULE", "Use exactly one operator per object."))
            return
        op, args = next(iter(node.items()))
        if op in BANNED_OPS:
            hint = (" Use {\"!\": [{\"var\": ...}]} to test for empty."
                    if op.startswith("missing") else "")
            out.append(Issue(p, "BANNED_OPERATOR", f"'{op}' is not supported in rules.{hint}"))
            return
        if op not in ALLOWED_OPS:
            out.append(Issue(p, "UNKNOWN_OPERATOR", f"Unknown operator '{op}'."))
            return
        if op == "var":
            name = args[0] if isinstance(args, list) and args else args
            if (isinstance(args, list) and len(args) > 2) or not isinstance(name, str):
                out.append(Issue(p, "INVALID_RULE", "var needs a field name."))
            return
        arglist = args if isinstance(args, list) else [args]
        if op in ("and", "or") and not arglist:
            out.append(Issue(p, "EMPTY_OPERATOR", f"'{op}' needs at least one condition."))
        for i, a in enumerate(arglist):
            ap = f"{p}.{op}[{i}]"
            if isinstance(a, list):
                if any(isinstance(x, dict | list) for x in a):
                    out.append(Issue(ap, "NESTED_IN_ARRAY",
                                     "Lists inside rules may only hold plain values."))
            else:
                walk(a, ap)

    if isinstance(rule, list):
        return [Issue(path, "INVALID_RULE", "A rule must be an object with one operator.")]
    walk(rule, path)
    return out


def rule_vars(rule: Any) -> set[str]:
    """Variable names a rule reads from the top-level data (not loop-local ones)."""
    found: set[str] = set()

    def walk(node: Any, top: bool) -> None:
        if isinstance(node, list):
            for x in node:
                walk(x, top)
            return
        if not isinstance(node, dict) or len(node) != 1:
            return
        op, args = next(iter(node.items()))
        if op == "var":
            name = args[0] if isinstance(args, list) and args else args
            if top and isinstance(name, str):
                found.add(name)
            return
        arglist = args if isinstance(args, list) else [args]
        for i, a in enumerate(arglist):
            walk(a, top and not (op in ITERATING_OPS and i == 1))

    walk(rule, True)
    return found


def _known_fields(version) -> dict[str, dict[str, str]]:
    """form namespace -> {key: type} for the version being validated and the booking, start and
    end forms' latest versions (draft if any). A custom form only knows start / end when it
    includes them."""
    from .models import Field, Form, FormVersion

    own = version.form
    known = {own.ns: dict(Field.objects.filter(version=version).values_list("key", "type"))}
    if own.type in ("start", "end", "custom"):   # where checks get them (bookings.submissions)
        known["settings"] = dict(SETTINGS_FACTS)
    if own.type == "start":
        known["timing"] = dict(CHECKIN_FACTS)
    if own.type == "entry":             # filled on its own: it reads only its own answers
        return known
    wanted = ["booking"]
    if own.type == "review":           # the review reads every part; inspection: any custom form
        wanted += ["start", "end"]
        known["timing"] = dict(TIMING_FACTS)
        known["expert"] = dict(EXPERT_FACTS)
        known["inspection"] = dict(Field.objects.filter(
            version__in=[v for f in Form.objects.filter(type="custom")
                         if (v := FormVersion.objects.filter(form=f).order_by("-number").first())]
        ).values_list("key", "type"))
    elif own.type == "custom":
        wanted += [t for t, used in (("start", version.use_start), ("end", version.use_end))
                   if used]
    else:
        wanted += ["start", "end"]
    for ftype in wanted:
        if ftype == own.type:
            continue
        form = Form.objects.filter(type=ftype).first()
        latest = form and FormVersion.objects.filter(form=form).order_by("-number").first()
        if latest:
            known[ftype] = dict(Field.objects.filter(version=latest).values_list("key", "type"))
    return known


def _reference_issues(rule: Any, path: str, known: dict) -> list[Issue]:
    issues = []
    for name in sorted(rule_vars(rule)):
        if name in SPECIAL_VARS:
            continue
        form, _, rest = name.partition(".")
        key = rest.split(".")[0]
        ftype = known.get(form, {}).get(key)
        if ftype is None and form in ("start", "end") and form not in known:
            issues.append(Issue(path, "FORM_NOT_INCLUDED",
                                f"'{name}' uses the {form} form, but this form does not "
                                f"{'begin' if form == 'start' else 'end'} with it. Turn that on "
                                "in the form settings or remove the rule.", ref=name))
        elif ftype is None:
            issues.append(Issue(path, "UNKNOWN_FIELD", f"'{name}' is not a known field "
                                "(use form.key, e.g. inspection.door or booking.city).", ref=name))
        elif ftype in SYSTEM_FILLED:
            issues.append(Issue(path, "SYSTEM_FIELD_IN_RULE",
                                f"'{name}' is filled by the system and cannot drive rules.",
                                ref=name))
        elif ftype == "calc":
            issues.append(Issue(path, "CALC_IN_RULE", f"'{name}' is a Calculation, which is "
                                "worked out after the rules; it cannot drive them.", ref=name))
    return issues


def _calc_issues(f, own: str, known: dict) -> list[Issue]:
    """A Calculation's formula: every question it names exists and holds a value a formula can
    use, and Ops may overwrite it only where overwrites are kept (not the booking form)."""
    issues = _formula_issues(f.config.get("formula", ""), f"fields.{f.key}.config.formula",
                             known)
    if f.config.get("overwrite") and own == "booking":
        issues.append(Issue(f"fields.{f.key}.config.overwrite", "NO_OVERWRITE_HERE",
                            "Ops can't overwrite a Calculation on the booking form."))
    return issues


def _formula_issues(text: str, path: str, known: dict) -> list[Issue]:
    """Every question a formula names exists and holds a value a formula can use."""
    from .formula import FormulaError, parse

    try:
        tree = parse(text)
    except FormulaError:                  # validate_config already reported it
        return []
    issues = []
    for name in formula_refs(tree):
        form, _, key = name.partition(".")
        key, _, deep = key.partition(".")
        ftype = known.get(form, {}).get(key)
        if deep and ftype is not None:            # a Lookup's copied answer, read as a value
            if ftype != "lookup":
                issues.append(Issue(path, "UNKNOWN_FIELD", f"'{name}': only a Lookup's copied "
                                    "answers can be named this way.", ref=name))
            continue
        if ftype is None and form in ("start", "end") and form not in known:
            issues.append(Issue(path, "FORM_NOT_INCLUDED", f"'{name}' uses the {form} form, "
                                "which this form does not include.", ref=name))
        elif ftype is None:
            issues.append(Issue(path, "UNKNOWN_FIELD", f"'{name}' is not a known question.",
                                ref=name))
        elif ftype not in FORMULA_TYPES:
            issues.append(Issue(path, "NOT_IN_FORMULA", f"'{name}' holds photos, files or "
                                "several choices; a formula can't use it.", ref=name))
    return issues


def _calc_cycle_issues(calcs: list, own: str) -> list[Issue]:
    """Calculations of one form that need each other in a loop."""
    keys = {f.key for f in calcs}
    deps = {f.key: {r.partition(".")[2] for r in formula_refs(f.config.get("ast") or {})
                    if r.startswith(own + ".") and r.partition(".")[2] in keys} for f in calcs}
    state: dict[str, str] = {}

    def loops(k: str) -> bool:
        state[k] = "busy"
        found = any(state.get(d) == "busy" or (d not in state and loops(d)) for d in deps[k])
        state[k] = "done"
        return found

    return [Issue(f"fields.{k}.config.formula", "CYCLE",
                  "Calculations use each other in a loop.")
            for k in sorted(deps) if k not in state and loops(k)]


def _cycle_issues(version, own: str) -> list[Issue]:
    from .models import Field

    fields = list(Field.objects.filter(version=version).select_related("section__page"))
    defect_choices = {f.key for f in fields if f.type in CHOICE_TYPES
                      and any(o.get("is_defect") for o in f.config.get("options", []))}
    deps: dict[str, set[str]] = {}
    for f in fields:
        refs: set[str] = set()
        for rule in (f.show_if, f.section.show_if, f.section.page.show_if):
            refs |= rule_vars(rule)
        keys = {r.split(".")[1] for r in refs if r.startswith(own + ".") and "." in r}
        if "_defects" in refs:
            keys |= defect_choices
        deps[f.key] = keys

    issues, state = [], {}

    def visit(k: str) -> bool:
        state[k] = "busy"
        for d in deps.get(k, ()):
            if state.get(d) == "busy" or (state.get(d) is None and d in deps and visit(d)):
                state[k] = "done"
                return True
        state[k] = "done"
        return False

    for k in deps:
        if state.get(k) is None and visit(k):
            issues.append(Issue(f"fields.{k}.show_if", "CYCLE",
                                "Visibility rules depend on each other in a loop."))
    return issues


# questions that read a booking or an inspection: nothing to read on a form filled on its own
NOT_IN_ENTRY_FORMS = ("show_answer", "form_choice")


def _entry_form_issues(version) -> list[Issue]:
    """A form filled on its own: only its own questions, no Library, no ratings or Key Checks."""
    from .models import Field, Section

    out = [Issue(f"fields.{f.key}.type", "NOT_FOR_ENTRY_FORMS",
                 f"'{f.label}' reads a booking; a form filled on its own can't have it.")
           for f in Field.objects.filter(version=version, type__in=NOT_IN_ENTRY_FORMS)]
    out += [Issue(f"fields.{f.key}", "LIBRARY_IN_ENTRY_FORM",
                  f"'{f.label}' comes from the Library; this form keeps its own questions only.")
            for f in Field.objects.filter(version=version, library_item__isnull=False)]
    out += [Issue(f"sections.{s.id}", "LIBRARY_IN_ENTRY_FORM",
                  f"Section '{s.title}' comes from the Library; this form keeps its own "
                  "questions only.")
            for s in Section.objects.filter(version=version, library_item__isnull=False)]
    if version.rating_config or version.key_checks:
        out.append(Issue("version", "NOT_FOR_ENTRY_FORMS",
                         "Ratings and Key Checks are for inspections only."))
    return out


def validate_version(version) -> list[Issue]:
    from . import lookup
    from .models import Field, Page, Section, VersionCheck

    own = version.form.ns
    known = _known_fields(version)
    issues: list[Issue] = []

    def check_rule(rule: Any, path: str) -> None:
        if rule is None:
            return
        syntax = rule_syntax_issues(rule, path)
        issues.extend(syntax or _reference_issues(rule, path, known))

    for p in Page.objects.filter(version=version):
        check_rule(p.show_if, f"pages.{p.id}.show_if")
    for s in Section.objects.filter(version=version):
        check_rule(s.show_if, f"sections.{s.id}.show_if")
    for f in Field.objects.filter(version=version):
        try:
            validate_config(f.type, f.config)
        except ConfigError as e:
            issues.append(Issue(f"fields.{f.key}.config", "INVALID_CONFIG", str(e)))
        check_rule(f.show_if, f"fields.{f.key}.show_if")
        check_rule(f.required_if, f"fields.{f.key}.required_if")
        if f.type == "derived":
            check_rule(f.config.get("rule"), f"fields.{f.key}.config.rule")
        if f.type == "calc":
            issues.extend(_calc_issues(f, own, known))
        if f.type == "lookup" and version.form.type not in lookup.PLACES:
            issues.append(Issue(f"fields.{f.key}.type", "NOT_HERE", "A Lookup can be asked only "
                                "on the check-in, an inspection form or the wrap-up."))
        elif f.type == "lookup":
            hidden = lookup.hidden_refs(f.config, version, f.key)
            if hidden:
                issues.append(Issue(f"fields.{f.key}.config", "INVALID_CONFIG",
                                    "Experts see this Lookup but not these answers, so it can't "
                                    f"show or copy them: {', '.join(hidden)}."))
        if f.type == "show_answer":       # in any form; only the Review may show the Review
            source = f.config.get("source", "")
            form, _, key = source.partition(".")
            # each inspection type has its own form: a question one type lacks reads "not in
            # this booking's forms" there, so only the single forms are checked here
            if (form != "inspection" and known.get(form, {}).get(key) is None) \
                    or source == f"{own}.{f.key}":
                issues.append(Issue(f"fields.{f.key}.config.source", "UNKNOWN_FIELD",
                                    f"'{source}' is not a question this form can show.",
                                    ref=source))
        if f.type == "photo" and f.config.get("photo_of"):
            target = Field.objects.filter(version=version, key=f.config["photo_of"]).first()
            if target is None or target.section_id != f.section_id or target.type in MEDIA:
                issues.append(Issue(f"fields.{f.key}.config.photo_of", "UNKNOWN_FIELD",
                                    f"'{f.config['photo_of']}' is not a check in the same "
                                    "section as this photo."))
    for c in VersionCheck.objects.filter(version=version):
        check_rule(c.rule, f"checks.{c.id}.rule")
        for k in c.fields:
            if k not in known[own]:
                issues.append(Issue(f"checks.{c.id}.fields", "UNKNOWN_FIELD",
                                    f"'{k}' is not a field of this form."))
    if version.form.type == "entry":
        issues.extend(_entry_form_issues(version))
    issues.extend(_cycle_issues(version, own))
    issues.extend(_calc_cycle_issues(list(Field.objects.filter(version=version, type="calc")),
                                     own))
    from apps.scoring import keychecks
    from apps.scoring.service import config_issues

    issues.extend(Issue(*i) for i in config_issues(version))
    issues.extend(Issue(*i) for i in keychecks.issues(version))
    return issues


def dependent_issues(version) -> list[Issue]:
    """Publishing a booking, start or end form must not break rules of the live versions of other
    forms that read its fields (e.g. an inspection rule on booking.fuel_type). Returns those
    breakages."""
    from .models import Form, FormVersion, VersionStatus

    kind = version.form.ns
    out: list[Issue] = []
    for form in Form.objects.filter(is_active=True).exclude(type=version.form.type):
        live = FormVersion.objects.filter(form=form, status=VersionStatus.PUBLISHED) \
            .order_by("-number").first()
        if live is None:
            continue
        for issue in validate_version(live):
            if issue.code in ("UNKNOWN_FIELD", "SYSTEM_FIELD_IN_RULE", "NOT_IN_FORMULA",
                              "CALC_IN_RULE") \
                    and issue.ref.startswith(kind + "."):
                out.append(Issue(f"forms.{form.key}.{issue.path}", issue.code,
                                 f"Form '{form.key}' (live v{live.number}) uses {issue.ref}, "
                                 "which this version would remove or change.", ref=issue.ref))
    return out
