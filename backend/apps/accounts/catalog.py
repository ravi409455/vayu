"""The permission catalog and the default grants of the Ops and Expert roles.

One permission per action. `scoped` permissions can be granted as "own" (assigned to me) or
"all". The Admin role always has everything and is not stored. `grantable=False` permissions
can only ever be held by Admin. Add new permissions here and in a data migration (defaults for
existing roles); never rename a key, it is stored and used by the API.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Perm:
    key: str
    group: str
    label: str
    scoped: bool = False
    grantable: bool = True
    experts: bool = True           # False: never for the Expert role, whatever is stored


CATALOG: list[Perm] = [
    Perm("users.view", "Users", "See the user list"),
    Perm("users.manage", "Users", "Create, edit, deactivate users and reset passwords",
         grantable=False),
    Perm("users.sign_out_devices", "Users", "Sign a user out of all devices"),
    Perm("users.travel", "Users", "See expert home and travel rate"),
    Perm("roles.manage", "Users", "Edit role permissions", grantable=False),
    Perm("audit.view", "Settings", "View the configuration audit log"),
    # Admin-only by decision (2026-11-25): integrations and keys reach outside systems (F-054);
    # forms, templates and lists decide what every report says (R-34)
    Perm("master_lists.manage", "Settings", "Edit master lists (cities, reasons, statuses)",
         grantable=False),
    Perm("integrations.manage", "Settings", "Manage webhooks and integrations", grantable=False),
    Perm("api_keys.manage", "Settings", "Manage API keys", grantable=False),
    Perm("notices.manage", "Settings", "Write notices that show in everyone's app",
         grantable=False),
    Perm("settings.view", "Settings", "See the Settings page (time limits)"),
    Perm("settings.edit", "Settings", "Change settings (time limits)", grantable=False),
    Perm("forms.view", "Templates", "View forms and checklists"),
    Perm("forms.edit", "Templates", "Edit form drafts", grantable=False),
    Perm("forms.publish", "Templates", "Publish form versions", grantable=False),
    Perm("forms.promote", "Templates", "Promote forms from staging to production",
         grantable=False),
    Perm("library.view", "Templates", "View the shared library"),
    Perm("library.edit", "Templates", "Edit the shared library", grantable=False),
    Perm("pdf_templates.view", "Templates", "View PDF report templates"),
    Perm("pdf_templates.edit", "Templates", "Edit and publish PDF report templates",
         grantable=False),
    Perm("bookings.view", "Bookings", "View bookings", scoped=True),
    Perm("bookings.create", "Bookings", "Create bookings"),
    Perm("bookings.edit", "Bookings", "Edit booking details", scoped=True),
    Perm("bookings.assign", "Bookings", "Assign or reassign experts"),
    Perm("bookings.reschedule", "Bookings", "Reschedule bookings"),
    Perm("bookings.cancel", "Bookings", "Cancel bookings"),
    Perm("bookings.force_release", "Bookings", "Force-release a started booking"),
    Perm("bookings.delete", "Bookings", "Delete bookings (non-Admins: only unassigned drafts)"),
    Perm("bookings.review_timing", "Bookings",
         "See and mark reviewed the bookings that started late or finished too quickly"),
    Perm("submissions.view", "Inspections", "View inspection submissions", scoped=True),
    Perm("submissions.fill", "Inspections", "Fill in and submit inspections", scoped=True),
    Perm("submissions.edit", "Inspections", "Edit submitted inspection data", scoped=True),
    Perm("media.manage", "Inspections", "Add and replace photos and videos once submitted"),
    Perm("media.download", "Inspections", "Download media as ZIP"),
    Perm("ratings.override", "Inspections", "Review: edit Key Checks and ratings"),
    Perm("review.fill", "Inspections", "Fill in the Review of a completed booking (expert pay)",
         experts=False),
    Perm("reports.view", "Reports", "View and download PDF reports", scoped=True),
    Perm("dashboards.view", "Reports", "View dashboards"),
    Perm("dashboards.export", "Reports", "Export dashboard data to CSV"),
    Perm("exports.manage", "Reports", "Create, edit and delete report templates (Excel)",
         experts=False),
    Perm("exports.download", "Reports", "Download reports (Excel)", experts=False),
]
KEYS: dict[str, Perm] = {p.key: p for p in CATALOG}

# Defaults for the roles an Admin can edit. Ops: daily operations only, no templates; deleting a
# booking only while it is an unassigned draft (bookings.delete is checked again in the service).
DEFAULTS: dict[str, dict[str, str]] = {
    "ops": {k: "all" for k in (
        "users.view", "forms.view", "library.view",
        "bookings.view", "bookings.create", "bookings.edit", "bookings.assign",
        "bookings.reschedule", "bookings.cancel", "bookings.force_release", "bookings.delete",
        "submissions.view", "submissions.edit", "media.manage", "media.download",
        "ratings.override", "review.fill", "reports.view",
        "dashboards.view", "dashboards.export", "settings.view", "bookings.review_timing")},
    "expert": {"bookings.view": "own", "submissions.view": "own", "submissions.fill": "own"},
}
