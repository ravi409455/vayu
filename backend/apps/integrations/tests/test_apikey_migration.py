"""Migration 0006, run for real: keys in the old shape (field lists, the delete switch, booking
actions, users: true) become per-form operations, never more than the old key could do."""
import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.forms.models import Form, FormType

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)
BEFORE = [("integrations", "0005_api_key_actions")]
AFTER = [("integrations", "0006_api_key_permissions")]


def migrate(targets):
    MigrationExecutor(connection).migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


@pytest.fixture
def old_apps():
    for key, kind in (("booking", FormType.BOOKING), ("pdi", FormType.CUSTOM),
                      ("start", FormType.START), ("sh", FormType.ENTRY)):
        Form.objects.get_or_create(key=key, defaults={"type": kind, "name": key})
    yield migrate(BEFORE)
    migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
    from django.contrib.contenttypes.models import ContentType

    ContentType.objects.clear_cache()  # later tests flush the database (as test_form_type_migration)


def test_old_keys_keep_what_they_could_do_and_gain_nothing(old_apps):
    ApiKey = old_apps.get_model("integrations", "ApiKey")

    def key(prefix, scope, **flags):
        ApiKey.objects.create(name=prefix, prefix=prefix, key_hash="x", scope=scope, **flags)

    key("all", {"forms": {"booking": ["*"], "sh": ["*"]}, "users": True})
    key("some", {"forms": {"booking": ["customer_name"], "start": ["late_reason"]}},
        allow_delete=True, allowed_actions=["cancel"])
    key("pdionly", {"forms": {"pdi": ["chassis_no"]}}, allow_delete=True,
        allowed_actions=["cancel"])
    key("gone", {"forms": {"ghost": ["*"], "pdi": ["*"]}})
    # rockwell's key, an Admin having removed EV and the user list: never widened, and setup
    # remembers what it gave so it does not give EV back
    key("Rockwell", {"forms": {"pdi": ["door"], "start": ["late_reason"],
                               "booking": ["customer_name", "lead_owner"]}})
    migrate(AFTER)
    from apps.integrations.models import ApiKey as Now

    scopes = {k.prefix: k.scope for k in Now.objects.all()}
    assert scopes["all"] == {"forms": {"booking": ["create", "read", "update"],
                                       "sh": ["create", "read", "update"]}, "users": ["read"]}
    assert scopes["some"] == {"forms": {"booking": ["create", "read", "update", "delete"],
                                        "start": ["read"]}}           # the Check-in: read only
    # the delete switch and the actions only counted with the booking form: nothing gained
    assert scopes["pdionly"] == {"forms": {"pdi": ["read", "update"]}}
    assert scopes["gone"] == {"forms": {"pdi": ["read", "update"]}}   # a form that is gone: left out
    assert scopes["Rockwell"] == {"forms": {"pdi": ["read", "update"], "start": ["read"],
                                            "booking": ["read"]}}
    rockwell = Now.objects.get(prefix="Rockwell")
    assert "ev" in rockwell.setup_grants and "users" in rockwell.setup_grants
