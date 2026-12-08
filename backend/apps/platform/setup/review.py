"""Ops' Review of a booking and the report built on it, as every server starts with them (owner,
2026-12-03): the Review form live with its starter questions, and the "Expert payout" report."""
from django.db.models import F

from apps.accounts.models import User
from apps.forms import services as form_services
from apps.forms.formula import parse
from apps.forms.models import Field, Form, Page, Section, VersionStatus
from apps.forms.system_fields import PAY, PAY_V1, VISIT_FIELDS

from . import build

# the owner's payout sheet (2026-12-02): its columns that Vayu has, under the sheet's headers
PAYOUT = "Expert payout"
PAYOUT_STAGES = "completed,cancelled"
PAYOUT_COLUMNS = (
    ("booking.assigned_expert", "Engineer"), ("sys.expert_username", "Expert ID"),
    ("sys.created_at", "Created At"), ("booking.booking_id", "Booking ID"),
    ("booking.customer_name", "Customer"), ("booking.inspection_type", "Type"),
    ("booking.car_make_model", "Car"), ("sys.stage", "Final Booking Status"),
    ("review.tshirt", "T-Shirt Bonus"), ("review.on_time", "On-Time Bonus"),
    ("review.google_review", "Review Bonus"), ("review.conveyance", "Per Day Conveyance"),
    ("review.total_fee", "Total Inspection Fee"), ("booking.lead_owner", "Handled By"),
)


def publish(admin: User) -> str:
    """The Review form goes live with its starter questions, once: a Review form the Admin has
    already published (and maybe changed since) is left as it is."""
    versions = build.system_form("review").versions
    if versions.filter(status=VersionStatus.PUBLISHED).exists():
        return "unchanged"
    draft = versions.get(status=VersionStatus.DRAFT)
    _google_review(draft)
    _late_reason(draft)
    draft.refresh_from_db()
    return f"published v{form_services.publish_version(admin, draft.id, draft.row_version).number}"


def _google_review(draft) -> None:
    """The review bonus is judged in a section of its own, next to what the expert sent at
    wrap-up (owner, 2026-12-03). Only where the wrap-up asks for the review (the seeded one does;
    a bare wrap-up cannot be shown from)."""
    shown = (("taking_google_review", "review_taken_shown", "Wrap-up: taking Google review?"),
             ("review_screenshot", "review_screenshot_shown", "Wrap-up: review screenshot"))
    end = Form.objects.get(type="end").versions.filter(status=VersionStatus.PUBLISHED) \
        .order_by("-number").first()
    have = set(Field.objects.filter(version=end, key__in=[k for k, _, _ in shown])
               .values_list("key", flat=True))
    answer = Field.objects.filter(version=draft, key="google_review").first()
    if answer is None or len(have) < len(shown):
        return
    conduct = answer.section
    Section.objects.filter(version=draft, order__gt=conduct.order).update(order=F("order") + 1)
    sec = Section.objects.create(version=draft, page=conduct.page, title="Google review",
                                 order=conduct.order + 1)
    for n, (source, key, label) in enumerate(shown):
        Field.objects.create(version=draft, section=sec, order=n, key=key, label=label,
                             type="show_answer", config={"source": f"end.{source}"})
    Field.objects.filter(pk=answer.pk).update(section=sec, order=len(shown))


def _late_reason(draft) -> None:
    """The expert's own word on a late check-in, under "Reached on time?", to judge the on-time
    bonus by (beta #13). Only where the check-in asks it (the seeded one does)."""
    shown = (("late_reason", "late_reason_shown", "Check-in: why late?"),
             ("late_known", "late_known_shown", "Check-in: customer and Ops knew?"))
    start = Form.objects.get(type="start").versions.filter(status=VersionStatus.PUBLISHED) \
        .order_by("-number").first()
    have = set(Field.objects.filter(version=start, key__in=[k for k, _, _ in shown])
               .values_list("key", flat=True))
    on_time = Field.objects.filter(version=draft, key="on_time").first()
    if on_time is None or len(have) < len(shown):
        return
    Field.objects.filter(section=on_time.section, order__gt=on_time.order) \
        .update(order=F("order") + len(shown))
    for n, (source, key, label) in enumerate(shown, start=1):
        Field.objects.create(version=draft, section=on_time.section, order=on_time.order + n,
                             key=key, label=label, type="show_answer",
                             config={"source": f"start.{source}"})


def visit_questions(admin: User) -> str:
    """A Review form published before the visit questions (owner, 2026-12-07) gets them: a new
    version with "What happened?" and "Expert waited about 1 hour?" on top, and the Total fee
    worked out by them while it is still the starter formula (an Admin's own formula is theirs).
    Skipped while the Admin has a draft open, or once the form has the questions."""
    form = build.system_form("review")
    live = form.versions.filter(status=VersionStatus.PUBLISHED).order_by("-number").first()
    if live is None or Field.objects.filter(version=live, key="outcome").exists():
        return "unchanged"
    if form.versions.filter(status=VersionStatus.DRAFT).exists():
        return "skipped: a draft is open, add the visit questions in the builder"
    draft = form_services.create_draft(admin, form)
    page = Page.objects.filter(version=draft).order_by("order")[0]
    Section.objects.filter(version=draft, page=page).update(order=F("order") + 1)
    sec = Section.objects.create(version=draft, page=page, title="Visit", order=0)
    for n, spec in enumerate(VISIT_FIELDS):
        spec = {k: v for k, v in spec.items() if k != "section"}
        Field.objects.create(version=draft, section=sec, order=n, **spec)
    fee = Field.objects.filter(version=draft, key="total_fee", type="calc").first()
    if fee is not None and fee.config.get("formula") == PAY_V1:
        Field.objects.filter(pk=fee.pk).update(
            config={**fee.config, "formula": PAY, "ast": parse(PAY)})
    draft.refresh_from_db()
    return f"published v{form_services.publish_version(admin, draft.id, draft.row_version).number}"


def payout_report(admin: User) -> str:
    """The report "Expert payout": completed bookings and cancelled ones the expert went to (a
    cancel after the check-in is paid too, owner 2026-12-07), by engineer then creation time. A
    column whose question is not in the forms is left out. Made once: the Admin's own edits stay,
    except that the first starter filter (completed only) takes in the cancelled ones."""
    from apps.exports.columns import catalog
    from apps.exports.models import ReportTemplate

    made = ReportTemplate.objects.filter(name=PAYOUT).first()
    if made is not None:
        if made.filters == {"stage": "completed"}:
            made.filters = {"stage": PAYOUT_STAGES}
            made.save(update_fields=["filters"])
            return "now counts cancelled bookings too"
        return "unchanged"
    have = catalog(admin)
    columns = [{"ref": ref, "header": header} for ref, header in PAYOUT_COLUMNS if ref in have]
    ReportTemplate.objects.create(
        name=PAYOUT, columns=columns, filters={"stage": PAYOUT_STAGES},
        sort=["booking.assigned_expert", "sys.created_at"], created_by=admin)
    return f"made with {len(columns)} columns"
