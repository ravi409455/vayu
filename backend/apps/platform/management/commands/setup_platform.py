"""Puts the Car C.I.D. setup on a server: master lists, the booking / check-in / wrap-up forms, the
PDI, Used Car and EV inspection forms (each from its own Clappia app, docs/clappia/README.md),
their Key Checks, ratings and PDF reports, and the staff from a users file.

Safe on any server, production included: it never deletes anything and never adds test data.
Running it again only adds what is missing: forms, templates, shared parts and list items
already there are the Admin's and are kept (users too). `--force --confirm <server name>`
publishes the setup's forms and templates again as new versions (inspections already started
keep theirs); it stops if the Admin has a draft open.

    python manage.py setup_platform [--users staff.csv]

Without --users, a server that has no Admin yet gets the real staff (apps/platform/setup/staff.csv,
from the Clappia users, owner 2026-12-08). A staff file: username,name,role,phone and optionally
email,cities,password (role: admin | ops | expert; cities: an expert's, separated by ";", with
"Delhi NCR" for all of its cities; an empty password gets a random one, written once to a file
only the operator can read, to be changed at first sign-in)."""
import csv
import os
import secrets
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import Role, User
from apps.platform.setup import build, entry_forms, forms, lists, reports, review, rockwell
from apps.platform.setup.clappia import slug

ROLES = {r.value for r in Role}
STAFF = Path(__file__).resolve().parents[2] / "setup" / "staff.csv"


def cities_of(row: dict) -> list[str]:
    """An expert's cities as keys of the city list; "Delhi NCR" is every city of it."""
    names = [c.strip() for c in row.get("cities", "").split(";") if c.strip()]
    return [slug(c) for n in names for c in (lists.NCR if n.lower() == "delhi ncr" else [n])]


def travel_of(row: dict, where: str = "") -> dict:
    """An expert's home and ₹ per km from the staff file ("home": "28.459500, 77.026600",
    "travel_rate": "4"): {home_lat, home_lng, travel_rate}, only the ones given. Copied once
    from Clappia's Expert Master (owner, 2026-12-10); after that Admin › Users is the source."""
    out: dict = {}
    try:
        if row.get("home"):
            lat, lng = (Decimal(x.strip()) for x in row["home"].split(","))
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError
            out.update(home_lat=lat.quantize(Decimal("0.000001")),
                       home_lng=lng.quantize(Decimal("0.000001")))
        if row.get("travel_rate"):
            rate = Decimal(row["travel_rate"])
            if not rate.is_finite() or not 0 <= rate <= 10000:     # as Admin › Users allows
                raise ValueError
            out["travel_rate"] = rate.quantize(Decimal("0.01"))
    except (ValueError, ArithmeticError):
        raise CommandError(f"{where}home is 'latitude, longitude' and travel_rate a number "
                           "(₹ per km).") from None
    if out and row.get("role") != Role.EXPERT:
        raise CommandError(f"{where}home and travel_rate are an expert's.")
    return out


def fill_travel(rows: list[dict]) -> int:
    """Gives experts their home and rate from the staff file where they have none yet (a value
    set in Admin › Users is never overwritten). Returns how many experts got one."""
    n = 0
    for row in rows:
        given = travel_of(row)
        u = User.objects.filter(username__iexact=row["username"], role=Role.EXPERT).first()
        if u is None or not given:
            continue
        missing = {k: v for k, v in given.items() if getattr(u, k) is None}
        if missing:
            for k, v in missing.items():
                setattr(u, k, v)
            u.save(update_fields=list(missing))
            n += 1
    return n


def read_users(path: str) -> list[dict]:
    rows = list(csv.DictReader(Path(path).read_text(encoding="utf-8-sig").splitlines()))
    out = []
    for n, row in enumerate(rows, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        if not row.get("username"):
            continue
        if row.get("role") not in ROLES:
            raise CommandError(f"{path} line {n}: role must be one of {', '.join(sorted(ROLES))}.")
        unknown = set(cities_of(row)) - {slug(c) for c in lists.CITIES}
        if unknown or (row.get("cities") and row["role"] != Role.EXPERT):
            raise CommandError(f"{path} line {n}: cities are an expert's, from the City list.")
        travel_of(row, f"{path} line {n}: ")
        out.append(row)
    return out


def add_users(rows: list[dict]) -> tuple[list[str], list[tuple[str, str]]]:
    """Creates the users not there yet. Returns (created usernames, [(username, password)] for
    the ones given a random password)."""
    made, printed = [], []
    for row in rows:
        if User.objects.filter(username__iexact=row["username"]).exists():
            continue
        password = row.get("password") or secrets.token_urlsafe(9)
        if not row.get("password"):
            printed.append((row["username"], password))
        User.objects.create_user(username=row["username"], password=password, role=row["role"],
                                 name=row.get("name", ""), phone=row.get("phone", ""),
                                 email=row.get("email", ""), cities=cities_of(row),
                                 must_change_password=True)
        made.append(row["username"])
    return made, printed


class Command(BaseCommand):
    help = "Set up forms, reports, master lists and staff (safe on production; no test data)."

    def add_arguments(self, parser):
        parser.add_argument("--users", help="CSV of staff to create (username,name,role,phone,"
                                            "password)")
        parser.add_argument("--force", action="store_true",
                            help="publish the setup's forms and templates again")
        parser.add_argument("--confirm", default="", help="this server's name (with --force)")

    def handle(self, *args, users=None, force=False, confirm="", **options):
        from django.conf import settings

        if force and (not settings.SERVER_NAME or confirm != settings.SERVER_NAME):
            raise CommandError("--force replaces the setup's forms and templates: type this "
                               "server's name back with --confirm. Nothing was changed.")
        builtin = not users and not User.objects.filter(role=Role.ADMIN, is_active=True).exists()
        if builtin:
            users = str(STAFF)               # a new server starts with the real staff
        rows = read_users(users) if users else []
        from apps.platform.setup.testdata import remember_kind

        with transaction.atomic():
            remember_kind()                  # the database says what server it is (F-213)
            made, printed = add_users(rows)
            admin = User.objects.filter(role=Role.ADMIN, is_active=True).order_by("id").first()
            if admin is None:
                raise CommandError("No Admin yet: give a users file with at least one admin.")
            report = {"users added": len(made), "list items added": lists.apply(),
                      # the real experts' homes and rates (staff.csv), where none is set yet
                      "expert homes set": fill_travel(rows + read_users(str(STAFF)))}
            try:
                report["booking"] = build.apply(admin, build.system_form("booking"),
                                                forms.booking(), force=force)
                travel = forms.travel_ready()
                report["start"] = build.apply(admin, build.system_form("start"),
                                              forms.start(travel), force=force)
                if not travel:
                    report["check-in Travel section"] = (
                        "waits: publish the app with Lookup as a required update and set "
                        "LOOKUP_APP_BUILD to its build, then run setup again with --force")
                report["end"] = build.apply(admin, build.system_form("end"), forms.end(admin),
                                            force=force)
                made_lib = build.library(admin, forms.library(admin), force=force)
                report["library"] = (f"{made_lib['sections']} sections, {made_lib['fields']} "
                                     "fields made")
                for key, name, itype, _ in forms.INSPECTIONS:
                    spec, extra = forms.inspection(key, admin)
                    form = build.ensure_form(admin, key=key, name=name, itype=itype)
                    report[key] = build.apply(admin, form, spec, extra, force=force)
                    report[f"{key} report"] = reports.apply(admin, key, force=force)
                # after the forms: the payout report's columns are their questions
                report["review"] = review.publish(admin)
                report["Expert payout report"] = review.payout_report(admin)
                report["Service history form"] = entry_forms.service_history(admin)
                # the webhooks to rockwell and its API key (ROCKWELL_URL / ROCKWELL_TOKEN)
                report["rockwell"], rockwell_key = rockwell.apply(admin)
            except build.SetupRefused as e:
                raise CommandError(str(e)) from e
        for k, v in report.items():
            self.stdout.write(f"  {k}: {v}")
        if printed:                  # never into logs (F-233): a file only the operator can read
            # beside the users file; the built-in one's, where the command is run
            path = f"{STAFF.name if builtin else users}.passwords"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.writelines(f"{username}  {password}\n" for username, password in printed)
            self.stdout.write(self.style.WARNING(
                f"Passwords made for {len(printed)} user(s) are in {path} (readable by you only; "
                "they change them at first sign-in). Delete the file once handed out."))
        if rockwell_key:             # shown once: a file only the operator can read, as above
            # beside the users file (the runbook copies both out of the container at once)
            key_path = os.path.join(os.path.dirname(users) if users and not builtin else "",
                                    "rockwell-api-key.txt")
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(rockwell_key + "\n")
            self.stdout.write(self.style.WARNING(
                f"Rockwell's API key is in {key_path} (readable by you only): put it in "
                "rockwell's VAYU_API_KEY, then delete the file."))
        self.stdout.write(self.style.SUCCESS("Setup done."))
