"""The setup's runs on an empty platform: the first run publishes everything, later runs keep the
Admin's work, and the command adds staff. (What the built forms hold: test_setup_forms.py.)"""
import pytest

from apps.accounts.models import Role, User
from apps.media.tests.conftest import s3  # noqa: F401  (in-memory storage for the logo)
from apps.platform.tests.test_setup_forms import put_all

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return User.objects.create_user(username="setup_admin", password="x" * 12, role=Role.ADMIN)


def test_every_form_publishes_and_a_second_run_changes_nothing(admin):
    first = put_all(admin)
    assert all(r.startswith("published") for r in first.values()), first
    assert put_all(admin) == {k: "kept" for k in first}               # the Admin's now (H-11)
    assert put_all(admin, force=True) == {k: "unchanged" for k in first}


def test_the_setup_command_runs_twice_and_adds_staff_from_the_file(tmp_path, s3):  # noqa: F811
    from django.core.management import call_command

    staff = tmp_path / "staff.csv"
    staff.write_text("username,name,role,phone,password\nboss,Boss,admin,,\n"
                     "e1,Expert One,expert,9800000001,Secret-pass-1\n")
    from io import StringIO

    first = StringIO()
    call_command("setup_platform", users=str(staff), stdout=first)
    assert User.objects.get(username="e1").check_password("Secret-pass-1")
    assert User.objects.get(username="boss").must_change_password
    # F-233: the made-up password is in a file only the operator reads, never in the output
    made = (tmp_path / "staff.csv.passwords").read_text().split()
    assert made[0] == "boss" and User.objects.get(username="boss").check_password(made[1])
    assert made[1] not in first.getvalue()
    assert (tmp_path / "staff.csv.passwords").stat().st_mode & 0o777 == 0o600

    out = StringIO()
    call_command("setup_platform", users=str(staff), stdout=out)
    assert "published" not in out.getvalue() and "users added: 0" in out.getvalue()


def test_a_forced_setup_needs_the_server_name_and_keeps_the_admins_disclaimer(tmp_path, s3,  # noqa: F811
                                                                                settings):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    from apps.reports import shared
    from apps.reports.models import SharedItem

    staff = tmp_path / "staff.csv"
    staff.write_text("username,name,role,phone,password\nboss,Boss,admin,,Boss-pass-123\n")
    call_command("setup_platform", users=str(staff))
    boss = User.objects.get(username="boss")
    item = SharedItem.objects.get(key="disclaimer")
    content = item.revisions.get(revision=item.revision).content
    edited = {"parts": [{**content["parts"][0], "html": "<p>ADMIN LEGAL</p>"}]}
    shared.save(boss, "snippet", "disclaimer", "Report disclaimer", edited)
    call_command("setup_platform")                                      # a plain re-run
    item.refresh_from_db()
    assert "ADMIN LEGAL" in str(item.revisions.get(revision=item.revision).content)
    settings.SERVER_NAME = "prod-1"
    with pytest.raises(CommandError, match="server's name"):
        call_command("setup_platform", force=True, confirm="wrong")
    call_command("setup_platform", force=True, confirm="prod-1")
    item.refresh_from_db()
    assert "ADMIN LEGAL" not in str(item.revisions.get(revision=item.revision).content)


def test_a_new_server_starts_with_the_real_staff(tmp_path, monkeypatch, s3):  # noqa: F811
    """No users file and no Admin yet: the staff of setup/staff.csv, each with a password of
    their own to change at first sign-in; a second run adds nobody."""
    from io import StringIO

    from django.core.management import call_command

    monkeypatch.chdir(tmp_path)
    call_command("setup_platform", stdout=StringIO())
    staff = {u.username: u for u in User.objects.all()}
    assert len(staff) == 19 and all(u.must_change_password for u in staff.values())
    assert sorted(u.username for u in staff.values() if u.role == Role.ADMIN) == \
        ["nitish690", "ravi386"]
    rahul = staff["rahul155"]
    assert (rahul.name, rahul.phone, rahul.email, len(rahul.cities)) == \
        ("Rahul Kumar", "9716753155", "", 8)
    assert staff["sandeep751"].cities == ["bangalore"] and staff["amit764"].cities == []
    made = dict(line.split() for line in (tmp_path / "staff.csv.passwords").read_text().splitlines())
    assert len(made) == 19 and rahul.check_password(made["rahul155"])
    # every expert has a home and ₹ per km (copied once from Clappia's Expert Master)
    experts = [u for u in staff.values() if u.role == Role.EXPERT]
    assert len(experts) == 14
    assert all(u.home_lat is not None and u.home_lng is not None and u.travel_rate == 4
               for u in experts)
    assert all(u.home_lat is None and u.travel_rate is None
               for u in staff.values() if u.role != Role.EXPERT)
    User.objects.filter(pk=rahul.pk).update(travel_rate=5)          # Admin › Users changed it
    out = StringIO()
    call_command("setup_platform", stdout=out)
    assert "users added: 0" in out.getvalue() and User.objects.count() == 19
    assert "expert homes set: 0" in out.getvalue()
    assert User.objects.get(pk=rahul.pk).travel_rate == 5            # never overwritten


def test_a_staff_file_home_must_be_a_location_and_only_an_expert_s(tmp_path):
    from django.core.management import CommandError

    from apps.platform.management.commands.setup_platform import read_users

    staff = tmp_path / "staff.csv"
    head = "username,name,role,phone,email,cities,home,travel_rate\n"
    for line, why in [("e1,E,expert,9000000001,,,28.4,4", "latitude, longitude"),
                      ('e1,E,expert,9000000001,,,"91, 77",4', "latitude, longitude"),
                      ('e1,E,expert,9000000001,,,"28.4, 77",-1', "latitude, longitude"),
                      ('o1,O,ops,9000000002,,,"28.4, 77",4', "an expert's")]:
        staff.write_text(head + line + "\n")
        with pytest.raises(CommandError, match=why):
            read_users(str(staff))


def test_a_staff_file_with_a_city_not_in_the_list_or_for_ops_is_refused(tmp_path):
    from django.core.management import CommandError, call_command

    for row in ("e1,E,expert,,,Timbuktu", "o1,O,ops,,,Delhi NCR"):
        staff = tmp_path / "staff.csv"
        staff.write_text(f"username,name,role,phone,email,cities\nboss,Boss,admin,,,\n{row}\n")
        with pytest.raises(CommandError, match="cities are an expert's"):
            call_command("setup_platform", users=str(staff))
    assert not User.objects.exists()


def test_the_setup_connects_rockwell_once_when_its_address_is_set(tmp_path, s3, monkeypatch):  # noqa: F811
    from io import StringIO

    from django.core.management import call_command

    from apps.integrations import webhooks
    from apps.integrations.models import ApiKey, Integration

    monkeypatch.chdir(tmp_path)
    out = StringIO()
    call_command("setup_platform", stdout=out)                 # not set: nothing made
    assert "rockwell: skipped" in out.getvalue()
    assert not Integration.objects.filter(name__startswith="Rockwell").exists()
    monkeypatch.setattr(webhooks, "resolve", lambda host: ["93.184.216.34"])   # a public address
    monkeypatch.setenv("ROCKWELL_URL", "https://rockwell.example.com/vayu/events")
    monkeypatch.setenv("ROCKWELL_TOKEN", "t0ken")
    call_command("setup_platform", stdout=StringIO())
    hooks = {i.name: i for i in Integration.objects.filter(name__startswith="Rockwell")}
    assert set(hooks) == {"Rockwell: Slack (PDI)", "Rockwell: Slack (Used Car)",
                          "Rockwell: Slack (EV)", "Rockwell: Slack (Start)"}
    pdi = hooks["Rockwell: Slack (PDI)"]
    assert pdi.event == "inspection.submitted" and pdi.body_mode == "custom"
    assert pdi.headers == [{"key": "Authorization", "value": "Bearer t0ken"}]
    assert hooks["Rockwell: Slack (Start)"].event == "checkin.completed"
    key = ApiKey.objects.get(name="Rockwell")
    assert key.scope == {"forms": {"pdi": ["read", "update"], "used_car": ["read", "update"],
                                   "ev": ["read", "update"], "review": ["read", "update"],
                                   "start": ["read"], "booking": ["read"]},
                         "users": ["read"]}
    shown = (tmp_path / "rockwell-api-key.txt")
    assert shown.read_text().startswith("vk_") and shown.stat().st_mode & 0o777 == 0o600
    assert pdi.body["inspection_text"] == "{{result.text}}"
    # a hook made before the AI summary (P4) gets the new values; the Admin's changes stay
    pdi.body = {k: v for k, v in pdi.body.items()
                if k not in ("inspection_text", "customer_name")} | {
        "car": "{{job.type}}"}
    pdi.save()
    out = StringIO()
    call_command("setup_platform", stdout=out)                 # again: kept, nothing new
    assert "updated for the AI summary: PDI" in out.getvalue()
    pdi.refresh_from_db()
    assert pdi.body["inspection_text"] == "{{result.text}}" and pdi.body["car"] == "{{job.type}}"
    assert "customer_name" not in pdi.body                     # the Admin removed it: stays out
    from apps.accounts.models import AuditLog
    assert AuditLog.objects.filter(action="integration.update", target_id=str(pdi.id)).count() == 1
    out = StringIO()
    call_command("setup_platform", stdout=out)
    assert "already there" in out.getvalue()
    assert Integration.objects.filter(name__startswith="Rockwell").count() == 4
    assert ApiKey.objects.filter(name="Rockwell").count() == 1
    key = ApiKey.objects.get(name="Rockwell")
    # the Admin narrows PDI, removes Booking and the user list, adds Service history
    key.scope = {"forms": {"pdi": ["read"], "used_car": ["read", "update"],
                           "service_history": ["create", "read"]}}
    key.save()
    call_command("setup_platform", stdout=StringIO())
    key.refresh_from_db()
    assert key.scope == {"forms": {"pdi": ["read"], "used_car": ["read", "update"],
                                   "service_history": ["create", "read"]}}   # all as the Admin left it
    # a key from before setup kept count (made before rockwell read bookings): what it lacks is
    # added once, audited; removed again by the Admin, it stays removed
    key.setup_grants = []
    key.save()
    call_command("setup_platform", stdout=StringIO())
    key.refresh_from_db()
    assert key.scope["forms"]["booking"] == ["read"] and key.scope["users"] == ["read"]
    assert key.scope["forms"]["pdi"] == ["read"]                   # narrowed: stays narrowed
    assert AuditLog.objects.filter(action="api_key.update", summary__contains="setup added").exists()
    key.scope = {"forms": {"pdi": ["read"]}}
    key.save()
    call_command("setup_platform", stdout=StringIO())
    key.refresh_from_db()
    assert key.scope == {"forms": {"pdi": ["read"]}}


def test_rockwell_check_in_hook_waits_for_the_travel_section(tmp_path, s3, monkeypatch, settings):  # noqa: F811
    """A server whose check-in has no Travel section yet (no app with Lookup, 2026-12-10 staging)
    still gets every rockwell hook; the check-in's two Travel values come with a later setup."""
    from io import StringIO

    from django.core.management import call_command

    from apps.integrations import webhooks
    from apps.integrations.models import ApiKey, Integration

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(webhooks, "resolve", lambda host: ["93.184.216.34"])
    monkeypatch.setenv("ROCKWELL_URL", "https://rockwell.example.com/vayu/events")
    monkeypatch.setenv("ROCKWELL_TOKEN", "t0ken")
    settings.SERVER_KIND, settings.SERVER_NAME, settings.LOOKUP_APP_BUILD = "staging", "st-1", 0
    out = StringIO()
    call_command("setup_platform", stdout=out)
    assert "skipped" not in out.getvalue().split("rockwell:")[-1].splitlines()[0]
    start = Integration.objects.get(name="Rockwell: Slack (Start)")
    assert "coming_from" not in start.body and "previous_booking" not in start.body
    assert start.body["booking_id"] and ApiKey.objects.filter(name="Rockwell").exists()
    call_command("setup_platform", stdout=StringIO())           # still no Travel section: kept
    start.refresh_from_db()
    assert "coming_from" not in start.body
    # the app with Lookup is out: setup publishes the Travel section, then adds the two values
    settings.SERVER_KIND = "local"
    call_command("setup_platform", force=True, confirm="st-1", stdout=StringIO())
    out = StringIO()
    call_command("setup_platform", stdout=out)
    start.refresh_from_db()
    assert start.body["coming_from"] == "{{start.coming_from}}"
    assert start.body["previous_booking"] == "{{start.previous_booking}}"
