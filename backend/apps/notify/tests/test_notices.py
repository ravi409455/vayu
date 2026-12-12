"""Notices: Admin writes one, the right people see it, Got it is counted, pushes go once."""
from datetime import timedelta
from unittest import mock

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import Device, Role
from apps.forms.models import MasterList, MasterListItem
from apps.notify import notices
from apps.notify.management.commands.publish_apk import tell_old_phones
from apps.notify.models import Notice, Notification

pytestmark = pytest.mark.django_db


@pytest.fixture
def ppl(db, api_as, make_user):
    call_command("seed_master_lists")
    city = MasterList.objects.get(key="city")
    for k in ("delhi", "noida"):
        MasterListItem.objects.create(list=city, key=k, label=k.title())
    admin, _ = api_as(Role.ADMIN)
    return type("P", (), {
        "admin": admin, "api_as": staticmethod(api_as),
        "delhi": make_user(Role.EXPERT, cities=["delhi"]),
        "noida": make_user(Role.EXPERT, cities=["noida"]),
        "nowhere": make_user(Role.EXPERT),
        "ops": make_user(Role.OPS, cities=["delhi"]),
        "gone": make_user(Role.EXPERT, cities=["delhi"], is_active=False)})


def new(admin, **over):
    now = timezone.now()
    body = {"level": "important", "title": "Odometer photo", "body": "Engine on, please.",
            "audience": "expert", "starts_at": now - timedelta(minutes=1),
            "ends_at": now + timedelta(days=7), **over}
    return admin.post("/api/v1/admin/notices", body, format="json")


def mine(client):
    return client.get("/api/v1/notices").json()["results"]


def as_(user):
    from rest_framework.test import APIClient

    c = APIClient()
    c.force_authenticate(user=user)
    return c


def test_who_a_notice_reaches(ppl):
    names = lambda a, c: set(notices.people(a, c).values_list("username", flat=True))  # noqa: E731
    assert names("expert", []) >= {ppl.delhi.username, ppl.noida.username, ppl.nowhere.username}
    assert ppl.gone.username not in names("expert", [])                 # inactive: never
    assert names("expert", ["delhi"]) == {ppl.delhi.username}           # no city = not a city one
    assert names("all", ["delhi"]) == {ppl.delhi.username, ppl.ops.username}
    assert names("ops", ["noida"]) == set()
    assert names("all", ["delhi", "noida"]) == {ppl.delhi.username, ppl.noida.username,
                                                ppl.ops.username}
    assert set(notices.people("all", ["delhi"], [ppl.ops.id]).values_list(
        "username", flat=True)) == {ppl.delhi.username}               # left out by name


def test_people_left_out_by_name_never_see_it(ppl):
    n = new(ppl.admin, excluded=[ppl.noida.id, ppl.noida.id]).json()
    assert n["excluded"] == [ppl.noida.id]
    assert ppl.admin.get(f"/api/v1/admin/notices/{n['id']}").json()["left_out"] == [
        ppl.noida.shown_name]
    assert mine(as_(ppl.noida)) == [] and len(mine(as_(ppl.delhi))) == 1
    assert ppl.noida.shown_name not in ppl.admin.get(f"/api/v1/admin/notices/{n['id']}").json()[
        "waiting"]
    assert as_(ppl.noida).post(f"/api/v1/notices/{n['id']}/done").status_code == 404


def test_the_right_people_see_it_and_got_it_is_counted(ppl):
    r = new(ppl.admin, cities=["delhi"])
    assert r.status_code == 201, r.json()
    n = r.json()
    assert (n["status"], n["people"], n["done"], n["push"]) == ("live", 1, 0, False)
    assert [x["title"] for x in mine(as_(ppl.delhi))] == ["Odometer photo"]
    assert mine(as_(ppl.noida)) == [] and mine(as_(ppl.ops)) == []     # other city; not an expert
    d = as_(ppl.delhi)
    assert d.post(f"/api/v1/notices/{n['id']}/seen").status_code == 204
    assert ppl.admin.get(f"/api/v1/admin/notices/{n['id']}").json()["waiting"] == [
        ppl.delhi.shown_name]
    assert d.post(f"/api/v1/notices/{n['id']}/done").status_code == 204
    assert mine(d)[0]["done"] is True
    one = ppl.admin.get(f"/api/v1/admin/notices/{n['id']}").json()
    assert (one["seen"], one["done"], one["waiting"]) == (1, 1, [])
    # not theirs, or a made-up action: refused
    assert as_(ppl.noida).post(f"/api/v1/notices/{n['id']}/done").status_code == 404
    assert d.post(f"/api/v1/notices/{n['id']}/delete").status_code == 404     # no such action


def test_order_scheduled_and_ended(ppl, django_capture_on_commit_callbacks):
    now = timezone.now()
    new(ppl.admin, level="info", title="Info")
    new(ppl.admin, level="urgent", title="Urgent")
    new(ppl.admin, title="Later", starts_at=now + timedelta(hours=2))
    gone = new(ppl.admin, title="Ended").json()
    over = new(ppl.admin, title="Over").json()
    Notice.objects.filter(pk=over["id"]).update(ends_at=now - timedelta(hours=1))   # ran its time
    with mock.patch("apps.notify.tasks.refresh_notices.delay") as nudge:
        with django_capture_on_commit_callbacks(execute=True):
            assert ppl.admin.post(f"/api/v1/admin/notices/{gone['id']}/end").json()["status"] == (
                "ended")
        assert ppl.nowhere.id in nudge.call_args.args[0]              # open apps drop it at once
    assert ppl.admin.post(f"/api/v1/admin/notices/{gone['id']}/end").status_code == 409
    assert ppl.admin.post("/api/v1/admin/notices/999999/end").status_code == 404
    rows = mine(as_(ppl.nowhere))
    assert [(r["title"], r["live"]) for r in rows] == [
        ("Urgent", True), ("Info", True), ("Over", False)]   # not yet: Later; withdrawn: never
    statuses = {r["title"]: r["status"] for r in ppl.admin.get("/api/v1/admin/notices")
                .json()["results"]}
    assert statuses == {"Info": "live", "Urgent": "live", "Later": "scheduled", "Ended": "ended",
                        "Over": "ended"}


def test_checks_what_admin_sends(ppl):
    now = timezone.now()
    bad = {"title": "", "level": "loud", "audience": "everyone", "cities": ["paris"],
           "ends_at": now - timedelta(minutes=5)}
    r = new(ppl.admin, **bad)
    assert set(r.json()) >= {"title", "level", "audience", "cities"}
    assert "ends_at" in new(ppl.admin, ends_at=now - timedelta(minutes=5)).json()
    assert "ends_at" in new(ppl.admin, ends_at=now + timedelta(days=91)).json()
    assert "ends_at" in new(ppl.admin, starts_at=now + timedelta(days=2),
                            ends_at=now + timedelta(days=1)).json()


def test_only_admin_writes_notices(ppl):
    ops, _ = ppl.api_as(Role.OPS)
    assert new(ops).status_code == 403
    assert ops.get("/api/v1/admin/notices").status_code == 403


def test_push_goes_once_and_only_when_it_starts(ppl, django_capture_on_commit_callbacks):
    now = timezone.now()
    with mock.patch("apps.notify.tasks.push.delay") as push:
        with django_capture_on_commit_callbacks(execute=True):
            info = new(ppl.admin, level="info", push=True).json()          # info never pushes
            urgent = new(ppl.admin, level="urgent", cities=["noida"], title="Rain").json()
            later = new(ppl.admin, level="important", push=True, title="Later",
                        starts_at=now + timedelta(hours=1)).json()
        assert (info["push"], urgent["push"]) == (False, True)
        assert list(Notification.objects.filter(kind="notice").values_list("user", "title")) == [
            (ppl.noida.id, "Rain")]
        assert notices.push_due() == 0                                    # never twice
        Notice.objects.filter(pk=later["id"]).update(starts_at=now)
        assert notices.push_due() == 1
        assert Notification.objects.filter(kind="notice", title="Later").count() == 3
        assert push.call_count == 2


def test_admin_sets_a_persons_cities(ppl, make_user):
    u = make_user(Role.EXPERT)
    r = ppl.admin.patch(f"/api/v1/users/{u.id}", {"cities": ["noida", "delhi", "noida"]},
                        format="json")
    assert r.status_code == 200 and r.json()["cities"] == ["noida", "delhi"]
    r = ppl.admin.patch(f"/api/v1/users/{u.id}", {"cities": ["paris"]}, format="json")
    assert r.status_code == 400


def test_an_update_push_reaches_only_older_phones(ppl):
    def phone(user, version, token="t"):
        Device.objects.create(user=user, push_token=token, app_version=version)

    phone(ppl.delhi, "107")                     # already on the new build
    phone(ppl.noida, "105")                     # older
    phone(ppl.nowhere, "")                      # never said: older than the builds that say
    phone(ppl.ops, "106", token="")             # no push token: can't be reached
    with mock.patch("apps.notify.tasks.push.delay"):
        assert tell_old_phones(107, "0.5.10", "Photo keeps your place\nClearer message", True) == 2
        rows = Notification.objects.filter(kind="update")
        assert set(rows.values_list("user", flat=True)) == {ppl.noida.id, ppl.nowhere.id}
        assert rows.get(user=ppl.noida).title == "Update Vayu to 0.5.10"
        tell_old_phones(108, "0.5.11", "Photo keeps your place\nClearer message", False)
        assert Notification.objects.filter(title="Vayu 0.5.11 is ready").get(user=ppl.noida).body == (
            "Photo keeps your place")


def test_the_silent_refresh_reaches_each_phone_once(ppl):
    from apps.notify import tasks

    Device.objects.create(user=ppl.delhi, push_token="a")
    Device.objects.create(user=ppl.delhi, push_token="a")             # same phone, signed in again
    Device.objects.create(user=ppl.noida, push_token="")              # no token
    with mock.patch.object(tasks.fcm, "credential", return_value={}), \
            mock.patch.object(tasks.fcm, "send", return_value=True) as send:
        assert tasks.refresh_notices([ppl.delhi.id, ppl.noida.id]) == 1
    send.assert_called_once_with("a", {"refresh": "notices"}, priority="NORMAL")   # shows nothing: not HIGH
    assert tasks.refresh_notices([]) == 0                             # no credential: nothing


def test_ending_a_notice_early(ppl, django_capture_on_commit_callbacks):
    now = timezone.now()
    later = new(ppl.admin, title="Later", starts_at=now + timedelta(hours=2)).json()
    with mock.patch("apps.notify.tasks.refresh_notices.delay") as nudge:
        with django_capture_on_commit_callbacks(execute=True):
            ended = ppl.admin.post(f"/api/v1/admin/notices/{later['id']}/end").json()
        assert ended["status"] == "ended" and not nudge.called       # never started: nobody to tell
    with mock.patch("apps.notify.tasks.push.delay"), \
            mock.patch("apps.notify.tasks.refresh_notices.delay"):
        with django_capture_on_commit_callbacks(execute=True):
            rain = new(ppl.admin, level="urgent", title="Rain").json()
        assert Notification.objects.filter(kind="notice", title="Rain").exists()
        with django_capture_on_commit_callbacks(execute=True):
            ppl.admin.post(f"/api/v1/admin/notices/{rain['id']}/end")
    assert not Notification.objects.filter(kind="notice", title="Rain").exists()  # bell too
