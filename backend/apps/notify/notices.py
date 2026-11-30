"""Notices: who a notice is for, what each person sees, and its push.

A notice reaches active experts and/or Ops (`audience`); with cities, only those whose own cities
(User.cities, set by an Admin) include one of them. Live = starts_at <= now < ends_at.
Info notices can be closed; important and urgent ones stay until Got it (both are `done`).
"""
from collections.abc import Sequence
from datetime import timedelta

from django.db.models import QuerySet
from django.utils import timezone

from .models import Notice, NoticeRead

ROLES = {"all": ("expert", "ops"), "expert": ("expert",), "ops": ("ops",)}
ORDER = {"urgent": 0, "important": 1, "info": 2}
SHOWN_DAYS = 30          # the app's list keeps ended notices this long
MAX_DAYS = 90            # longest a notice may show


def check_cities(value: list[str]) -> list[str]:
    """Keys of the City list, each once, in the order given; ValueError names any unknown."""
    from apps.forms.models import MasterListItem

    value = list(dict.fromkeys(value))
    known = set(MasterListItem.objects.filter(list__key="city", key__in=value)
                .values_list("key", flat=True))
    if unknown := [c for c in value if c not in known]:
        raise ValueError(f"Not in the City list: {', '.join(unknown)}.")
    return value


def people(audience: str, cities: list[str], excluded: Sequence[int] = ()) -> QuerySet:
    """The active users this audience and these cities reach, less the people left out."""
    from apps.accounts.models import User

    users = User.objects.filter(is_active=True, role__in=ROLES[audience]).exclude(pk__in=excluded)
    if cities:
        # ponytail: the city overlap is checked in Python over active users (a few hundred);
        # a JSON index and an SQL overlap if that ever reaches thousands
        ids = [u.pk for u in users.only("id", "cities") if set(u.cities or []) & set(cities)]
        users = users.filter(pk__in=ids)
    return users


def reaches(n: Notice, user) -> bool:
    return (user.is_active and user.role in ROLES[n.audience] and user.pk not in n.excluded
            and (not n.cities or bool(set(user.cities or []) & set(n.cities))))


def for_user(user) -> list[dict]:
    """The person's notices: live ones first (most important, then newest), then ones that ended
    in the last SHOWN_DAYS days."""
    now = timezone.now()
    rows = [n for n in Notice.objects.filter(
        starts_at__lte=now, ends_at__gt=now - timedelta(days=SHOWN_DAYS), withdrawn_at__isnull=True,
        audience__in=[a for a, roles in ROLES.items() if user.role in roles])
        if reaches(n, user)]
    rows.sort(key=lambda n: n.starts_at, reverse=True)
    rows.sort(key=lambda n: (n.ends_at <= now, ORDER[n.level]))
    done = dict(NoticeRead.objects.filter(user=user, notice__in=rows)
                .values_list("notice_id", "done_at"))
    return [{"id": n.id, "level": n.level, "title": n.title, "body": n.body,
             "starts_at": n.starts_at, "ends_at": n.ends_at, "live": n.ends_at > now,
             "done": done.get(n.id) is not None} for n in rows]


def mark(user, notice_id: int, done: bool) -> bool:
    """The person was shown the notice (done=False) or closed it / tapped Got it (done=True).
    False when it isn't theirs to mark."""
    n = Notice.objects.filter(pk=notice_id, starts_at__lte=timezone.now()).first()
    if n is None or not reaches(n, user):
        return False
    r, _ = NoticeRead.objects.get_or_create(notice=n, user=user)
    if done and r.done_at is None:
        r.done_at = timezone.now()
        r.save(update_fields=["done_at"])
    return True


def push_due() -> int:
    """Send the push of every live notice that asked for one and hasn't sent it yet (a notice
    that starts later is pushed when it starts). Each person gets one bell row + push."""
    from .handlers import _send

    now = timezone.now()
    sent = 0
    for n in Notice.objects.filter(push=True, pushed_at__isnull=True, starts_at__lte=now,
                                   ends_at__gt=now):
        # claim it first: two runs at once never push twice
        if not Notice.objects.filter(pk=n.pk, pushed_at__isnull=True).update(pushed_at=now):
            continue
        ids = list(people(n.audience, n.cities, n.excluded).values_list("id", flat=True))
        _send(ids, None, "notice", n.title, n.body)
        sent += 1
    return sent


def report(n: Notice) -> dict:
    """What Admin sees for one notice: how many it reaches, and how many saw / finished it."""
    now = timezone.now()
    ids = set(people(n.audience, n.cities, n.excluded).values_list("id", flat=True))
    reads = NoticeRead.objects.filter(notice=n, user_id__in=ids)
    return {"id": n.id, "level": n.level, "title": n.title, "body": n.body,
            "audience": n.audience, "cities": n.cities, "excluded": n.excluded,
            "starts_at": n.starts_at, "ends_at": n.ends_at, "push": n.push,
            "pushed_at": n.pushed_at,
            "status": ("ended" if n.withdrawn_at or n.ends_at <= now
                       else "scheduled" if n.starts_at > now else "live"),
            "withdrawn_at": n.withdrawn_at,
            "people": len(ids), "seen": reads.count(),
            "done": reads.filter(done_at__isnull=False).count(),
            "created_by": n.created_by.shown_name if n.created_by else None}


def waiting(n: Notice) -> list[str]:
    """Names of the people it reaches who haven't finished it yet (Got it / closed)."""
    done = NoticeRead.objects.filter(notice=n, done_at__isnull=False).values("user_id")
    them = people(n.audience, n.cities, n.excluded).exclude(pk__in=done)
    return sorted(u.shown_name for u in them)


def withdraw(n: Notice) -> bool:
    """End now: the notice ends and is withdrawn, and the open apps of the people it reached are
    told to refresh (a silent push), so the card goes at once. False if it had already ended."""
    from apps.core import tasks as core_tasks

    from .tasks import refresh_notices

    now = timezone.now()
    if not Notice.objects.filter(pk=n.pk, ends_at__gt=now).update(ends_at=now, withdrawn_at=now):
        return False
    if n.pushed_at:
        # its push's bell rows go too
        # ponytail: matched by title and time (bell rows don't point at notices); a later notice
        # pushed with the same title would lose its rows too
        from .models import Notification

        Notification.objects.filter(kind="notice", title=n.title,
                                    created_at__gte=n.pushed_at).delete()
    if n.starts_at <= now:                      # a notice that never started reached nobody
        ids = list(people(n.audience, n.cities, n.excluded).values_list("id", flat=True))
        core_tasks.after_commit(lambda: refresh_notices.delay(ids))
    return True
