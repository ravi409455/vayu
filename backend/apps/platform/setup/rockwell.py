"""The connection to rockwell (docs/plan-rockwell-integration.md): the four webhooks that send
finished inspections and check-ins to rockwell (Slack cards; rockwell then fills the inspection
in), and the API key rockwell writes back with. Made by setup_platform when ROCKWELL_URL (its
/vayu/events address) and ROCKWELL_TOKEN (the Bearer token rockwell expects) are set; once made
they are the Admin's and are kept, like the forms. The bodies send words (`| label`) and the
values the Slack card needs (rockwell's vayu_bridge/messages.py lists the keys)."""
import os

from rest_framework.exceptions import ValidationError

from apps.accounts import audit
from apps.accounts.models import User
from apps.core.errors import CodedError
from apps.forms.models import Form
from apps.integrations import apikeys
from apps.integrations.models import ApiKey, Integration
from apps.integrations.serializers import IntegrationSerializer

INSPECTION = {
    "booking_id": "{{booking.booking_id}}", "type": "{{job.type}}", "expert": "{{job.expert}}",
    "customer_name": "{{booking.customer_name}}", "link": "{{job.link}}",
    "inspection_date": "{{booking.inspection_date | label}}",
    "inspection_time": "{{booking.inspection_time}}", "car": "{{booking.car_make_model | label}}",
    "car_company": "{{inspection.car_company | label}}", "variant": "{{inspection.variant}}",
    "chassis_no": "{{inspection.chassis_no}}",
    "late": "{{job.late}}", "late_minutes": "{{job.late_minutes}}",
    "too_quick": "{{job.too_quick}}", "duration": "{{job.duration_minutes}}",
    "min_minutes": "{{job.min_minutes}}", "defects": "{{result.defects | label}}",
    "rating": "{{result.overall}}",
    "tyre_driver_front": "{{inspection.driver_front_tyre_manufacturing_date | label}}",
    "tyre_driver_back": "{{inspection.driver_back_tyre_manufacturing_date | label}}",
    "tyre_passenger_back": "{{inspection.passenger_back_tyre_manufacturing_date | label}}",
    "tyre_passenger_front": "{{inspection.passenger_front_tyre_manufacturing_date | label}}",
    "any_issues": "{{inspection.any_issues_found_in_the_car | label}}",
    "issue_photos": "{{link.photos.photos_of_issues}}", "car_photo": "{{link.photos.front}}",
    "delayed_45": "{{inspection.inspection_45_minutes_delayed | label}}",
    "late_amount": "{{inspection.delay_amount}}",
    "late_payment_mode": "{{inspection.delay_payment_mode | label}}",
    "late_payment_screenshot": "{{link.photos.delay_payment_screenshot}}",
    "lead_owner": "{{booking.lead_owner | label}}", "pending_amount": "{{booking.pending_amount}}",
    "taking_payment": "{{end.taking_payment | label}}", "payment_amount": "{{end.payment_amount}}",
    "payment_mode": "{{end.payment_mode | label}}",
    "payment_screenshot": "{{link.photos.payment_screenshot}}",
    # the AI summary (P4): the whole inspection as text (any_issues above is the comments)
    "inspection_text": "{{result.text}}",
}
P4_VALUES = ("inspection_text",)
# the check-in's Travel section (a Lookup): a server without it yet (no app with Lookup) gets the
# check-in hook without these, and they are added by a later setup once the section is there
TRAVEL_VALUES = ("coming_from", "previous_booking")
USED_CAR = {**INSPECTION,
            "registration_number": "{{inspection.car_registration_number}}",
            "km": "{{inspection.car_km_current_reading}}",
            "model": "{{inspection.car_registration_year_model}}",
            "transmission": "{{inspection.transmission_type | label}}",
            "fuel": "{{inspection.fuel_type | label}}",
            "service_history_taken": "{{booking.service_history_taken | label}}"}
CHECKIN = {
    "booking_id": "{{booking.booking_id}}", "number": "{{checkin.number}}",
    "expert": "{{checkin.expert}}", "type_name": "{{booking.inspection_type | label}}",
    "customer_name": "{{booking.customer_name}}", "selfie": "{{link.photos.selfie}}",
    "location": "{{start.checkin_gps}}", "arrived": "{{start.checkin_time | label}}",
    "booked_date": "{{booking.inspection_date | label}}",
    "booked_time": "{{booking.inspection_time}}", "late": "{{job.late}}",
    "late_minutes": "{{job.late_minutes}}", "late_reason": "{{start.late_reason | label}}",
    "missing_files": "{{checkin.missing_files}}", "lead_owner": "{{booking.lead_owner | label}}",
    "link": "{{job.link}}",
    # for the conveyance: where the expert came from (the Lookup's {id, label, copied})
    "coming_from": "{{start.coming_from}}", "previous_booking": "{{start.previous_booking}}",
}
HOOKS = [("pdi", "inspection.submitted", INSPECTION),
         ("used_car", "inspection.submitted", USED_CAR),
         ("ev", "inspection.submitted", INSPECTION),
         ("start", "checkin.completed", CHECKIN)]
KEY_NAME = "Rockwell"
# what rockwell may do (owner, 2026-12-10: per form create / read / update / delete): it fills in
# the inspection (manufacturing date, car, cover photo, Slack thread) and asks for its report;
# writes the conveyance km into the Review and reads Approved? before an expert's day goes to
# Slack; reads the day's check-ins, each booking's customer and lead owner (the 9 PM "Reviews to
# approve" post), and the user list (experts' home and ₹ per km). Nothing else.
FORMS: dict[str, list[str]] = {
    "pdi": ["read", "update"], "used_car": ["read", "update"], "ev": ["read", "update"],
    "review": ["read", "update"], "start": ["read"], "booking": ["read"]}


def apply(admin: User) -> tuple[str, str | None]:
    """(what was done, the new API key shown once or None)."""
    url, token = os.environ.get("ROCKWELL_URL", ""), os.environ.get("ROCKWELL_TOKEN", "")
    if not url or not token:
        return "skipped (ROCKWELL_URL and ROCKWELL_TOKEN not set)", None
    made: list[str] = []
    updated: list[str] = []
    for key, event, body in HOOKS:
        form = Form.objects.filter(key=key, is_active=True).first()
        if form is None:
            continue
        name = f"Rockwell: Slack ({form.name})"
        old_hook = Integration.objects.filter(form=form, name=name).first()
        if old_hook is not None:
            if key == "start" and _add_travel(old_hook, body):
                audit.record(admin, "integration.update", "integration", old_hook.id,
                             f"{name}: added {', '.join(TRAVEL_VALUES)} (setup, Travel section)")
                updated.append(form.name)
            # the Admin's now: kept as it is, but a hook made before the AI summary (P4) gets
            # its two values once; anything else the Admin removed stays removed
            if event == "inspection.submitted" and old_hook.body_mode == "custom" \
                    and isinstance(old_hook.body, dict) \
                    and not set(P4_VALUES) & set(old_hook.body):
                old_hook.body = {**old_hook.body, **{k: body[k] for k in P4_VALUES}}
                old_hook.save(update_fields=["body"])
                audit.record(admin, "integration.update", "integration", old_hook.id,
                             f"{name}: added {', '.join(P4_VALUES)} (setup, AI summary)")
                updated.append(form.name)
            continue
        hook = {"form": form.id, "name": name, "event": event, "method": "POST", "url": url,
                "headers": [{"key": "Authorization", "value": f"Bearer {token}"}],
                "body_mode": "custom", "include_data": True}
        s, why = _check({**hook, "body": body})
        if why and key == "start" and _travel_missing(why):
            s, why = _check({**hook, "body": {k: v for k, v in body.items()
                                              if k not in TRAVEL_VALUES}})
        if why:
            # rockwell is optional: the rest of setup goes on; run it again once fixed
            return f"skipped: {name}: {why}", None
        Integration.objects.create(**s.validated_data, created_by=admin)
        made.append(form.name)
    shown, key_note = _key(admin)
    done = f"webhooks made: {', '.join(made) or 'none (already there)'}" + (
        f"; updated for the AI summary: {', '.join(updated)}" if updated else "")
    return done + key_note, shown


def _check(data: dict) -> tuple[IntegrationSerializer, object]:
    s = IntegrationSerializer(data=data)
    try:
        return s, None if s.is_valid() else s.errors
    except CodedError as e:                           # the address check (DNS, blocked host)
        return s, e.detail


def _travel_missing(why: object) -> bool:
    """The refusal is only that the check-in has no Travel section yet."""
    return isinstance(why, dict) and why.get("code") == "UNKNOWN_VALUE" \
        and str(why.get("ref", "")).split(".")[-1] in TRAVEL_VALUES


def _add_travel(hook: Integration, body: dict) -> bool:
    """A check-in hook made before the Travel section gets its two values once the form has them
    (anything else the Admin removed stays removed)."""
    if hook.body_mode != "custom" or not isinstance(hook.body, dict) \
            or set(TRAVEL_VALUES) & set(hook.body):
        return False
    s = IntegrationSerializer(hook, data={
        "body": {**hook.body, **{k: body[k] for k in TRAVEL_VALUES}}}, partial=True)
    try:
        s.is_valid(raise_exception=True)
    except (CodedError, ValidationError):      # the Travel section is not there yet
        return False
    hook.body = s.validated_data["body"]
    hook.save(update_fields=["body"])
    return True


def _key(admin: User) -> tuple[str | None, str]:
    """Rockwell's API key: made with the forms it needs (the active ones), or, once made, given
    a form it newly needs once (setup_grants remembers what setup gave): what an Admin removed
    or narrowed stays as the Admin left it. (the key shown once or None, what was done)"""
    active = set(Form.objects.filter(key__in=list(FORMS), is_active=True)
                 .values_list("key", flat=True))
    needed = {k: v for k, v in FORMS.items() if k in active}
    old = ApiKey.objects.filter(name=KEY_NAME, revoked_at__isnull=True).first()
    if old is None:
        shown, prefix, hashed = apikeys.generate()
        k = ApiKey.objects.create(name=KEY_NAME, prefix=prefix, key_hash=hashed,
                                  created_by=admin, scope={"forms": needed, "users": ["read"]},
                                  setup_grants=sorted([*needed, "users"]))
        audit.record(admin, "api_key.create", "api_key", k.id,
                     f"Created API key {KEY_NAME} ({prefix}) (setup)")
        return shown, "; API key made"
    given = set(old.setup_grants)
    forms = dict(old.scope.get("forms", {}))
    added = [k for k in needed if k not in given and k not in forms]
    forms.update({k: needed[k] for k in added})
    users = old.scope.get("users") or ([] if "users" in given else ["read"])
    if users and not old.scope.get("users"):
        added.append("users")
    old.scope = {"forms": forms, **({"users": users} if users else {})}
    old.setup_grants = sorted(given | set(needed) | {"users"})
    old.save(update_fields=["scope", "setup_grants"])
    if added:
        audit.record(admin, "api_key.update", "api_key", old.id,
                     f"{KEY_NAME}: setup added {', '.join(added)}")
    return None, "; API key already there" + (f" (added {', '.join(added)})" if added else "")
