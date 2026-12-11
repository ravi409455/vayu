"""Entries of forms filled on their own (docs/plan-custom-forms-impl.md, step 1): who may do
what, drafts, submit with its entry ID, edits on the newest version (answers to dropped
questions archived, never lost), archive, restore and delete, each one logged."""
import uuid
from typing import Any

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.accounts import audit
from apps.bookings.activity import short
from apps.bookings.changes import stamp
from apps.bookings.services import today
from apps.bookings.submissions import latest_published
from apps.core import events, log
from apps.core.concurrency import check_row_version
from apps.core.errors import fail
from apps.forms.models import EntryAction, Field, Form, FormType, FormVersion, OpsSee
from apps.forms.rules import validate_answers

from .models import Entry, EntryActivity, EntryColumns, EntryStatus

NUMBER_DIGITS = 4                       # SH0001; more digits once past 9999
TEXT_TYPES = ("short_text", "long_text", "phone")
CHOICE_TYPES = ("single_choice", "multi_choice")
STAFF = ("admin", "ops")


# ------------------------------------------------------------------ who may do what

def may(user: Any, form: Form, action: str, entry: Entry | None = None) -> bool:
    """Experts never; Admin always; Ops when the form gives them [action]. A switched-off form
    is read-only. A draft is only its maker's. Ops see someone else's entry only with "see" and
    when the form shows them everyone's; filling a form always lets them see (and, with "edit",
    change) their own. Nobody changes an entry they can't see."""
    if user.role not in STAFF or form.type != FormType.ENTRY:
        return False
    if action != EntryAction.SEE and not form.is_active:      # switched off: read-only
        return False
    if action != EntryAction.FILL and entry is not None and action != EntryAction.SEE \
            and not may(user, form, EntryAction.SEE, entry):   # never change what you can't see
        return False
    mine = entry is not None and entry.created_by_id == user.id
    if entry is not None and entry.status == EntryStatus.DRAFT:
        return mine
    if user.role == "admin":
        return True
    granted = set(form.entry_access.get("ops", []))
    if action == EntryAction.SEE:
        if entry is None:
            return bool(granted & {EntryAction.SEE, EntryAction.FILL})
        return mine and EntryAction.FILL in granted or (
            EntryAction.SEE in granted and (form.ops_see == OpsSee.ALL or mine))
    if action not in granted:
        return False
    return entry is None or mine or form.ops_see == OpsSee.ALL


def _need(user: Any, form: Form, action: str, entry: Entry | None = None) -> None:
    if may(user, form, action, entry):
        return
    if entry is not None and not may(user, form, EntryAction.SEE, entry):
        raise fail("NOT_FOUND", "Entry not found.", 404)   # the same answer as a missing one
    raise fail("ENTRY_NOT_ALLOWED", "You can't do this with this form's entries.", 403)


def usable_forms(user: Any) -> QuerySet[Form]:
    """The entry forms this person may fill or look into: switched-off ones too (read-only)."""
    forms = Form.objects.filter(type=FormType.ENTRY).order_by("name")
    return forms.filter(pk__in=[f.pk for f in forms if may(user, f, EntryAction.SEE)])


def visible(user: Any, form: Form) -> QuerySet[Entry]:
    """The entries [user] may see on [form]'s list (drafts: only their own)."""
    _need(user, form, EntryAction.SEE)
    qs = Entry.objects.filter(form=form)
    drafts = Q(status=EntryStatus.DRAFT, created_by=user)
    if user.role == "admin":
        return qs.filter(~Q(status=EntryStatus.DRAFT) | drafts)
    granted = set(form.entry_access.get("ops", []))
    everyone = EntryAction.SEE in granted and form.ops_see == OpsSee.ALL
    done = ~Q(status=EntryStatus.DRAFT) if everyone else (
        ~Q(status=EntryStatus.DRAFT) & Q(created_by=user))
    return qs.filter(done | drafts)


# ------------------------------------------------------------------ saving

def live_version(form: Form) -> FormVersion:
    version = latest_published(form)
    if version is None:
        raise fail("ENTRY_FORM_NOT_PUBLISHED", "This form has no published version yet.", 409)
    return version


def _find(entry_id: Any) -> Entry:
    try:
        pk = uuid.UUID(str(entry_id))
    except ValueError:
        pk = None
    entry = Entry.objects.select_related("form", "version", "created_by") \
        .filter(pk=pk).first() if pk else None
    if entry is None:
        raise fail("NOT_FOUND", "Entry not found.", 404)
    return entry


def readable(user: Any, entry_id: Any) -> Entry:
    """The entry if this person may see it (its files too)."""
    entry = _find(entry_id)
    _need(user, entry.form, EntryAction.SEE, entry)
    return entry


def editable(user: Any, entry_id: Any) -> Entry:
    """The entry if this person may change it now: fill their draft, or edit a submitted one."""
    entry = _find(entry_id)
    _writable(entry.form)
    if entry.status == EntryStatus.ARCHIVED:
        raise fail("ENTRY_ARCHIVED", "Restore this entry before changing it.", 409)
    _need(user, entry.form, EntryAction.FILL if entry.status == EntryStatus.DRAFT
          else EntryAction.EDIT, entry)
    return entry


def _writable(form: Form) -> None:
    if not form.is_active:
        raise fail("ENTRY_FORM_OFF", "This form is switched off: its entries are read-only.", 409)


def _search_text(entry_id: str, fields: dict[str, Field], answers: dict[str, Any]) -> str:
    words = [entry_id]
    for key, value in answers.items():
        f = fields.get(key)
        if f is None:
            continue
        if f.type in TEXT_TYPES:
            words.append(str(value))
        elif f.type in CHOICE_TYPES:
            labels = {o.get("key"): o.get("label") for o in f.config.get("options", [])}
            values = value if isinstance(value, list) else [value]
            words += [str(labels.get(v, v)) for v in values]
        elif f.type == "master_list":
            words.append(str(value))
    return " ".join(w for w in words if w).lower()


def _archive_dropped(entry: Entry, fields: dict[str, Field], was: int) -> dict[str, list[Any]]:
    """Answers to questions [entry]'s new version no longer has move to archived_answers.
    Returns them as change-log rows; a question that came back gets its answer back."""
    moved: dict[str, list[Any]] = {}
    for key in [k for k in entry.answers if k not in fields]:
        value = entry.answers.pop(key)
        entry.archived_answers[key] = {"value": value, "version": was,
                                       "label": key, "at": timezone.now().isoformat()}
        moved[key] = [short(value), None]
    for key in [k for k in entry.archived_answers if k in fields and k not in entry.answers]:
        entry.answers[key] = entry.archived_answers.pop(key)["value"]
    return moved


def _labels_of(entry: Entry) -> None:
    """Archived answers keep the label their question had (looked up once, at archive time)."""
    gone = [k for k, v in entry.archived_answers.items() if v.get("label") == k]
    if gone:
        names = dict(Field.objects.filter(version__form=entry.form, key__in=gone)
                     .order_by("version__number").values_list("key", "label"))
        for k in gone:
            entry.archived_answers[k]["label"] = names.get(k, k)


def file_ids(value: Any) -> list[str]:
    """The file ids in a file answer (a list, or a signature's one id)."""
    return [str(x) for x in (value if isinstance(value, list) else [value]) if x]


def _check_files(entry: Entry, fields: dict[str, Field], answers: dict[str, Any],
                 old: dict[str, Any]) -> None:
    """A file newly named in an answer is one uploaded to this entry's question and not replaced.
    Files the answer already held stay without a check (purged by the storage time, they still
    leave the entry editable)."""
    from apps.media.models import KINDS, MediaAsset

    named = {k: [i for i in file_ids(v) if i not in file_ids(old.get(k))]
             for k, v in answers.items() if k in fields and fields[k].type in KINDS}
    if not any(named.values()):
        return
    have = set() if entry._state.adding else {
        (str(i), k) for i, k in MediaAsset.objects.filter(entry=entry, replaced_at__isnull=True)
        .exclude(status__in=("failed", "purged")).values_list("id", "field_key")}
    bad = sorted(k for k, ids in named.items() if any((i, k) not in have for i in ids))
    if bad:
        raise fail("UNKNOWN_MEDIA", "A file is not one uploaded to this entry.", keys=bad)


def _retire_files(entry: Entry, old: dict[str, Any], fields: dict[str, Field]) -> None:
    """Files the answers no longer name stay as history (like Ops' replace), out of the lists.
    A question the new version dropped keeps its files: its answer is archived, not removed."""
    from apps.media.models import KINDS, MediaAsset

    kept = {i for k, v in entry.answers.items() if fields.get(k) and fields[k].type in KINDS
            for i in file_ids(v)}
    before = {i for k, v in old.items() if k in fields and fields[k].type in KINDS
              for i in file_ids(v) if isinstance(v, (list, str))}
    if before != kept:                              # its cached ZIPs no longer match
        from apps.media.models import MediaZip
        from apps.media.services.cleanup import drop_zips

        drop_zips(MediaZip.objects.filter(entry=entry))
    gone = before - kept
    if gone:
        MediaAsset.objects.filter(entry=entry, pk__in=[g for g in gone if _is_uuid(g)],
                                  replaced_at__isnull=True).update(replaced_at=timezone.now())


def _is_uuid(v: str) -> bool:
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


def _next_id(form: Form) -> str:
    """The next entry ID; the form row is locked so two submits never get the same number."""
    locked = Form.objects.select_for_update().get(pk=form.pk)
    locked.entry_last += 1
    locked.save(update_fields=["entry_last"])
    return f"{locked.entry_prefix}{locked.entry_last:0{NUMBER_DIGITS}d}"


def _emit(name: str, entry: Entry, **extra: Any) -> None:
    """For webhooks: the entry's ids only (and changed keys); the body is built when sent."""
    events.emit(name, entry=str(entry.id), entry_id=entry.entry_id, form=entry.form_id, **extra)


def _log(entry: Entry, actor: Any, kind: str, changes: dict[str, Any] | None = None) -> None:
    EntryActivity.objects.create(entry=entry, actor=actor if getattr(actor, "pk", None) else None,
                                 kind=kind, changes=changes or {})


@transaction.atomic
def save(actor: Any, form: Form, entry: Entry | None, answers: Any, row_version: Any = None,
         submit: bool = False) -> Entry:
    """Create or change an entry. A draft may leave required questions empty; a submit, and any
    edit of a submitted entry, checks them all. Changing a submitted entry moves it to the
    newest version; answers to questions it dropped are archived, not lost."""
    if not isinstance(answers, dict):
        raise fail("INVALID_ANSWERS", "answers must be an object.")
    form = Form.objects.get(pk=form.pk)        # fresh On/Off; only numbering locks this row
    _writable(form)
    if entry is None:
        _need(actor, form, EntryAction.FILL)
        entry = Entry(form=form, version=live_version(form), created_by=actor)
    else:
        entry = Entry.objects.select_for_update().get(pk=entry.pk)
        if entry.status == EntryStatus.ARCHIVED:
            raise fail("ENTRY_ARCHIVED", "Restore this entry before changing it.", 409)
        _need(actor, form, EntryAction.FILL if entry.status == EntryStatus.DRAFT
              else EntryAction.EDIT, entry)
        check_row_version(entry, row_version, "STALE_ENTRY",
                          "Someone changed this entry since you opened it.", who=True)
    draft = entry.status == EntryStatus.DRAFT and not submit
    old, was = dict(entry.answers), getattr(entry.version, "number", 0)
    # what the entry held before, archived answers too (a question that comes back brings them)
    held = {**{k: a.get("value") for k, a in entry.archived_answers.items()}, **old}
    entry.version = live_version(form)
    fields = {f.key: f for f in Field.objects.filter(version=entry.version)}
    archived = _archive_dropped(entry, fields, was)
    # an answer to a question the form dropped, sent back as loaded: archived above, not new
    answers = {k: v for k, v in answers.items() if k in fields or k not in held}
    messages: dict[str, str] = {}
    cleaned, errors = validate_answers(entry.version, {"entry": {**entry.answers, **answers}},
                                       today(), kept=entry.answers, messages=messages)
    if draft:
        errors = {k: v for k, v in errors.items() if v != "required"}
    if errors:
        raise fail("INVALID_ANSWERS", "Some answers are invalid.", errors=errors,
                   messages={k: messages.get(k, v) for k, v in errors.items()})
    _check_files(entry, fields, cleaned, held)
    changes = {k: [short(old.get(k)), short(cleaned.get(k))]
               for k in sorted(set(cleaned) | set(old)) if old.get(k) != cleaned.get(k)
               and k not in archived}
    first = entry._state.adding
    submitting = entry.status == EntryStatus.DRAFT and submit
    entry.answers = cleaned
    if submitting:
        entry.entry_id, entry.status = _next_id(form), EntryStatus.SUBMITTED
        entry.submitted_at = timezone.now()
    if not (first or submitting or changes or archived):
        return entry
    _labels_of(entry)
    entry.search_text = _search_text(entry.entry_id, fields, entry.answers)
    stamp(entry, actor, sorted(changes) or ["entry"])
    entry.save()
    _retire_files(entry, old, fields)
    if first:
        _log(entry, actor, "created")
    if archived:
        _log(entry, actor, "answer_archived", archived)
    if changes and entry.status == EntryStatus.SUBMITTED and not submitting:
        _log(entry, actor, "edited", changes)        # a draft's own saves aren't history yet
        _emit("entry.updated", entry, keys=sorted(changes))
    if submitting:
        _log(entry, actor, "submitted", {"entry_id": [None, entry.entry_id]})
        _emit("entry.submitted", entry)
    # the entry's story in the logs: which questions, never their answers
    log.event("entry.saved", user=actor, entry=str(entry.id), form=form.key,
              status=entry.status, keys=sorted(changes))
    return entry


@transaction.atomic
def set_archived(actor: Any, entry: Entry, archived: bool, row_version: Any) -> Entry:
    entry = Entry.objects.select_for_update().select_related("form").get(pk=entry.pk)
    _writable(entry.form)
    _need(actor, entry.form, EntryAction.ARCHIVE, entry)
    want, now = ((EntryStatus.ARCHIVED, EntryStatus.SUBMITTED) if archived
                 else (EntryStatus.SUBMITTED, EntryStatus.ARCHIVED))
    if entry.status != now:
        raise fail("ENTRY_NOT_ARCHIVABLE", "Only a submitted entry can be archived, and only an "
                   "archived one restored.", 409)
    check_row_version(entry, row_version, "STALE_ENTRY",
                      "Someone changed this entry since you opened it.", who=True)
    entry.status = want
    stamp(entry, actor, ["status"])
    entry.save()
    _log(entry, actor, "archived" if archived else "restored")
    if archived:
        _emit("entry.archived", entry)
    log.event("entry.archived" if archived else "entry.restored", user=actor, entry=str(entry.id))
    return entry


@transaction.atomic
def delete(actor: Any, entry: Entry) -> None:
    """Gone for good: the entry and its change log (the audit log keeps who deleted which)."""
    entry = Entry.objects.select_for_update().select_related("form").get(pk=entry.pk)
    _writable(entry.form)
    _need(actor, entry.form, EntryAction.DELETE, entry)     # a draft: only its maker
    from apps.core import tasks as core_tasks
    from apps.media.services import asset_keys
    from apps.media.tasks import delete_files

    keys = [k for a in entry.media.all() for k in asset_keys(a)]
    name = entry.entry_id or "a draft"
    audit.record(actor, "entry.delete", "entry", entry.id, f"Deleted {name} of {entry.form.key}")
    log.event("entry.deleted", user=actor, entry=str(entry.id))
    if entry.status != EntryStatus.DRAFT:            # a draft was never out of Vayu
        _emit("entry.deleted", entry)
    entry.delete()
    core_tasks.after_commit(lambda: delete_files.delay(keys))


MAX_COLUMNS = 30


def columns(user: Any, form: Form) -> list[str]:
    """The list columns this person picked for [form] ([]: the form's first questions)."""
    _need(user, form, EntryAction.SEE)
    row = EntryColumns.objects.filter(user=user, form=form).first()
    return row.keys if row else []


def save_columns(user: Any, form: Form, keys: Any) -> list[str]:
    """Each person's own choice: question keys of the form, each once ([] goes back to the
    default). Keys a later version drops are simply not shown."""
    _need(user, form, EntryAction.SEE)
    known = set(Field.objects.filter(version__form=form).values_list("key", flat=True))
    if not isinstance(keys, list) or len(keys) > MAX_COLUMNS or len(set(keys)) != len(keys) \
            or any(k not in known for k in keys):
        raise fail("INVALID_COLUMNS", f"Columns are up to {MAX_COLUMNS} questions of this form, "
                   "each once.")
    EntryColumns.objects.update_or_create(user=user, form=form, defaults={"keys": keys})
    return keys


def activity(user: Any, entry: Entry) -> list[dict[str, Any]]:
    """The Changes tab: archived answers only for Admin."""
    rows = entry.activity.select_related("actor")
    if user.role != "admin":
        rows = rows.exclude(kind="answer_archived")
    return [{"kind": r.kind, "changes": r.changes, "at": r.created_at,
             "by": r.actor.shown_name if r.actor else "system"} for r in rows]
