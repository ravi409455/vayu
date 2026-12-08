import pytest
from django.core.management import call_command

from apps.accounts.models import Role
from apps.forms.models import Form, FormVersion, MasterList, MasterListItem


def custom_form(admin, key="pdi", name=None):
    """A custom form with an open draft: new, or (when it already exists) a fresh draft of it.
    A new one asks the chassis number first, as the seeded forms do (an ordinary question since
    2026-12-08: required, with the scan button)."""
    f = Form.objects.filter(key=key).first()
    if f is None:
        r = admin.post("/api/v1/forms", {"key": key, "name": name or key.upper()}, format="json")
        assert r.status_code == 201, r.json()
        v = r.json()["draft_version"]["id"]
        sec = admin.get(f"/api/v1/form-versions/{v}").json()["pages"][0]["sections"][0]["id"]
        made = admin.post(f"/api/v1/sections/{sec}/fields", {
            "key": "chassis_no", "label": "Chassis number", "type": "short_text",
            "required": True, "config": {"scan": True}}, format="json")
        assert made.status_code == 201, made.json()
        return admin.get(f"/api/v1/forms/{r.json()['id']}").json()
    if not f.versions.filter(status="draft").exists():
        assert admin.post(f"/api/v1/forms/{f.id}/drafts").status_code == 201
    return admin.get(f"/api/v1/forms/{f.id}").json()


def publish_draft(admin, form_id):
    f = admin.get(f"/api/v1/forms/{form_id}").json()
    v = f["draft_version"]["id"]
    rv = admin.get(f"/api/v1/form-versions/{v}").json()["row_version"]
    r = admin.post(f"/api/v1/form-versions/{v}/publish", {"row_version": rv}, format="json")
    assert r.status_code == 200, r.json()


@pytest.fixture
def env(db, api_as, make_user):
    """Seeded lists + a published booking form + one client per role."""
    call_command("seed_master_lists")
    MasterListItem.objects.create(list=MasterList.objects.get(key="city"), key="delhi",
                                  label="Delhi")
    MasterListItem.objects.create(list=MasterList.objects.get(key="car_make_model"),
                                  key="maruti_victoris", label="Maruti Victoris")
    admin, admin_user = api_as(Role.ADMIN)
    v = Form.objects.get(type="booking").versions.get(status="draft").id
    assert admin.post(f"/api/v1/form-versions/{v}/publish",
                      {"row_version": admin.get(f"/api/v1/form-versions/{v}").json()["row_version"]},
                      format="json").status_code == 200
    publish_draft(admin, custom_form(admin)["id"])          # the form BASE bookings point at
    ops, ops_user = api_as(Role.OPS)
    expert, expert_user = api_as(Role.EXPERT)
    return type("Env", (), {"admin": admin, "admin_user": admin_user, "ops": ops,
                            "ops_user": ops_user, "expert": expert, "expert_user": expert_user,
                            "make_user": staticmethod(make_user)})


BASE = {"booking_id": "SA37926", "customer_name": "Asha", "customer_phone": "9876543210",
        "address": "12 MG Road", "city": "delhi", "inspection_date": "2026-10-14",
        "inspection_time": "15:30", "inspection_type": "pdi", "car_make_model": "maruti_victoris"}


def answers(**over):
    return {**BASE, **over}


def create(client, **over):
    return client.post("/api/v1/bookings", {"answers": answers(**over)}, format="json")


@pytest.fixture
def booking(env):
    r = create(env.ops)
    assert r.status_code == 201, r.json()
    return r.json()


__all__ = ["env", "booking", "create", "answers", "BASE", "Form", "FormVersion", "custom_form",
           "publish_draft"]
