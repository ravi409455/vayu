"""Ops' Review of a booking and the report built on it, as every server starts with them (owner,
2026-12-03): the Review form live with its starter questions, and the "Expert payout" report."""
from apps.accounts.models import User
from apps.forms import services as form_services
from apps.forms.models import VersionStatus

from . import build

# the owner's payout sheet (2026-12-02): its columns that Vayu has, under the sheet's headers
PAYOUT = "Expert payout"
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
    return f"published v{form_services.publish_version(admin, draft.id, draft.row_version).number}"


def payout_report(admin: User) -> str:
    """The report "Expert payout": completed bookings, by engineer then creation time. A column
    whose question is not in the forms is left out. Made once: the Admin's own edits stay."""
    from apps.exports.columns import catalog
    from apps.exports.models import ReportTemplate

    if ReportTemplate.objects.filter(name=PAYOUT).exists():
        return "unchanged"
    have = catalog(admin)
    columns = [{"ref": ref, "header": header} for ref, header in PAYOUT_COLUMNS if ref in have]
    ReportTemplate.objects.create(
        name=PAYOUT, columns=columns, filters={"stage": "completed"},
        sort=["booking.assigned_expert", "sys.created_at"], created_by=admin)
    return f"made with {len(columns)} columns"
