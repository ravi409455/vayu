"""Test data for outside testers: a wiped server, the real setup, a small team with real-looking
names, and bookings for the last 3 days, today and tomorrow. Booking IDs look like the real
ones: two letters of the customer's name and the last 5 digits of their phone. Answers are
filled from each form's own questions and rules: mostly fine, with a few problems, like a real
day."""
import functools
import hashlib
import io
import math
import random
import time as clock
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import User
from apps.bookings import activity, lead_answers, services, submissions, timing
from apps.bookings.models import Booking, Inspection
from apps.forms.models import Field, Form, MasterListItem, VersionStatus
from apps.forms.rules import truthy
from apps.media import storage
from apps.media.models import MediaAsset
from apps.media.services import check_completion

# car photos named by the question they answer, "<field key>-<n>.jpg"; a question with none of
# its own gets the others in turn; with no folder at all, drawn ones
PHOTOS = Path(__file__).parent / "photos"


def _team() -> list[tuple[str, dict]]:
    """The real staff (staff.csv, as production gets them), each under the name the code below
    calls them by: the first of a role is "admin" / "ops" / "expert", the next "ops2", "expert2"…"""
    from apps.platform.management.commands.setup_platform import STAFF, read_users

    seen: dict[str, int] = {}
    out = []
    for row in read_users(str(STAFF)):
        seen[row["role"]] = n = seen.get(row["role"], 0) + 1
        out.append((row["role"] if n == 1 else f"{row['role']}{n}", row))
    return out


TEAM = _team()
# real places in each city (the check-in's GPS is the booking's place): rockwell's km from the
# expert's real home come out as a real day's (owner, 2026-12-11: Pune GPS gave 1,461 km)
PLACES: dict[str, list[tuple[str, float, float]]] = {
    "delhi": [("Connaught Place, New Delhi", 28.6315, 77.2167),
              ("Lajpat Nagar II, New Delhi", 28.5677, 77.2433),
              ("Rajouri Garden, New Delhi", 28.6492, 77.1220),
              ("Preet Vihar, Delhi", 28.6417, 77.2950)],
    "faridabad": [("Sector 15, Faridabad", 28.3958, 77.3158),
                  ("NIT 5, Faridabad", 28.3845, 77.2960)],
    "ghaziabad": [("Indirapuram, Ghaziabad", 28.6415, 77.3712),
                  ("Raj Nagar Extension, Ghaziabad", 28.6950, 77.4320)],
    "greater_noida": [("Pari Chowk, Greater Noida", 28.4664, 77.5110),
                      ("Gaur City 1, Greater Noida West", 28.6060, 77.4280)],
    "gurgaon": [("DLF Phase 3, Gurugram", 28.4949, 77.0935),
                ("Sector 56, Gurugram", 28.4230, 77.1030),
                ("Sohna Road, Gurugram", 28.4120, 77.0430)],
    "manesar": [("Sector 8, IMT Manesar", 28.3580, 76.9370)],
    "meerut": [("Shastri Nagar, Meerut", 28.9690, 77.7220),
               ("Begum Bridge, Meerut", 28.9870, 77.7060)],
    "noida": [("Sector 18, Noida", 28.5700, 77.3260), ("Sector 62, Noida", 28.6270, 77.3720),
              ("Sector 137, Noida", 28.5100, 77.4050)],
    "hyderabad": [("Banjara Hills, Hyderabad", 17.4120, 78.4370),
                  ("Kukatpally, Hyderabad", 17.4940, 78.3990),
                  ("Madhapur, Hyderabad", 17.4480, 78.3910)],
    "pune": [("Koregaon Park, Pune", 18.5362, 73.8930), ("Baner, Pune", 18.5590, 73.7868)],
    "gandhinagar": [("Sector 21, Gandhinagar", 23.2290, 72.6560)],
    "ahmedabad": [("Navrangpura, Ahmedabad", 23.0365, 72.5610),
                  ("Satellite, Ahmedabad", 23.0300, 72.5170)],
    "bangalore": [("Indiranagar, Bengaluru", 12.9784, 77.6408),
                  ("Koramangala 5th Block, Bengaluru", 12.9352, 77.6245),
                  ("Whitefield, Bengaluru", 12.9698, 77.7500)],
}


def _place(city: str | None, n: int) -> tuple[str, float, float]:
    some = PLACES.get(city or "") or PLACES["delhi"]
    return some[n % len(some)]


def _gps_of(booking: Booking | None, rng: random.Random) -> dict:
    """Where the expert stands at the check-in: the booking's own place, a few metres off."""
    # loadtest_prepare passes a stand-in object, not a Booking: it gets the default place
    a = booking.answers if isinstance(booking, Booking) else {}
    lat, lng = next(((la, ln) for name, la, ln in PLACES.get(a.get("city") or "", [])
                     if str(a.get("address", "")).endswith(name)), _place(None, 0)[1:])
    return {"lat": round(lat + rng.uniform(-0.001, 0.001), 6),
            "lng": round(lng + rng.uniform(-0.001, 0.001), 6), "accuracy": 8}
CUSTOMERS = ["Aarav Kapoor", "Bhavna Rao", "Chetan Pawar", "Disha Malik", "Eshan Arora",
             "Fatima Syed", "Girish Nair", "Hema Pillai", "Irfan Mirza", "Jaya Kamat",
             "Kabir Sethi", "Leena Dsouza", "Mohan Rathi", "Nisha Gill", "Omkar Jadhav",
             "Preeti Saini", "Qasim Ali", "Radhika Iyer", "Sameer Dutta", "Trisha Bhat",
             "Uday Shetty", "Vandana Roy", "Waqar Hussain", "Yash Thakur", "Zoya Merchant",
             "Abhinav Joshi", "Bina Thomas", "Charu Verma", "Dev Anand", "Ekta Kapoor"]


class Guard(Exception):
    pass


# ---------------------------------------------------------------- safety

WIPEABLE = ("local", "test")


def stored_kind() -> str | None:
    """The kind of server this database belongs to, as setup_platform wrote it into it (F-213):
    a settings flag can be wrong for the database it points at; the database can't."""
    from apps.core.models import Setting

    value = Setting.objects.filter(key="server").values_list("value", flat=True).first()
    return (value or {}).get("kind")


def remember_kind() -> None:
    from apps.core.models import Setting

    if stored_kind() is None:
        Setting.objects.update_or_create(key="server", defaults={"value": {
            "kind": settings.SERVER_KIND, "name": settings.SERVER_NAME}})


def check_can_wipe(confirm: str) -> None:
    """The guards: a test or local server (by its settings and by what its database says) and
    its name typed back. Bookings testers made by hand are wiped too (owner, 2026-11-29)."""
    kind = stored_kind()
    if settings.SERVER_KIND not in WIPEABLE or (kind is not None and kind not in WIPEABLE):
        raise Guard(f"This server is '{kind or settings.SERVER_KIND}'. Test data only goes on a "
                    "server set up with VAYU_SERVER_KIND=test (or local). Nothing was changed.")
    if not settings.SERVER_NAME or confirm != settings.SERVER_NAME:
        raise Guard("Type this server's name to confirm the wipe: --confirm "
                    f"{settings.SERVER_NAME or '<VAYU_SERVER_NAME is not set>'}. "
                    "Nothing was changed.")


def wipe() -> None:
    """Empty the database and the file store, then put back what migrations seeded. Published
    Android builds (rows and their `app/` files) survive: they are not test data, and the welcome
    page and the phones' update offer need them."""
    from apps.notify.models import AppRelease

    releases = list(AppRelease.objects.all())
    # ids are never used twice: phones and servers keep a published form by its id, so a new form
    # under an old id would be taken for the old one
    call_command("flush", interactive=False, verbosity=0, reset_sequences=False)
    for r in releases:
        r.pk = None
    AppRelease.objects.bulk_create(releases)
    client = storage.client()
    gone = [{"Key": o["Key"]}
            for page in client.get_paginator("list_objects_v2").paginate(Bucket=settings.S3_BUCKET)
            for o in page.get("Contents", []) if not o["Key"].startswith("app/")]
    # 100 a call, SENDERS calls at once: R2 took 5 s per 100 and timed out on 1,000 in one call
    def delete(some: list[dict]) -> None:
        left = client.delete_objects(Bucket=settings.S3_BUCKET,
                                     Delete={"Objects": some}).get("Errors")
        if left:                                    # the call went, some files did not
            raise RuntimeError(f"{len(left)} files not deleted: {left[0].get('Code')}")

    with ThreadPoolExecutor(SENDERS) as pool:
        list(pool.map(lambda some: _again(delete, some),
                      [gone[i:i + 100] for i in range(0, len(gone), 100)]))
    from apps.accounts.catalog import DEFAULTS
    from apps.accounts.models import RolePermission

    for role, grants in DEFAULTS.items():
        for key, scope in grants.items():
            RolePermission.objects.get_or_create(role=role, permission=key,
                                                 defaults={"scope": scope})
    remember_kind()


def make_users(password: str) -> dict[str, User]:
    """Everyone of the staff file, all with the testers' password."""
    from apps.platform.management.commands.setup_platform import cities_of, travel_of

    return {key: User.objects.create_user(
        username=row["username"], password=password, role=row["role"], name=row["name"],
        phone=row["phone"], email=row.get("email", ""), cities=cities_of(row),
        must_change_password=False, **travel_of(row)) for key, row in TEAM}


# ---------------------------------------------------------------- pictures

def _picture(caption: str, n: int, field_key: str = "", nth: int = 1) -> bytes:
    own = [f for f in (PHOTOS / f"{field_key}-{nth}.jpg", PHOTOS / f"{field_key}-1.jpg")
           if f.exists()]
    files = own or (sorted(PHOTOS.glob("*.jpg")) if PHOTOS.exists() else [])
    if files:
        return files[0 if own else n % len(files)].read_bytes()
    from PIL import Image, ImageDraw

    shade = 80 + (n * 37) % 120
    img = Image.new("RGB", (640, 480), (shade, shade + 12, shade + 30))
    d = ImageDraw.Draw(img)
    d.rectangle((120, 220, 520, 330), fill=(40, 44, 52))           # a car-ish shape
    d.ellipse((160, 300, 240, 380), fill=(20, 20, 20))
    d.ellipse((400, 300, 480, 380), fill=(20, 20, 20))
    d.text((20, 20), caption[:60], fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=72)
    return buf.getvalue()


SENDERS = 16          # uploads at once: one at a time, 2,000 photos took staging 20 minutes
TRIES = 5             # per call: one "try later" from the store must not lose the whole seed


def _again(call, *args) -> None:
    """A call to the file store, made again when it is refused: 5 tries, 1, 2, 4, 8 s apart."""
    for left in range(TRIES - 1, -1, -1):
        try:
            return call(*args)
        except Exception:      # noqa: BLE001 - whatever the store said, try again, then give up
            if not left:
                raise
            clock.sleep(2 ** (TRIES - 1 - left))


def _send(key: str, data: bytes, ctype: str) -> None:
    _again(storage.put, key, data, ctype)


@functools.cache
def _video() -> bytes:
    """A real 4-second clip (a moving test picture with a tone, H.264 + AAC, 186 KB) so test videos
    play and show a frame; a few empty bytes when the file is missing."""
    f = PHOTOS / "test-video.mp4"
    return f.read_bytes() if f.exists() else b"\x00\x00\x00\x18ftypmp42"


class Pictures:
    def __init__(self):
        self.pool = ThreadPoolExecutor(SENDERS)
        self.sent: list[Future] = []
        self.n = 0
        self.nth: dict[tuple, int] = {}            # (booking, field) -> photos given so far

    def add(self, booking: Booking, who: User, field_key: str, caption: str,
            kind: str = "photo") -> str:
        """A verified file on the booking, as if the phone had sent it."""
        self.n += 1
        nth = self.nth[booking.id, field_key] = self.nth.get((booking.id, field_key), 0) + 1
        data = _picture(caption, self.n, field_key, nth) if kind == "photo" else _video()
        ctype = "image/jpeg" if kind == "photo" else "video/mp4"
        a = MediaAsset(client_uuid=uuid.uuid4(), booking=booking, uploaded_by=who,
                       field_key=field_key, kind=kind, content_type=ctype, size=len(data),
                       sha256=hashlib.sha256(data).hexdigest(), status="verified",
                       verified_at=timezone.now())
        a.key = f"bookings/{booking.id}/{a.id}"
        self.sent.append(self.pool.submit(_send, a.key, data, ctype))
        a.save()
        return str(a.id)

    def wait(self) -> None:
        """Every file given so far is in the store (or the first failure is raised)."""
        sent, self.sent = self.sent, []
        for f in sent:
            f.result()


# ---------------------------------------------------------------- answers

TEXT = {"registration": "MH12AB1234", "variant": "VXI", "colour": "Pearl White",
        "city": "Pune", "year": "2022"}


def _text(label: str, rng: random.Random) -> str:
    low = label.lower()
    for word, value in TEXT.items():
        if word in low:
            return value
    if "chassis" in low:
        return "MA3" + "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ0123456789") for _ in range(14))
    if "engine" in low and "number" in low:
        return "K12N" + str(rng.randint(1000000, 9999999))
    return "Ok"


def fill(version, ns: str, booking: Booking | None, who: User | None, rng: random.Random,
         pics: Pictures | None, *, defects: float = 0.0, others: dict | None = None,
         overrides: dict | None = None) -> dict:
    """Answers for every field the form would show, following its own rules: the fine answer of
    each check, a problem now and then (`defects`), a picture for each photo asked for."""
    overrides = overrides or {}
    answers: dict[str, Any] = {}
    fields = list(Field.objects.filter(version=version).select_related("section", "section__page")
                  .order_by("section__page__order", "section__order", "order", "id"))
    # twice: a question may come before the answer that decides whether it is asked
    for f in fields + [f for f in fields]:
        if f.key in answers:
            continue
        data = {**(others or {}), ns: answers, "_today": timezone.localdate().isoformat(),
                "_defects": []}
        if not truthy(f.section.show_if, data) or not truthy(f.show_if, data):
            continue
        if ((f.section.access or {}).get("expert") or {}).get("in_progress") == "hidden":
            continue                                   # Ops' own page: never the expert's
        if f.key in overrides:
            answers[f.key] = overrides[f.key]
            continue
        t, c = f.type, f.config or {}
        if t in ("derived", "image", "form_choice", "user_picker", "lookup"):
            continue
        if t in ("single_choice", "multi_choice"):
            opts = c.get("options", [])
            if not opts:
                continue
            fine = [o for o in opts if o.get("tone") == "ok"] or opts
            bad = [o for o in opts if o.get("is_defect")]
            pick = rng.choice(bad) if bad and rng.random() < defects else fine[0]
            answers[f.key] = [pick["key"]] if t == "multi_choice" else pick["key"]
        elif t == "number":
            lo, hi = c.get("min", 1), c.get("max")
            answers[f.key] = int(hi) if hi is not None and hi < 10 else max(int(lo), 2)
        elif t == "currency":
            answers[f.key] = 1500
        elif t in ("short_text", "phone"):
            if t == "phone":
                answers[f.key] = "9876543210"
            elif c.get("pattern") == r"^\d+$":
                answers[f.key] = str(rng.randint(1022, 4825))        # e.g. a tyre's week+year
            else:
                answers[f.key] = _text(f.label, rng)
        elif t == "long_text":
            answers[f.key] = "No major issues found." if not defects else \
                "Minor issues noted; see the photos."
        elif t == "date":
            answers[f.key] = timezone.localdate().isoformat()
        elif t == "time":
            answers[f.key] = "10:30"
        elif t == "datetime":
            answers[f.key] = timezone.localtime().isoformat(timespec="minutes")
        elif t == "gps":
            answers[f.key] = _gps_of(booking, rng)
        elif t == "yes_no":
            answers[f.key] = False
        elif t == "master_list":
            item = MasterListItem.objects.filter(list__key=c.get("list"),
                                                 archived=False).order_by("order").first()
            if item:
                answers[f.key] = item.key
        elif t in ("photo", "video") and pics and booking and who and (
                f.required or f.show_if or rng.random() < 0.5):
            n = 1 if t == "video" else min(c.get("max_count", 1), 2)
            answers[f.key] = [pics.add(booking, who, f.key, f.label, t) for _ in range(n)]
    return answers


def live(form_key: str):
    form = Form.objects.get(key=form_key)
    return form.versions.filter(status=VersionStatus.PUBLISHED).order_by("-number").first()


# ---------------------------------------------------------------- bookings

class Builder:
    def __init__(self, users: dict[str, User], seed: int = 7):
        self.u = users
        self.ops = users["ops"]
        # Lead owners: half the bookings are the first Ops person's, the rest the others', so a
        # dashboard's Mine and All differ (owner 2026-12-08: with one owner they looked broken)
        others = [users[k] for k in ("ops2", "ops3") if k in users]
        self.owners = [x for o in others for x in (self.ops, o)] or [self.ops]
        self.rng = random.Random(seed)  # noqa: S311 - seeded test data, not security
        self.pics = Pictures()
        self.n = 0
        # each expert's check-ins of a day (arrival, booking): one comes from the one before it
        self.visits: dict[tuple, list[tuple]] = {}
        self.cities = list(MasterListItem.objects.filter(list__key="city", archived=False)
                           .values_list("key", flat=True)[:6])
        self.cars = list(MasterListItem.objects.filter(list__key="car_make_model",
                                                       archived=False)
                         .values_list("key", flat=True)[:40])

    def booking(self, day, at: str, itype: str, **extra) -> Booking:
        self.n += 1
        name = CUSTOMERS[self.n % len(CUSTOMERS)]
        phone = (("98201", "99675", "90041", "98860")[self.n % 4]
                 + f"{(41237 + self.n * 7919) % 100000:05d}")
        ref = f"{name[:2].upper()}{phone[-5:]}"            # as Ops type real ones: AA30001
        city = extra.pop("city", None) or self.cities[self.n % len(self.cities)]
        answers = fill(live("booking"), "booking", None, None, self.rng, None, overrides={
            "booking_id": ref, "customer_name": name, "customer_phone": phone,
            "address": f"{12 + self.n * 3}, {_place(city, self.n)[0]}",
            "city": city, "car_make_model": self.cars[self.n % len(self.cars)],
            "inspection_type": itype, "inspection_date": day.isoformat(),
            "inspection_time": at,
            "lead_owner": self.owners[self.n % len(self.owners)].id, **extra})
        return services.create(self.ops, answers)

    def _start_answers(self, b, expert, at=None):
        """The check-in, as experts fill it: from home for the day's first, from the booking
        before for the rest (the Travel section rockwell works the km out from)."""
        at = at or timezone.now()
        day = self.visits.setdefault((expert.id, b.answers.get("inspection_date")), [])
        # the scenarios are not made in time order: the latest one arrived at before this
        prev = max((v for v in day if v[0] < at), key=lambda v: v[0], default=None)
        travel: dict[str, Any] = {"coming_from": "home"} if prev is None else {
            "coming_from": "previous_booking",
            "previous_booking": {"id": str(prev[1].id), "label": prev[1].booking_id, "copied": {}}}
        day.append((at, b))
        travel["checkin_time"] = timezone.localtime(at).isoformat(timespec="minutes")
        return fill(live("start"), "start", b, expert, self.rng, self.pics, overrides=travel)

    def start(self, b: Booking, expert: User, at=None) -> dict:
        services.assign(self.ops, b, expert.id) if b.assigned_expert_id != expert.id else None
        start = self._start_answers(b, expert, at)
        lead_answers.accept_if_asked(expert, b)
        submissions.start(expert, b, uuid.uuid4(), None, b.inspection_type, None, start)
        b.refresh_from_db()
        return start

    def submit(self, b: Booking, expert: User, start: dict, *, defects=0.08,
               overrides=None, hold: tuple[str, ...] = ()) -> None:
        """hold: "optional" / "required" keeps one such photo field's files from arriving, so
        the job waits for files (Ops finish it, or upload the required one first)."""
        others = {"booking": b.answers, "start": start}
        version = live(b.inspection_type)
        insp = fill(version, "inspection", b, expert, self.rng, self.pics,
                    defects=defects, others=others, overrides=overrides)
        # two in three take the customer's balance at the wrap-up (UPI with its screenshot, cash)
        paid = self.n % 3 != 0
        end = fill(live("end"), "end", b, expert, self.rng, self.pics, overrides={
            "taking_payment": paid, **({"payment_amount": 2499,
                                        "payment_mode": "upi" if self.n % 2 else "cash"}
                                       if paid else {})})
        for want in hold:
            f = next((f for f in Field.objects.filter(version=version, type="photo")
                      .order_by("order") if insp.get(f.key)
                      and (f.required and not f.required_if) == (want == "required")), None)
            if f is None and want == "optional":     # none answered by chance: answer one
                f = next((x for x in Field.objects.filter(version=version, type="photo")
                          .order_by("order") if not x.required and not x.show_if), None)
                if f is not None:
                    insp[f.key] = [self.pics.add(b, expert, f.key, f.label)]
            if f is not None:
                MediaAsset.objects.filter(id__in=insp[f.key]).update(status="uploading")
        self.pics.wait()                # the files are there before the job is sent in
        submissions.submit(expert, b, uuid.uuid4(), {"inspection": insp, "start": start,
                                                     "end": end})
        check_completion(b.id)

    def done(self, b: Booking, expert: User, began, minutes: int, **kw) -> Booking:
        """A finished inspection: checked in at `began`, the work took `minutes`."""
        start = self.start(b, expert, began)
        self.submit(b, expert, start, **kw)
        return self.stamp(b, began, minutes)

    def stamp(self, b: Booking, arrived, minutes: int | None = None) -> Booking:
        """The clock of a seeded booking: checked in at `arrived`, Start tapped WAIT later, and
        when `minutes` is given, sent in that long after the tap. Nothing lands in the future:
        seeded too early in the day for that, it all moves back and the work keeps its length
        (cut short it would be flagged "too quick"). Without this every seeded time says "just
        now"."""
        b.refresh_from_db()
        wait = timedelta(minutes=5)
        now = timezone.now()
        arrived = min(arrived, now - wait - timedelta(minutes=(minutes or 0) + 1))
        b.started_at = b.arrived_at = arrived
        b.began_at = arrived + wait if minutes is not None else None
        b.ended_at = b.began_at + timedelta(minutes=minutes) if b.began_at and minutes else None
        if b.ended_at:
            Inspection.objects.filter(booking=b, status="submitted").update(submitted_at=b.ended_at)
        timing.stamp_late(b)
        timing.stamp_duration(b)
        b.save(update_fields=["started_at", "arrived_at", "began_at", "ended_at",
                              "late_minutes", "duration_minutes"])
        return b


def at_hour(day, hour: float):
    now = timezone.localtime()
    base = datetime.combine(day, time(0), tzinfo=now.tzinfo)
    return base + timedelta(hours=hour)


def hhmm(hour: float) -> str:
    m = max(0, min(23 * 60 + 30, round(hour * 12) * 5))
    return f"{m // 60:02d}:{m % 60:02d}"


TYPES = ["pdi", "used_car", "ev"]


def field_tour(admin) -> None:
    """The testers' own forms (demo_forms), test servers only: Field tour (every field type
    once; no seeded bookings, a tester books one to try it) and Quick PDI (two pages of five
    checks, with a report). Publishing them adds both to the booking's inspection types."""
    from apps.platform import demo_forms

    from . import reports

    demo_forms.build_field_tour(admin, reports.brand(admin)[0])
    demo_forms.build_quick_pdi(admin)


def fill_idle(bl: Builder) -> list[str]:
    """Every expert the scenarios leave without work (the other cities, newer people) gets one
    finished yesterday and one to do tomorrow, in a city of their own, so no sign-in is empty."""
    today, refs = timezone.localdate(), []
    idle = [bl.u[key] for key, row in TEAM if row["role"] == "expert"
            and not Booking.objects.filter(assigned_expert=bl.u[key]).exists()]
    for n, e in enumerate(idle):
        city, itype = e.cities[n % len(e.cities)], TYPES[n % len(TYPES)]
        for day, hour in ((today - timedelta(days=1), 10.0), (today + timedelta(days=1), 12.0)):
            b = bl.booking(day, hhmm(hour), itype, city=city)
            services.assign(bl.ops, b, e.id)
            if day < today:
                bl.done(b, e, at_hour(day, hour), 75)
            refs.append(b.booking_id)
    return refs


def build_days(bl: Builder) -> dict[str, list[str]]:
    """The scenarios. Returns {what: [booking IDs]} for the summary. Nothing is left in progress
    (owner, 2026-11-29): a seeded "in progress" ages on Ops' Today page and looks stuck for hours.
    Today holds only what could have happened by now: work finished between 09:00 and the moment
    of seeding, and bookings still to come."""
    u, today = bl.u, timezone.localdate()
    now_h = timezone.localtime().hour + timezone.localtime().minute / 60
    yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
    out: dict[str, list[str]] = {}

    def note(what, b):
        out.setdefault(what, []).append(b.booking_id)
        return b

    experts = [u[k] for k in ("expert", "expert2", "expert3", "expert4", "expert5", "expert6")]
    # an expert's bookings are in a city of his own (nobody drives Noida -> Hyderabad between two)
    home = {e.id: e.cities[i % len(e.cities)] for i, e in enumerate([*experts, u["expert7"]])}

    def booked(day, hour: float, itype: str, who: str | None = None) -> Booking:
        e = u[who] if who else None
        b = bl.booking(day, hhmm(hour), itype, **({"city": home[e.id]} if e else {}))
        if e:
            services.assign(bl.ops, b, e.id)
        return b

    def finished(what, who, hour, itype, minutes, *, late=0.0, day=None, or_on=None, **kw):
        """Done on `day`; with no `day`, today when `hour` is already over, else on `or_on`,
        else left out: nothing is shown finished before it could have happened."""
        if day is None:
            day = today if hour + late + minutes / 60 + 0.1 <= now_h else or_on
        if day is None:
            return
        b = booked(day, hour, itype, who)
        note(what, bl.done(b, u[who], at_hour(day, hour + late), minutes, **kw))

    # ---- last 3 days: finished inspections with PDFs, some reviewed by Ops
    for back in (3, 2, 1):
        day = today - timedelta(days=back)
        for k in range(4):
            itype = TYPES[(back + k) % 3]
            e = experts[(back + k) % len(experts)]
            b = bl.booking(day, hhmm(9.5 + 2 * k), itype, city=home[e.id])
            services.assign(bl.ops, b, e.id)
            note(f"completed {back} day(s) ago", bl.done(
                b, e, at_hour(day, 9.5 + 2 * k + (0.6 if k == 1 else 0)), 70 + 10 * k,
                defects=0.12 if k % 2 else 0.04))
    # ---- yesterday: sent in, some files never arrived (an old case: it does not age on Today)
    finished("ops: waiting for files (can finish)", "expert5", 11, "pdi", 80,
             day=yesterday, hold=("optional",))
    finished("ops: waiting for files (required one missing)", "expert7", 11, "used_car", 85,
             day=yesterday, hold=("optional", "required"))
    # ---- today so far (yesterday, when seeded too early in the day for them)
    finished("ops: arrived late", "expert4", 9, "pdi", 70, late=0.75, or_on=yesterday)
    finished("ops: too quick", "expert6", 10.5, "used_car", 12, or_on=yesterday)
    for who, hour, itype, minutes in (
            ("expert", 9, "pdi", 75), ("expert2", 9.5, "used_car", 80), ("expert3", 10, "ev", 70),
            ("expert", 12, "used_car", 80), ("expert5", 13, "pdi", 75),
            ("expert2", 14, "ev", 70), ("expert3", 15, "used_car", 80)):
        finished("completed today", who, hour, itype, minutes)
    # ---- the rest of today: from an hour from now, never before 09:00, nothing after 20:00
    base = max(9.0, math.ceil((now_h + 1) * 2) / 2)           # the next half hour
    for off, itype, to in ((0, "pdi", "expert"), (0.5, "used_car", "expert2"),
                            (1, "ev", "expert3"), (1.5, "pdi", "expert4"),
                            (2, "used_car", "expert5"), (2.5, "ev", "expert"),
                            (3, "pdi", "expert6"), (3.5, "used_car", "expert2"),
                            (1.5, "pdi", None), (3, "used_car", None), (4.5, "ev", None)):
        if base + off <= 20:
            note(f"today: {'assigned' if to else 'unassigned'}",
                 booked(today, base + off, itype, to))
    b = booked(today, min(20.0, base + 2), "pdi", "expert3")
    services.reschedule(bl.ops, b, (today + timedelta(days=2)).isoformat(), "11:00",
                        "customer_request")
    note("ops: rescheduled", b)
    b = booked(today, min(20.0, base + 3.5), "ev", "expert4")
    services.cancel(bl.ops, b, "customer_cancelled")
    note("ops: cancelled", b)
    # ---- tomorrow
    for hour, itype, to in ((10, "used_car", "expert"), (10, "pdi", "expert2"),
                             (11.5, "ev", "expert3"), (14, "used_car", "expert4"),
                             (11, "pdi", None), (15, "ev", None)):
        note(f"tomorrow: {'assigned' if to else 'unassigned'}", booked(tomorrow, hour, itype, to))
    if Form.objects.filter(key="quick_pdi").exists():     # a whole inspection in two minutes
        for hour in (13, 15, 17):
            note("quick pdi: to do", booked(tomorrow, hour, "quick_pdi", "expert"))
        note("quick pdi: unassigned", booked(tomorrow, 12, "quick_pdi"))
        finished("quick pdi: completed", "expert", 16, "quick_pdi", 35, day=yesterday)
        finished("quick pdi: completed", "expert2", 16, "quick_pdi", 40, day=yesterday,
                 defects=0.5)
    out["the other experts: one done, one to do"] = fill_idle(bl)
    return out


def conveyance(bl: Builder) -> None:
    """The km rockwell writes into each Review at check-in (seeded, no rockwell here): from home
    or the booking before, and the trip home on the day's last one; the expert's ₹ per km then
    gives the conveyance."""
    from apps.bookings import review
    from apps.bookings.models import BookingReview

    version = live("review")
    if version is None:
        return
    for visits in bl.visits.values():
        day = [b for _, b in sorted(visits, key=lambda v: v[0])]
        for i, b in enumerate(day):
            km = {"from_where": day[i - 1].booking_id if i else "HOME",
                  "km_to_here": bl.rng.randint(4, 22),
                  "km_back_home": bl.rng.randint(5, 25) if i == len(day) - 1 else 0}
            r = BookingReview.objects.filter(booking=b).first() or BookingReview(
                booking=b, version=version)
            # the adjustment starts at 0 (the form's default, as Ops' first save sets it)
            r.answers = {"adjustment": 0, **(r.answers or {}), **km}
            r.save()
            review.recalc(b)


def ops_review(bl: Builder, refs: list[str]) -> None:
    """Ops' work on finished inspections: a Key Check typed over, a rating overridden, a photo
    replaced (the old one kept as history) and reports downloaded and shared."""
    u = bl.u
    for n, ref in enumerate(refs[:4]):
        b = Booking.objects.get(booking_id=ref)
        insp = Inspection.objects.filter(booking=b, status="submitted").first()
        if insp is None:
            continue
        version = insp.form_version
        body: dict[str, Any] = {}
        checks = [kc["key"] for kc in version.key_checks or []]
        if checks:
            body["key_checks"] = {checks[0]: "Checked with the owner: none"}
        cats = [c["key"] for c in (version.rating_config or {}).get("categories", [])]
        if cats and n % 2 == 0:
            body["ratings"] = {cats[0]: 4}
        if body:
            submissions.set_overrides(u["ops"], insp, body, insp.row_version)
        if n < 2 and Field.objects.filter(version=version, key="key_check_1_label").exists():
            insp.refresh_from_db()                 # Ops' own page: a comment and named checks
            mine = {"expert_comments": "Clean car overall. Minor marks noted; see the photos.",
                    "key_check_1_label": "Service history",
                    "key_check_1_value": "Verified, 3 services",
                    "key_check_2_label": "Second key", "key_check_2_value": "Available"}
            mine["manufacturing_date"] = "March, 2024"   # every type: rockwell's, from the VIN
            if b.inspection_type == "used_car":       # the price and the service centre's record
                mine.update(price_estimate="₹ 12,50,000 - ₹ 13,50,000",
                            last_service_date="12-08-2026", total_services="6",
                            last_odometer_reading="36,400 km",
                            service_history_analysis="Serviced on time at the authorised centre.")
            submissions.edit_inspection(u["ops"], insp, {"inspection": mine}, insp.row_version)
        activity.log(b, u["ops"], "report_downloaded", {"revision": 1})
        if n == 0:
            activity.log(b, u["admin"], "report_shared", {"revision": 1, "how": "check_link"})


def admin_bits(admin: User) -> list[str]:
    """Things for the Admin tester to look at: a draft form version."""
    from apps.forms import services as form_services

    form_services.create_draft(admin, Form.objects.get(key="ev"))
    return ["EV form: a draft version to edit and publish"]


SERVICE_ORDERS = [  # (who, answers, then): submitted unless "draft"; "archived" is archived after
    ("ops", {"customer_name": "Karan Sethi", "customer_phone": "9820112233",
             "car_make_model": "hyundai_creta", "registration_no": "MH02AB1234",
             "order_type": "just_service_history", "amount": 999, "vendor": "vendor_1",
             "cancelled": False}, ""),
    ("ops2", {"customer_name": "Meera Iyer", "customer_phone": "9820445566",
              "car_make_model": "honda_city", "registration_no": "MH01CD5678",
              "chassis_no": "MAKGM6", "order_type": "service_history_analysis", "amount": 1499,
              "vendor": "vendor_2", "cancelled": False}, ""),
    ("ops", {"customer_name": "Arjun Rao", "customer_phone": "9820778899",
             "car_make_model": "tata_nexon", "registration_no": "KA03EF9012",
             "order_type": "along_with_inspection", "amount": 499, "cancelled": True}, "archived"),
    ("ops", {"customer_name": "Sana Khan", "registration_no": "DL8CG4321"}, "draft"),
]


def service_entries(users: dict[str, User]) -> list[str]:
    """Service history orders to look at (SH0001 on): two submitted, one archived, and a draft
    only its maker sees (numbered when submitted). The form has no photo questions, so no photos."""
    from apps.entries import services as entries

    form = Form.objects.get(key="service_history")
    made = []
    for who, answers, then in SERVICE_ORDERS:
        e = entries.save(users[who], form, None, answers, submit=then != "draft")
        if then == "archived":
            e = entries.set_archived(users["admin"], e, True, e.row_version)
        made.append(f"{e.entry_id or 'a draft'} ({then or 'submitted'}, {users[who].username})")
    return [f"Service history: {', '.join(made)}"]
