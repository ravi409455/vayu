"""An expert's home and travel rate (docs/plan-expert-day-api.md): only experts have them, only a
caller with users.travel sees them (Admin always; Ops if an Admin grants it), only Admin changes
them, never the expert on their own profile; every change is audited without the values."""
import pytest

from apps.accounts.models import AuditLog, Role, User

pytestmark = pytest.mark.django_db
HOME = {"home_lat": "12.971600", "home_lng": "77.594600", "travel_rate": "4.50"}


@pytest.fixture
def people(api_as):
    admin, _ = api_as(Role.ADMIN)
    ops, _ = api_as(Role.OPS)
    expert, me = api_as(Role.EXPERT)
    return admin, ops, expert, me


def test_admin_sets_and_sees_them_and_it_is_audited(people):
    admin, _, _, me = people
    r = admin.patch(f"/api/v1/users/{me.id}", HOME, format="json")
    assert r.status_code == 200, r.json()
    assert {k: r.json()[k] for k in HOME} == HOME
    me.refresh_from_db()
    assert str(me.home_lat) == "12.971600" and str(me.travel_rate) == "4.50"
    [row] = AuditLog.objects.filter(action="user.travel_change")
    assert "12.97" not in row.summary and "4.5" not in row.summary
    admin.patch(f"/api/v1/users/{me.id}", {"name": "Same home"}, format="json")
    assert AuditLog.objects.filter(action="user.travel_change").count() == 1   # only on a change


def test_ops_see_them_only_when_granted_and_never_set_them(people):
    admin, ops, _, me = people
    User.objects.filter(pk=me.pk).update(**HOME)
    assert "home_lat" not in ops.get(f"/api/v1/users/{me.id}").json()
    assert all("travel_rate" not in u for u in ops.get("/api/v1/users").json()["results"])
    r = admin.put("/api/v1/roles/ops/permissions",
                  {"permissions": {"users.view": "all", "users.travel": "all"}}, format="json")
    assert r.status_code == 200, r.json()
    assert ops.get(f"/api/v1/users/{me.id}").json()["travel_rate"] == "4.50"
    assert ops.patch(f"/api/v1/users/{me.id}", {"travel_rate": "9"},
                     format="json").status_code == 403


def test_the_expert_never_sees_their_own(people):
    _, _, expert, me = people
    User.objects.filter(pk=me.pk).update(**HOME)
    body = expert.get("/api/v1/auth/me").json()
    assert not {"home_lat", "home_lng", "travel_rate"} & set(body.get("user", body))


@pytest.mark.parametrize("bad", [{"home_lat": "12.9"}, {"home_lat": "91", "home_lng": "1"},
                                 {"home_lat": "1", "home_lng": "181"}, {"travel_rate": "-1"},
                                 {"travel_rate": "10001"}])
def test_bad_values_are_refused(people, bad):
    admin, _, _, me = people
    assert admin.patch(f"/api/v1/users/{me.id}", bad, format="json").status_code == 400


def test_only_experts_have_them_and_a_role_change_clears_them(people):
    admin, _, _, me = people
    ops_user = User.objects.filter(role=Role.OPS).get()
    # sent for a non-expert (a form switched from Expert): ignored, never refused (beta #1-2)
    assert admin.patch(f"/api/v1/users/{ops_user.id}", HOME, format="json").status_code == 200
    ops_user.refresh_from_db()
    assert ops_user.travel_rate is None and ops_user.home_lat is None
    r = admin.post("/api/v1/users", {"username": "o2", "name": "O", "role": "ops",
                                     "password": "Temp-pass-123", **HOME},
                   format="json")
    assert r.status_code == 201, r.json()
    o2 = User.objects.get(username="o2")
    assert o2.travel_rate is None and o2.cities == []
    r = admin.post("/api/v1/users", {"username": "e2", "name": "E", "role": "expert",
                                     "password": "Temp-pass-123", **HOME}, format="json")
    assert r.status_code == 201 and r.json()["travel_rate"] == "4.50"
    assert AuditLog.objects.filter(action="user.travel_change").count() == 1
    admin.patch(f"/api/v1/users/{me.id}", HOME, format="json")
    assert admin.patch(f"/api/v1/users/{me.id}", {"role": "ops"}, format="json").status_code == 200
    me.refresh_from_db()
    assert me.home_lat is None and me.home_lng is None and me.travel_rate is None
    assert admin.patch(f"/api/v1/users/{me.id}", {"home_lat": None, "home_lng": None},
                       format="json").status_code == 200
