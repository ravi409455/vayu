"""The connection to rockwell (docs/plan-rockwell-integration.md): the four webhooks that send
finished inspections and check-ins to rockwell (Slack cards; rockwell then fills the inspection
in), and the API key rockwell writes back with. Made by setup_platform when ROCKWELL_URL (its
/vayu/events address) and ROCKWELL_TOKEN (the Bearer token rockwell expects) are set; once made
they are the Admin's and are kept, like the forms. The bodies send words (`| label`) and the
values the Slack card needs (rockwell's vayu_bridge/messages.py lists the keys)."""
import os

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
# what rockwell writes back (vayu_bridge/enrich.py); nothing else
KEY_FIELDS = ["manufacturing_date", "car_company", "variant", "report_cover_photo", "slack_thread"]
KEY_FORMS = ("pdi", "used_car", "ev")
# the Review: the conveyance km it works out from the check-ins, and Approved? it reads before an
# expert's day goes to Slack. ponytail: a key's scope is read and write together, so the key could
# also write Approved?; rockwell never sends it. A read-only part of a scope, if one is ever needed
REVIEW_FIELDS = ["from_where", "km_to_here", "km_back_home", "conveyance_problem", "approved",
                 # read for the 9 PM post (rockwell vayu_bridge/eod.py); it never writes them
                 # (conveyance_pay: ₹0 on "No pay", whose adjustment is left out of the day)
                 "conveyance", "conveyance_pay", "adjustment", "adjustment_reason", "outcome"]
# the expert's day it reads (ext/forms/{check-in}/submissions) and their home and ₹ per km
# (ext/users): the same pipeline as Clappia's, Vayu in and out (rockwell vayu_bridge/conveyance.py)
START_FIELDS = ["checkin_gps", "checkin_time", "coming_from", "previous_booking"]
# the booking's customer and lead owner, read for the 9 PM "Reviews to approve" post to each lead
# owner (rockwell vayu_bridge/eod.py, owner 2026-12-10); it never writes them (see REVIEW_FIELDS)
BOOKING_FIELDS = ["customer_name", "lead_owner"]


def _scope() -> dict:
    return {"forms": {**{k: list(KEY_FIELDS) for k in KEY_FORMS}, "review": list(REVIEW_FIELDS),
                      "start": list(START_FIELDS), "booking": list(BOOKING_FIELDS)}, "users": True}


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
        s = IntegrationSerializer(data={
            "form": form.id, "name": name, "event": event, "method": "POST", "url": url,
            "headers": [{"key": "Authorization", "value": f"Bearer {token}"}],
            "body_mode": "custom", "body": body, "include_data": True})
        try:
            why = None if s.is_valid() else s.errors
        except CodedError as e:                       # the address check (DNS, blocked host)
            why = e.detail
        if why:
            # rockwell is optional: the rest of setup goes on; run it again once fixed
            return f"skipped: {name}: {why}", None
        Integration.objects.create(**s.validated_data, created_by=admin)
        made.append(form.name)
    shown = None
    old = ApiKey.objects.filter(name=KEY_NAME, revoked_at__isnull=True).first()
    if old is None:
        shown, prefix, hashed = apikeys.generate()
        ApiKey.objects.create(name=KEY_NAME, prefix=prefix, key_hash=hashed, created_by=admin,
                              scope=_scope())
    elif "start" not in old.scope.get("forms", {}) or \
            not set(REVIEW_FIELDS) <= set(old.scope.get("forms", {}).get("review", [])) or \
            not set(BOOKING_FIELDS) <= set(old.scope.get("forms", {}).get("booking", [])):
        # a key from before the conveyance or the 9 PM post: the fields it reads are added to
        # what it has, nothing an Admin set is taken away or replaced
        forms = old.scope.get("forms", {})
        old.scope = {**old.scope, "users": old.scope.get("users", True), "forms": {
            **forms, **{k: sorted(set(forms.get(k, [])) | set(need)) for k, need in
                        (("start", START_FIELDS), ("review", REVIEW_FIELDS),
                         ("booking", BOOKING_FIELDS))}}}
        old.save(update_fields=["scope"])
    done = f"webhooks made: {', '.join(made) or 'none (already there)'}" + (
        f"; updated for the AI summary: {', '.join(updated)}" if updated else "")
    return done + ("; API key made" if shown else "; API key already there"), shown
