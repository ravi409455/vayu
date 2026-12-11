"""The end-to-end day test: one real working day of Vayu + rockwell + Slack, on demand (not CI).

    scripts/e2e-day.sh                 # local Vayu + local rockwell (both must be running)

What it does (owner, 2026-12-10; docs/flow-vayu-end-to-end.md, step by step):
  0. Admin adds 2 Ops and 5 experts (4 with a home and ₹ per km, 1 without) over the Users API.
  1. Ops create 13 bookings for yesterday and assign them; one is given to another expert.
  2-5. Each expert's phone signs in (first password change), syncs, and works its day in time
     order: check-in (selfie, GPS, "coming from", the previous booking picked from its own
     leads), Start, the inspection form filled by its own rules with real photos, the wrap-up.
  3. After each check-in rockwell works the day out (real Google Maps): every km is checked
     against the straight-line distance, every problem line in Slack once.
  6-8. Slack cards, rockwell's fill-ins (manufacturing date, car name, cover photo), its AI
       summary and expert comments, the PDF in the card's thread (PDI, EV) last.
  9-10. Ops fix an inspection and regenerate its PDF; Ops fill and approve the Reviews (an
     adjustment without a reason is refused); Admin changes an expert's ₹ per km.
  12. The 9 PM run (the command the server schedule runs), a check-in after 9 PM, @hisabvayu.
  13. Every fee (base + bonuses + waiting + conveyance) worked out here, from the rules, never by
      calling Vayu or rockwell code; the Excel payout report must agree to the rupee.

The one thing it does that the app never does: `manage.py e2e_backdate` makes the bookings
exist since yesterday 7 AM (Vayu never dates a check-in before its booking was made). Every
check-in arrives hours after its phone time, so they all take the "sent late" (offline) path.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import random
import re
import secrets
import shlex
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import jsonlogic_rs
import openpyxl
import pypdf
import requests

IST = ZoneInfo("Asia/Kolkata")
ROOT = Path(__file__).resolve().parent.parent
PHOTOS = ROOT / "backend/apps/platform/setup/photos"         # a real inspection's photos
APP_VERSION = "999"                                           # above every forced-update floor

# places (lat, lng); experts' homes are made up, near real neighbourhoods
P = {"home1": (28.4230, 77.1010), "home2": (28.5921, 77.0460), "home3": (28.5355, 77.3910),
     "home4": (12.9352, 77.6245), "cyberhub": (28.4950, 77.0890), "sec29": (28.4670, 77.0680),
     "saket": (28.5245, 77.2066), "janakpuri": (28.6219, 77.0878), "dwarka": (28.5823, 77.0500),
     "noida18": (28.5708, 77.3260), "noida62": (28.6280, 77.3649), "indirapuram": (28.6460, 77.3690),
     "indiranagar": (12.9784, 77.6408), "whitefield": (12.9698, 77.7500)}
# chassis numbers with what any decoder must read from them (10th character = model year)
CARS = {"tata": ("MAT629108NPA12345", "2022"), "mahindra": ("MA1TA2NE6P2A12345", "2023"),
        "honda": ("MAKGM252JNN123456", "2022"), "hyundai": ("MALBM51RLNM123456", "2022"),
        "kia": ("MZBEP811LPN123456", "2023"), "maruti": ("MA3EWDE1S00654321", None)}
# the model and variant as an expert types them (rockwell cleans them up)
MODELS = {"tata": "nexon xz plus", "mahindra": "xuv700 ax7", "honda": "city vx",
          "hyundai": "creta sx", "kia": "seltos htx", "maruti": "swift vxi"}
# the expert's pay as the owner set it (apps/forms/system_fields.py; changed only by Admin)
FEE = {"base": 400, "base_cancelled": 200, "tshirt": 50, "on_time": 50, "google": 30, "wait": 150}
ROAD = (1.0, 2.4)      # a road is longer than the straight line, but not by more than this
GRACE = 15             # minutes late before a reason is asked (Settings › timing)


# ------------------------------------------------------------------ the report

@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    start: float = field(default_factory=time.time)

    def step(self, title: str) -> None:
        self.say(f"\n## {title}")

    def say(self, text: str) -> None:
        print(text, flush=True)
        self.lines.append(text)

    def check(self, what: str, ok: bool, detail: str = "") -> bool:
        self.say(f"- {'✓' if ok else '✗'} {what}" + (f" — {detail}" if detail else ""))
        if not ok:
            self.failed.append(what + (f" — {detail}" if detail else ""))
        return ok

    def write(self, path: Path) -> None:
        took = time.time() - self.start
        head = [f"# Vayu day test — {datetime.now(IST):%d %b %Y %H:%M}",
                f"{'PASSED' if not self.failed else f'FAILED ({len(self.failed)})'} in "
                f"{took / 60:.1f} min", "",
                "Not real-life (stated on purpose): the bookings are dated yesterday 7 AM by "
                "`e2e_backdate`; every check-in arrives hours after its phone time (the offline "
                "path; booking 05's phone also sends its files only at Submit); the phone app is played over its own API (its screens and offline queue "
                "are the Android tests'); `@hisabvayu` reaches rockwell's Slack events address "
                "directly (not through Slack)."]
        if self.failed:
            head += ["", "### Failed", *[f"- {f}" for f in self.failed]]
        path.write_text("\n".join(head + self.lines) + "\n")


R = Report()


class Stop(Exception):
    """A step the rest depends on failed: the run stops, the report says where."""


# ------------------------------------------------------------------ HTTP as the apps do it

class Api:
    def __init__(self, base: str, who: str):
        self.base, self.who = base.rstrip("/") + "/api/v1/", who
        self.s = requests.Session()
        self.refresh: str | None = None
        self.install = str(uuid.uuid4())        # one per phone, kept across sign-ins

    def login(self, username: str, password: str, mobile: bool = False) -> dict:
        if mobile:          # as Api.kt: a device of its own, so its sign-in is the phone's
            body = {"client": "mobile", "device_name": f"day test {username}",
                    "install_id": self.install}
        else:               # as the website: a session cookie, and the CSRF token on changes
            body = {"client": "web"}
            self.s.headers["Origin"] = self.base.split("/api/")[0]
        for _ in range(4):   # every test phone shares one address: 20 sign-ins a minute
            r = self.s.post(self.base + "auth/login", json={"username": username,
                                                            "password": password, **body}, timeout=30)
            if r.status_code != 429:
                break
            time.sleep(int(r.headers.get("Retry-After", 30)) + 1)
        if not r.ok:
            raise Stop(f"{self.who} could not sign in: {r.status_code} {r.text[:200]}")
        j = r.json()
        if mobile:
            self.s.headers["Authorization"] = f"Bearer {j['access']}"
            self.refresh = j.get("refresh")
        else:
            self.s.headers["X-CSRFToken"] = self.s.cookies.get("csrftoken", "")
        return j

    def call(self, method: str, path: str, body=None, params=None, ok=True, **kw):
        url = path if path.startswith("http") else self.base + path
        r = self.s.request(method, url, json=body, params=params, timeout=120, **kw)
        if r.status_code == 401 and self.refresh:        # the 30-minute token ran out
            t = self.s.post(self.base + "auth/refresh", json={"refresh": self.refresh}, timeout=30)
            if t.ok:
                self.s.headers["Authorization"] = f"Bearer {t.json()['access']}"
                self.refresh = t.json().get("refresh", self.refresh)
                r = self.s.request(method, url, json=body, params=params, timeout=120, **kw)
        if ok and not r.ok:
            raise Stop(f"{self.who}: {method} {path} → {r.status_code} {r.text[:300]}")
        return r

    def get(self, path, **kw):
        r = self.call("GET", path, **kw)
        return r.json() if r.ok and r.content else None

    def post(self, path, body=None, **kw):
        r = self.call("POST", path, body, **kw)
        return r.json() if r.ok and r.content else None

    def patch(self, path, body=None, **kw):
        r = self.call("PATCH", path, body, **kw)
        return r.json() if r.ok and r.content else None


# ------------------------------------------------------------------ forms, filled like a person

ISSUES = "tool kit not complete\nneed clean interiour\nmud flap missing drivr side"


def visible(rule, data: dict) -> bool:
    """A show_if as the phone reads it (the same JSON Logic; a rule that can't apply: hidden)."""
    if rule is None:
        return True
    try:
        return bool(jsonlogic_rs.apply({"!!": [rule]}, data))
    except Exception:  # noqa: BLE001 - as Vayu: a rule that cannot apply is false
        return False


def fill(form: dict, ns: str, others: dict, overrides: dict, upload) -> dict:
    """Answers for every question the form shows the expert, by its own rules: the fine answer of
    each check, one photo per photo question asked, the override where given."""
    answers: dict = {}
    fields = [(p, s, f) for p in form["pages"] for s in p["sections"] for f in s["fields"]]
    for _ in range(3):            # a question may come before the answer that decides it
        for page, sec, f in fields:
            data = {**others, ns: answers}
            if f["key"] in answers or f.get("level") not in (None, "edit"):
                continue
            if not all(visible(x.get("show_if"), data) for x in (page, sec, f)):
                continue
            t, c, key = f["type"], f.get("config") or {}, f["key"]
            if key in overrides:
                if overrides[key] is not None:
                    answers[key] = overrides[key]
                continue
            if t in ("single_choice", "multi_choice"):
                opts = c.get("options") or []
                if opts:
                    fine = [o for o in opts if o.get("tone") == "ok"] or opts
                    answers[key] = [fine[0]["key"]] if t == "multi_choice" else fine[0]["key"]
            elif t == "number":
                hi = c.get("max")
                answers[key] = int(hi) if hi is not None and hi < 10 else max(int(c.get("min", 1)), 2)
            elif t == "currency":
                answers[key] = 1500
            elif t in ("short_text", "phone"):
                answers[key] = ("9876543210" if t == "phone" else
                                str(random.randint(1022, 4825)) if c.get("pattern") == r"^\d+$"
                                else "Ok")
            elif t == "long_text":   # the expert's issues as experts type them: the AI tidies them
                answers[key] = (ISSUES if key == "any_issues_found_in_the_car"
                                else "No major issues found.")
            elif t == "date":
                answers[key] = others["_day"]
            elif t == "time":
                answers[key] = "10:30"
            elif t == "yes_no":
                answers[key] = False
            elif t in ("photo", "video") and f.get("required"):
                answers[key] = [upload(key, t)]
    return answers


def photo(key: str) -> bytes:
    """The photo a real expert took for this question (another of that inspection's otherwise),
    each one different by a few bytes at the end, as real photos are."""
    own = PHOTOS / f"{key}-1.jpg"
    pics = sorted(PHOTOS.glob("*.jpg"))
    data = (own if own.exists() else pics[int(hashlib.md5(key.encode()).hexdigest(), 16) % len(pics)]).read_bytes()
    return data + uuid.uuid4().bytes


VIDEO = (PHOTOS / "test-video.mp4").read_bytes()


# ------------------------------------------------------------------ the phone

class Phone(Api):
    def __init__(self, base: str, person: "Person"):
        super().__init__(base, person.name)
        self.p = person
        self.forms: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.lists: dict = {}
        self.settings: dict = {}
        self.hold_files = False     # True: files are announced but never sent (a lost phone)

    def sign_in(self) -> None:
        j = self.login(self.p.username, self.p.password, mobile=True)
        if j.get("must_change_password"):            # first sign-in: the expert picks their own
            new = secrets.token_urlsafe(12) + "aA1!"
            self.post("auth/change-password", {"old_password": self.p.password, "new_password": new})
            self.p.password = new
            self.login(self.p.username, new, mobile=True)
        self.post("devices/push-token", {"token": f"e2e-{uuid.uuid4().hex}"})

    def sync(self) -> None:
        j = self.get("sync/jobs", params={"have": ",".join(self.forms)})
        self.forms |= j.get("forms") or {}
        self.jobs = {x["booking_id"]: x for x in j["jobs"]}
        self.lists, self.settings = j.get("lists") or {}, j.get("settings") or {}
        self.post("devices/heartbeat", {"drafts": 0, "files": 0, "app_version": APP_VERSION})

    def upload(self, booking: str, key: str, kind: str) -> str:
        data = photo(key) if kind == "photo" else VIDEO + uuid.uuid4().bytes
        init = self.post("media/initiate", {
            "booking": booking, "client_uuid": str(uuid.uuid4()), "field_key": key, "kind": kind,
            "content_type": "image/jpeg" if kind == "photo" else "video/mp4", "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "source": "camera"})
        if self.hold_files:
            return init["id"]
        parts = []
        for p in init["parts"]:                       # straight to the file store, as the app does
            n, size = p["part_number"], init["part_size"]
            put = requests.put(p["url"], data=data[(n - 1) * size:n * size], timeout=120)
            if not put.ok:
                raise Stop(f"file store refused a part: {put.status_code}")
            parts.append({"part_number": n, "etag": put.headers.get("ETag", "")})
        self.post(f"media/{init['id']}/complete", {"parts": parts})
        return init["id"]

    def form(self, job: dict, part: str) -> dict:
        return self.forms[str(job["versions"][part])]

    def facts(self, job: dict, at: datetime | None = None) -> dict:
        """What the phone's rules read (JobStore.kt facts)."""
        booked = datetime.fromisoformat(f"{job['answers']['inspection_date']}T"
                                        f"{job['answers']['inspection_time']}").replace(tzinfo=IST)
        late = round((at - booked).total_seconds() / 60) if at else None
        return {"booking": job["answers"], "timing": {"late_minutes": late},
                "settings": self.settings, "_day": job["answers"]["inspection_date"]}

    def check_in(self, ref: str, place: str, at: datetime, coming: str, prev: str | None,
                 late_reason: str | None) -> tuple[dict, int]:
        self.sync()
        job = self.jobs.get(ref)
        if job is None or not job.get("assigned_to_me"):
            raise Stop(f"{self.p.name}'s phone does not have {ref}")
        b = job["id"]
        if (job.get("answer") or {}).get("state") == "needed":     # the app accepts first
            self.post(f"bookings/{b}/answer", {
                "client_uuid": str(uuid.uuid4()), "answer": "accept",
                "slot_date": job["answers"]["inspection_date"],
                "slot_time": job["answers"]["inspection_time"]},
                headers={"X-App-Version": APP_VERSION})
        facts = self.facts(job, at)
        picked = None
        if prev:     # the list the phone builds from its own leads: today's, earlier, its own
            src = self.jobs.get(prev)
            if src is None:
                raise Stop(f"{prev} is not among {self.p.name}'s leads to pick from")
            picked = {"id": src["id"], "label": prev, "copied": {"booking": {"booking_id": prev}}}
        start = fill(self.form(job, "start"), "start", facts, {
            "checkin_gps": {"lat": P[place][0], "lng": P[place][1], "accuracy": 9},
            "checkin_time": at.isoformat(timespec="minutes"), "coming_from": coming,
            "previous_booking": picked, "late_reason": late_reason,
            "late_known": None if late_reason != "time_changed" else True},
            lambda key, kind: self.upload(b, key, kind))
        self.post(f"bookings/{b}/start", {
            "client_uuid": str(uuid.uuid4()), "inspection_type": job["inspection_type"],
            "unverified_time": False, "late_minutes": facts["timing"]["late_minutes"],
            "client_started_at": at.isoformat(), "form_version": job["versions"]["inspection"],
            "start_version": job["versions"]["start"], "end_version": job["versions"]["end"],
            "start_answers": start}, headers={"X-App-Version": APP_VERSION})
        return start, facts["timing"]["late_minutes"]

    def inspect(self, ref: str, start: dict, began: datetime, minutes: int, car: str,
                end: dict, offline: bool = False) -> None:
        job = self.jobs[ref]
        b = job["id"]
        self.post(f"bookings/{b}/begin", {"client_began_at": began.isoformat(),
                                          "unverified_time": False})
        form = self.form(job, "inspection")
        company = next((o["key"] for p in form["pages"] for s in p["sections"] for f in s["fields"]
                        if f["key"] == "car_company" for o in f["config"]["options"]
                        if car in o["key"].lower() or car in o["label"].lower()), None)
        others = {**self.facts(job), "start": start}
        sent: dict[str, object] = {}          # a stand-in id per file until its upload is done
        with ThreadPoolExecutor(4) as pool:   # the app sends a few files at once
            def later(key: str, kind: str) -> str:
                sent[f"@{len(sent)}"] = pool.submit(self.upload, b, key, kind)
                return f"@{len(sent) - 1}"
            insp = fill(form, "inspection", others, {
                "chassis_no": CARS[car][0], "car_company": company, "variant": MODELS[car]}, later)
            insp = {k: [sent[i].result() if i in sent else i for i in v] if isinstance(v, list)
                    else v for k, v in insp.items()}
        # an online phone sent each photo as it was taken, during the inspection: by Submit,
        # Vayu has checked them all (an offline one sends them all at Submit: see the report)
        files = [i for v in insp.values() if isinstance(v, list) for i in v if isinstance(i, str)
                 and len(i) == 36]
        if not offline and not wait("files checked", lambda: all(
                (self.get(f"media/{i}") or {}).get("status") == "verified" for i in files), 300, 3):
            raise Stop(f"{ref}: Vayu did not check the inspection's files within 5 minutes")
        wrap = fill(self.form(job, "end"), "end", {**others, "inspection": insp}, end,
                    lambda key, kind: self.upload(b, key, kind))
        self.post(f"bookings/{b}/submit", {
            "client_submission_uuid": str(uuid.uuid4()), "unverified_time": False,
            "client_submitted_at": (began + timedelta(minutes=minutes)).isoformat(),
            "form_version": job["versions"]["inspection"],
            "answers": {"inspection": insp, "start": start, "end": wrap}})


# ------------------------------------------------------------------ the day's plan

@dataclass
class Person:
    key: str
    name: str
    role: str
    home: str | None = None
    city: str = "gurgaon"
    rate: int | None = None
    username: str = ""
    password: str = ""
    id: int = 0


@dataclass
class Visit:
    ref: str
    expert: str            # who checks in (after any reassignment)
    itype: str
    booked: str            # HH:MM
    place: str
    arrive: str            # the phone's check-in time
    coming: str            # home | previous_booking
    prev: str | None = None
    minutes: int | None = 50       # Start → Submit; None: no inspection (cancelled on arrival)
    car: str = "tata"
    first_expert: str | None = None  # assigned to first, then given to [expert]
    late_reason: str | None = None
    paid: bool = True
    google: bool = True
    waited: bool = False
    adjustment: int = 0
    reason: str = ""
    cancel: bool = False
    after_9pm: bool = False
    offline: bool = False          # the phone sends every file at Submit (no signal before)
    approve: bool = True           # Ops approve it before 9 PM
    customer: str = ""
    stopped: bool = False          # inspection begun, then stopped there: Ops cancel, still pay
    cancel_before: bool = False    # the customer cancels in the morning: no visit, no pay
    id: str = ""
    late: int | None = None


def plan(tag: str) -> list[Visit]:
    """15 bookings, 5 experts: a real day, problems, Ops corrections, missing setup."""
    v = lambda n, *a, **k: Visit(f"E2E{tag}{n:02d}", *a, **k)  # noqa: E731
    return [
        # e1, a real day (owner, 2026-12-10): on time; an hour late (parking); cancelled on
        # arrival; begun but stopped there (paid as "Cancelled after waiting"); one the customer
        # cancelled in the morning
        v(1, "e1", "pdi", "10:00", "cyberhub", "10:05", "home", car="tata", customer="Rahul Khanna"),
        v(2, "e1", "used_car", "12:00", "sec29", "13:00", "previous_booking", "01",
          late_reason="traffic", car="honda", adjustment=50, reason="Parking", paid=False,
          customer="Neha Gupta"),
        v(3, "e1", "pdi", "14:30", "saket", "14:35", "previous_booking", "02", minutes=None,
          cancel=True, car="hyundai", customer="Vikas Sethi"),
        v(14, "e1", "used_car", "16:30", "dwarka", "16:30", "previous_booking", "03",
          minutes=None, stopped=True, car="kia", customer="Anjali Mehta"),
        v(15, "e1", "ev", "18:30", "janakpuri", "18:30", "home", cancel_before=True,
          car="mahindra", customer="Deepak Arora"),
        # e2: too quick; home again under 3 hours; picks the wrong previous booking (held at 9 PM)
        v(4, "e2", "pdi", "10:30", "janakpuri", "10:30", "home", minutes=10, car="hyundai"),
        v(5, "e2", "pdi", "12:30", "dwarka", "12:30", "home", car="kia", google=False, offline=True),
        v(6, "e2", "used_car", "15:00", "cyberhub", "15:00", "previous_booking", "04", car="maruti",
          approve=False),
        # e3: cancelled on arrival; Ops fix one; a reassigned booking; ₹/km changed; after 9 PM
        v(7, "e3", "pdi", "11:00", "noida18", "11:00", "home", minutes=None, cancel=True),
        v(8, "e3", "pdi", "13:00", "noida62", "13:00", "previous_booking", "07", car="kia",
          adjustment=-15, reason="Shared a ride"),
        v(9, "e3", "pdi", "15:30", "indirapuram", "15:35", "previous_booking", "08",
          first_expert="e1", car="honda"),
        v(10, "e3", "pdi", "21:00", "noida18", "21:30", "previous_booking", "09", after_9pm=True,
          approve=False, late_reason="previous_inspection", car="tata"),
        # e4 (Bangalore): a long wait at the customer
        v(11, "e4", "pdi", "11:00", "indiranagar", "11:05", "home", waited=True, car="hyundai"),
        v(12, "e4", "used_car", "14:00", "whitefield", "14:00", "previous_booking", "11", car="tata"),
        # e5: no home location in Vayu
        v(13, "e5", "pdi", "12:00", "cyberhub", "12:00", "home", car="mahindra"),
    ]


def team(tag: str) -> list[Person]:
    # real-looking names (owner, 2026-12-10); the booking IDs (E2E<tag>..) mark the test
    return [Person("o1", "Pooja Arora", "ops"), Person("o2", "Sahil Bansal", "ops"),
            Person("e1", "Karan Malhotra", "expert", "home1", rate=4),
            Person("e2", f"E2E Expert Two {tag}", "expert", "home2", "delhi", rate=4),
            Person("e3", f"E2E Expert Three {tag}", "expert", "home3", "noida", rate=4),
            Person("e4", f"E2E Expert Four {tag}", "expert", "home4", "bangalore", rate=6),
            Person("e5", f"E2E Expert Five {tag}", "expert", None)]


# ------------------------------------------------------------------ the expected numbers

def straight_km(a, b) -> float:
    (la1, lo1), (la2, lo2) = (map(math.radians, x) for x in (a, b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def km_ok(km, a, b) -> tuple[bool, str]:
    """Road km (whole, rounded up) against the straight line between the two places."""
    line = straight_km(P[a], P[b])
    lo, hi = math.floor(line * ROAD[0]), math.ceil(line * ROAD[1]) + 1
    return km is not None and lo <= float(km) <= hi, f"{km} km, straight line {line:.1f} km → {lo}–{hi}"


def expected_route(day: list[Visit], homes: dict[str, str]) -> dict[str, dict]:
    """Each check-in's legs as the agreed rules say (docs/flow-vayu-end-to-end.md §3): from home
    or from the check-in before it in time; the trip home on the day's last check-in and on one
    whose next starts from home."""
    out = {}
    by_time = sorted(day, key=lambda x: x.arrive)
    for i, x in enumerate(by_time):
        home = homes[x.expert]
        start = home if x.coming == "home" else by_time[i - 1].place if i else home
        last = i == len(by_time) - 1
        home_next = not last and by_time[i + 1].coming == "home"
        out[x.ref] = {"from": start, "back": last or home_next}
    return out


def fee(answers: dict, rate: Decimal) -> dict[str, Decimal]:
    """The fee lines from Ops' answers and the system's km, by the owner's rules."""
    done = answers.get("outcome") == "completed"
    base = FEE["base_cancelled"] if answers.get("outcome") == "cancelled_on_arrival" else FEE["base"]
    bonus = (FEE["tshirt"] * bool(answers.get("tshirt")) + FEE["on_time"] * bool(answers.get("on_time"))
             + FEE["google"] * bool(answers.get("google_review"))) if done else 0
    wait = FEE["wait"] if done and answers.get("waited_hour") else 0
    km = Decimal(str(answers.get("km_to_here") or 0)) + Decimal(str(answers.get("km_back_home") or 0))
    conv = km * rate + Decimal(str(answers.get("adjustment") or 0))
    return {"base_fee": Decimal(base), "bonuses": Decimal(bonus), "waiting_fee": Decimal(wait),
            "conveyance": conv, "total_fee": Decimal(base + bonus + wait) + conv}


def money(v) -> Decimal | None:
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ Slack, read back

class Slack:
    """rockwell's posts, read with its bot. [channels]: one test channel (local), or comma
    separated, Vayu's real channels (staging: owner, 2026-12-10, always the real ones); the
    first is where @hisabvayu is asked."""

    def __init__(self, token: str, channels: str):
        self.h = {"Authorization": f"Bearer {token}"}
        self.channels = [c.strip() for c in channels.split(",") if c.strip()]
        self.channel = self.channels[0]
        self.since = f"{time.time():.6f}"

    def _get(self, method: str, channel: str | None = None, **params) -> dict:
        for _ in range(5):
            r = requests.get(f"https://slack.com/api/{method}", headers=self.h, timeout=30,
                             params={"channel": channel or self.channel, "limit": 200, **params})
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", 2)))
                continue
            j = r.json()
            if j.get("error") == "not_in_channel":
                raise Stop("rockwell's Slack bot can't read the test channel: /invite it there once")
            if not j.get("ok"):
                raise Stop(f"Slack {method}: {j.get('error')}")
            return j
        raise Stop(f"Slack {method}: rate limited")

    def messages(self) -> list[dict]:
        """Every channel's posts since the run began (each tagged with its channel)."""
        out = []
        for ch in self.channels:
            cursor = None
            while True:
                j = self._get("conversations.history", ch, oldest=self.since,
                              **({"cursor": cursor} if cursor else {}))
                out += [{**m, "channel": ch} for m in j["messages"]]
                cursor = (j.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
        return out

    def thread(self, ts: str, channel: str | None = None) -> list[dict]:
        return self._get("conversations.replies", channel, ts=ts)["messages"][1:]

    def clean_up(self, tag: str) -> int:
        """Deletes the bot's posts about this run (its E2E<tag> bookings or test people), thread
        replies too; Slack refuses to delete anyone else's. Returns how many went."""
        gone = 0
        for m in self.messages():
            if f"E2E{tag}" not in json.dumps(m) and tag not in self.text(m):
                continue
            replies = self.thread(m["ts"], m["channel"]) if m.get("reply_count") else []
            for x in [*replies, m]:
                r = requests.post("https://slack.com/api/chat.delete", headers=self.h, timeout=30,
                                  json={"channel": m["channel"], "ts": x["ts"]}).json()
                gone += bool(r.get("ok"))
                time.sleep(1.2)                  # Slack allows about 50 deletes a minute
        return gone

    def post(self, text: str) -> str:
        r = requests.post("https://slack.com/api/chat.postMessage", headers=self.h, timeout=30,
                          json={"channel": self.channel, "text": text}).json()
        if not r.get("ok"):
            raise Stop(f"Slack post: {r.get('error')}")
        return r["ts"]

    @staticmethod
    def text(m: dict) -> str:
        """A message's words: its text and its blocks' (cards put them there)."""
        parts = [m.get("text") or ""]
        for b in (m.get("blocks") or []) + [b for a in m.get("attachments") or []
                                            for b in a.get("blocks") or []]:
            parts.append(((b.get("text") or {}).get("text")) or "")
            parts += [(f.get("text") or "") for f in b.get("fields") or []]
            for el in b.get("elements") or []:
                parts.append(el.get("text") if isinstance(el.get("text"), str) else
                             ((el.get("text") or {}).get("text") or ""))
        return "\n".join(p for p in parts if p)

    def wait_for(self, what: str, test, timeout: int = 90) -> dict | None:
        end = time.time() + timeout
        while time.time() < end:
            hit = next((m for m in self.messages() if test(self.text(m))), None)
            if hit:
                return hit
            time.sleep(4)
        return None


# ------------------------------------------------------------------ the run

def wait(what: str, fn, timeout: int = 120, every: float = 2):
    end = time.time() + timeout
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(every)
    return None


def at(day: date, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


RUN: dict = {}   # the run's tag and Slack reader, for the clean-up


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--vayu", default=os.getenv("E2E_VAYU", "http://127.0.0.1:8000"))
    ap.add_argument("--rockwell", default=os.getenv("E2E_ROCKWELL", "http://127.0.0.1:5055"))
    ap.add_argument("--backdate", required=True, help="command that runs manage.py e2e_backdate")
    ap.add_argument("--eod", required=True, help="command that runs rockwell's 9 PM job")
    ap.add_argument("--out", default=str(ROOT / "e2e-report.md"))
    ap.add_argument("--only", choices=["e1", "e2", "e3", "e4", "e5"],
                    help="one expert's day only (e1 = the clean day: home, the last one, home "
                         "again); the steps that need other experts are left out")
    ap.add_argument("--edges", action="store_true",
                    help="after the day, the edge cases (docs/sanity-test.md): deny, reschedule, "
                         "clone, take over / give back, missing files, a notice, the app floor, "
                         "an API key")
    ap.add_argument("--clean-up", action="store_true",
                    help="at the end, delete the bot's Slack posts about this run (staging: they "
                         "are in Vayu's real channels)")
    a = ap.parse_args()
    for k in ("E2E_ADMIN_USER", "E2E_ADMIN_PASSWORD", "E2E_SLACK_TOKEN", "E2E_SLACK_CHANNEL"):
        if not os.getenv(k):
            raise SystemExit(f"{k} is not set (scripts/e2e-day.sh sets it)")
    try:
        run(a)
    except Stop as e:
        R.check("the run went to the end", False, str(e))
    except Exception as e:  # noqa: BLE001 - the report must still be written
        R.check("the run went to the end", False, f"{type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
    finally:
        if a.clean_up and RUN:      # even after a failed run: the real channels stay clean
            try:
                R.say(f"- Slack clean-up: {RUN['slack'].clean_up(RUN['tag'])} test posts deleted")
            except Exception as e:  # noqa: BLE001 - say it, keep the report
                R.check("Slack clean-up", False, f"{type(e).__name__}: {e}")
    R.write(Path(a.out))
    print(f"\n{'PASSED' if not R.failed else f'FAILED: {len(R.failed)}'} — report: {a.out}")
    return 1 if R.failed else 0


def run(a) -> None:  # noqa: C901 - one day, in order, as the flow document reads
    tag = secrets.token_hex(2).upper()
    day = datetime.now(IST).date() - timedelta(days=1)
    visits = plan(tag)
    people = {p.key: p for p in team(tag)}
    if a.only:   # that expert's own bookings; one first given to someone else stays out
        visits = [x for x in visits if x.expert == a.only and x.first_expert in (None, a.only)]
        people = {k: p for k, p in people.items() if p.role == "ops" or k == a.only}
    V = {x.ref[-2:]: x for x in visits}
    slack = Slack(os.environ["E2E_SLACK_TOKEN"], os.environ["E2E_SLACK_CHANNEL"])
    RUN.update(slack=slack, tag=tag)
    R.say(f"Run {tag}: the day is {day:%d %b %Y} (yesterday); {len(visits)} bookings, "
          f"{sum(p.role == 'expert' for p in people.values())} experts, 2 Ops")

    # 0. Admin, once ---------------------------------------------------------------
    R.step("0. Admin adds the team (Users API)")
    admin = Api(a.vayu, "Admin")
    admin.login(os.environ["E2E_ADMIN_USER"], os.environ["E2E_ADMIN_PASSWORD"])
    for p in people.values():
        p.username = f"e2e{tag.lower()}{p.key}"
        p.password = secrets.token_urlsafe(12) + "aA1!"
        body = {"username": p.username, "name": p.name, "role": p.role, "password": p.password,
                "phone": f"98{random.randint(10_000_000, 99_999_999)}", "cities": [p.city]}
        if p.home:
            body |= {"home_lat": P[p.home][0], "home_lng": P[p.home][1], "travel_rate": p.rate}
        p.id = admin.post("users", body)["id"]
    shown = {p.key: admin.get(f"users/{p.id}") for p in people.values()}
    R.check(f"{len(people)} people added; experts' homes and ₹/km saved",
            all(money(shown[p.key].get("travel_rate")) == money(p.rate) and
                shown[p.key].get("home_lat") is not None for p in people.values() if p.home)
            and all(shown[p.key].get("home_lat") is None for p in people.values() if not p.home))

    ops = {k: Api(a.vayu, people[k].name) for k in ("o1", "o2")}
    for k, o in ops.items():
        j = o.login(people[k].username, people[k].password)
        if j.get("must_change_password"):
            new = secrets.token_urlsafe(12) + "aA1!"
            o.post("auth/change-password", {"old_password": people[k].password, "new_password": new})
            o.login(people[k].username, new)
    o1, o2 = ops["o1"], ops["o2"]
    phones = {k: Phone(a.vayu, p) for k, p in people.items() if p.role == "expert"}
    for ph in phones.values():
        ph.sign_in()
    R.check("each expert's phone signs in, changes the first password", True)

    # 1. Ops book the day ------------------------------------------------------------
    R.step("1. Ops create and assign the bookings")
    cars = {i["key"] for i in admin.get("master-lists/car_make_model/items") or []} \
        if isinstance(admin.get("master-lists/car_make_model/items"), list) else set()
    for x in visits:
        who = o1 if int(x.ref[-2:]) % 2 else o2
        # the same car as the expert will find there (e.g. honda_city for "city vx")
        want = f"{x.car}_{MODELS[x.car].split()[0]}"
        car = next((k for k in sorted(cars) if k.startswith(want)),
                   next((k for k in sorted(cars) if k.startswith(x.car)), sorted(cars)[0] if cars else ""))
        b = who.post("bookings", {"answers": {
            "booking_id": x.ref, "customer_name": x.customer or f"Day Test Customer {x.ref[-2:]}",
            "customer_phone": f"97{random.randint(10_000_000, 99_999_999)}",
            "address": f"Near {x.place}", "inspection_date": day.isoformat(),
            "inspection_time": x.booked, "inspection_type": x.itype, "obd_scanning": "no",
            "car_make_model": car, "final_amount": 2999, "advance_amount": 500,
            "city": people[x.expert].city, "lead_owner": people["o1"].id,
            **({"service_history_taken": "no"} if x.itype == "used_car" else {})}})
        x.id = b["id"]
        who.post(f"bookings/{x.id}/assign", {"expert": people[x.first_expert or x.expert].id})
    moved = [x for x in visits if x.first_expert]
    for x in moved:      # the first expert can't make it: Ops give it to another
        o2.post(f"bookings/{x.id}/assign", {"expert": people[x.expert].id})
    for x in visits:
        if x.cancel_before:      # the customer called in the morning
            o1.post(f"bookings/{x.id}/cancel", {"reason": "customer_cancelled"})
    out = subprocess.run([*shlex.split(a.backdate), *(x.ref for x in visits),
                          "--at", at(day, "07:00").isoformat()], capture_output=True, text=True)
    R.check("bookings made yesterday 7 AM (e2e_backdate: the test's one shortcut)",
            out.returncode == 0, (out.stdout + out.stderr).strip()[-200:])
    if out.returncode:
        raise Stop("e2e_backdate failed")

    # 2. leads on the phones ---------------------------------------------------------
    R.step("2. Each expert's phone gets its leads")
    for k, ph in phones.items():
        ph.sync()
        mine = sorted(r for r, j in ph.jobs.items() if j.get("assigned_to_me") and r.startswith(f"E2E{tag}"))
        want = sorted(x.ref for x in visits if x.expert == k)
        R.check(f"{people[k].name}: {', '.join(r[-2:] for r in want)}", mine == want,
                f"phone shows {', '.join(r[-2:] for r in mine) or 'nothing'}")
    for x in moved:
        R.check(f"{x.ref} left {people[x.first_expert].name}'s phone after it was given to "
                f"{people[x.expert].name}",
                x.ref not in {r for r, j in phones[x.first_expert].jobs.items() if j.get("assigned_to_me")})

    # 3-5. the day, in time order ------------------------------------------------------
    R.step("3–5. The day: check-in, conveyance, inspection, wrap-up")
    starts: dict[str, dict] = {}
    homes = {k: p.home for k, p in people.items() if p.role == "expert"}
    dayplan = sorted((x for x in visits if not x.after_9pm and not x.cancel_before),
                     key=lambda x: x.arrive)
    for x in visits:
        if x.cancel_before:
            # it stays on the phone, marked Cancelled with a one-time pop-up (beta #11)
            R.check(f"{x.ref[-2:]} cancelled in the morning: {people[x.expert].name}'s phone shows "
                    f"it Cancelled", (phones[x.expert].jobs.get(x.ref) or {}).get("stage") == "cancelled",
                    str((phones[x.expert].jobs.get(x.ref) or {}).get("stage")))

    def review(x: Visit) -> dict:
        return o1.get(f"bookings/{x.id}/review")

    def checked_in(x: Visit) -> None:
        when = at(day, x.arrive)
        starts[x.ref], x.late = phones[x.expert].check_in(
            x.ref, x.place, when, x.coming, V[x.prev].ref if x.prev else None, x.late_reason)
        if homes[x.expert] is None:     # no home: Slack says so, no km
            hit = slack.wait_for("no home", lambda t: people[x.expert].name in t and "no home location" in t)
            R.check(f"{x.ref[-2:]} {people[x.expert].name}: no home → Slack alert, no km", hit is not None)
            return
        got = wait("km", lambda: (lambda r: r if r["answers"].get("km_to_here") is not None else None)(review(x)), 120)
        R.check(f"{x.ref[-2:]} check-in {x.arrive} → rockwell wrote its km", got is not None)
        if x.cancel:
            reason = "on_arrival"
            o2.post(f"bookings/{x.id}/cancel", {"reason": reason})
            R.check(f"{x.ref[-2:]} cancelled on arrival by Ops (still counts for km)", True)

    for x in dayplan:
        checked_in(x)
        if x.minutes is not None:
            began = at(day, x.arrive) + timedelta(minutes=5)
            end = {"taking_payment": x.paid, "payment_amount": 2499 if x.paid else None,
                   "payment_mode": "upi" if x.paid else None, "taking_google_review": x.google,
                   "are_you_giving_car_perfume": "yes"}
            phones[x.expert].inspect(x.ref, starts[x.ref], began, x.minutes, x.car, end, x.offline)
        if x.stopped:   # Start tapped, a few minutes in, the customer stops it: Ops cancel
            ph = phones[x.expert]
            ph.post(f"bookings/{ph.jobs[x.ref]['id']}/begin", {
                "client_began_at": (at(day, x.arrive) + timedelta(minutes=5)).isoformat(),
                "unverified_time": False})
            o2.post(f"bookings/{x.id}/cancel", {"reason": "other"})
            R.check(f"{x.ref[-2:]} inspection begun, stopped there; Ops cancelled it",
                    o1.get(f"bookings/{x.id}")["stage"] == "cancelled")

    # the km, against the rules and the map ---------------------------------------
    R.step("3. Conveyance after the day (before 9 PM)")
    route: dict[str, dict] = {}
    for k in homes:
        if homes[k]:
            route |= expected_route([x for x in dayplan if x.expert == k], homes)
    problems = {"05": "3 hours", "06": "skipped"}            # V6 home too soon, V5 wrong pick
    msgs = slack.messages()
    for x in dayplan:
        if not homes[x.expert]:
            continue
        r = review(x)["answers"]
        exp = route[x.ref]
        R.check(f"{x.ref[-2:]} from {'home' if x.coming == 'home' else V[x.prev].ref[-2:]}: "
                f"km to here", km_ok(r.get("km_to_here"), exp["from"], x.place)[0],
                km_ok(r.get("km_to_here"), exp["from"], x.place)[1])
        if exp["back"]:
            ok, why = km_ok(r.get("km_back_home"), x.place, homes[x.expert])
            R.check(f"{x.ref[-2:]} gets the trip home", ok, why)
        else:
            R.check(f"{x.ref[-2:]} no trip home (the next one goes on from here)",
                    not r.get("km_back_home"), f"{r.get('km_back_home')} km")
        came = V[x.prev].ref if x.prev else "HOME"
        R.check(f"{x.ref[-2:]} From where = {came}", (r.get("from_where") or "").upper() == came.upper(),
                str(r.get("from_where")))
        want = problems.get(x.ref[-2:])
        note = r.get("conveyance_problem") or ""
        R.check(f"{x.ref[-2:]} problem note {'says ' + repr(want) if want else 'empty'}",
                (want in note) if want else not note, note[:80])
        lines = [m for m in msgs if "Conveyance problem" in Slack.text(m) and x.ref in Slack.text(m)]
        R.check(f"{x.ref[-2:]} problem lines in Slack: {1 if want else 0}", len(lines) == (1 if want else 0),
                f"{len(lines)} posted")

    # 6-8. Slack cards, rockwell's fill-ins, the PDF -------------------------------
    R.step("6–8. Slack cards, rockwell's fill-ins, the report")
    inspected = [x for x in dayplan if x.minutes is not None]
    for x in dayplan:
        hit = slack.wait_for("check-in card", lambda t: x.ref in t and "reached" in t, 30)
        R.check(f"{x.ref[-2:]} check-in card in #attendance", hit is not None)
    for x in inspected:
        def enriched():     # the Slack thread field is Admin's only (Ops never see it)
            b = admin.get(f"bookings/{x.id}/inspections")
            i = next((i for i in b if i["status"] not in ("superseded", "released")), None)
            a_ = (i or {}).get("answers", {}).get("inspection", {})
            return i if a_.get("slack_thread") and a_.get("report_cover_photo") else None
        insp = wait("enrich", enriched, 240, 4)
        if not R.check(f"{x.ref[-2:]} rockwell filled it (Slack thread, cover photo)", insp is not None):
            continue
        ans = insp["answers"]["inspection"]
        year = CARS[x.car][1]
        R.check(f"{x.ref[-2:]} manufacturing date from {CARS[x.car][0]}",
                (year in (ans.get("manufacturing_date") or "")) if year else not ans.get("manufacturing_date"),
                str(ans.get("manufacturing_date")))
        model = MODELS[x.car].split()[0]
        R.check(f"{x.ref[-2:]} car name cleaned from '{MODELS[x.car]}'",
                x.car[:4] in str(ans.get("car_company")).lower() and model in str(ans.get("variant")).lower(),
                f"{ans.get('car_company')} {ans.get('variant')}")
        card = next((m for m in slack.messages() if x.ref in Slack.text(m)
                     and "inspection completed" in Slack.text(m)), None)
        R.check(f"{x.ref[-2:]} inspection card with its car photo" + (" (phone was offline)" if x.offline else ""),
                card is not None and "Car photo" in json.dumps(card), "no card" if card is None else "")
        channel, _, ts = ans["slack_thread"].partition("|")
        posts_pdf = x.itype in ("pdi", "ev")
        last_seen: list[dict] = []

        def thread_done():  # rockwell's last post: the PDF (PDI, EV) or the expert comments
            got = slack.thread(ts, channel) if channel in slack.channels else []
            last_seen[:] = got
            if posts_pdf:
                return got if any(m.get("files") for m in got) else None
            return got if any(head(m).endswith(" expert comments") for m in got) else None

        def head(m: dict) -> str:   # a post's fallback text: "[Vayu] <ref> <what>"
            return (m.get("text") or "").split("\n")[0]

        replies = wait("thread", thread_done, 300, 5) or last_seen
        pdf_name = f"{x.ref}{'EV' if x.itype == 'ev' else 'PDI'}.pdf"
        wanted = [lambda m: "Manufacturing date" in Slack.text(m),
                  lambda m: head(m).endswith(" summary"),
                  lambda m: head(m).endswith(" expert comments")]
        if posts_pdf:
            wanted.append(lambda m: any(f.get("name") == pdf_name for f in m.get("files") or []))
        order = [next((i for i, m in enumerate(replies) if want(m)), None) for want in wanted]
        R.check(f"{x.ref[-2:]} card's thread, in order: manufacturing date, AI summary, "
                f"expert comments" + (", PDF" if posts_pdf else ""),
                None not in order and order == sorted(order), f"{len(replies)} replies")
        b = o1.get(f"bookings/{x.id}")
        flags = b.get("timing") or {}
        R.check(f"{x.ref[-2:]} late flag {x.late and x.late > GRACE}", bool(flags.get("late")) == bool(x.late and x.late > GRACE),
                f"{flags.get('late_minutes')} min")
        quick = x.minutes < {"pdi": 30, "used_car": 45, "ev": 40}[x.itype]
        R.check(f"{x.ref[-2:]} too-quick flag {quick}", bool(flags.get("quick")) == quick,
                f"{flags.get('duration_minutes')} of {flags.get('min_minutes')} min")
        rep = wait("pdf", lambda: (lambda r: r if r and r["status"] == "ready" and not r["updating"]
                                   and r["url"] and not r.get("out_of_date") else None)(
            o1.get(f"bookings/{x.id}/report", ok=False)), 300, 5)
        if R.check(f"{x.ref[-2:]} PDF ready, made with rockwell's fill-ins", rep is not None,
                   f"revision {rep and rep['revision']}"):
            pdf = o1.call("GET", f"bookings/{x.id}/report/download").content
            text = "".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)
            dated = year and x.itype != "used_car"      # owner, 2026-12-10: not on Used Car reports
            R.check(f"{x.ref[-2:]} PDF names the booking" + (" and the date" if dated else ""),
                    x.ref in text and (not dated or year in text), f"{len(pdf) // 1024} KB")

    # 9. Ops fix an inspection, regenerate ---------------------------------------
    R.step("9. Ops fix an inspection and regenerate the PDF")
    x = V.get("08") or next((v for v in visits if v.minutes is not None), None)
    if x is None:
        raise Stop("no inspected booking to fix")
    insp = next(i for i in o1.get(f"bookings/{x.id}/inspections") if i["status"] not in ("superseded", "released"))
    before = o1.get(f"bookings/{x.id}/report")["revision"]
    o1.patch(f"inspections/{insp['id']}", {"answers": {"inspection": {"variant": "Fixed by Ops"}},
                                           "row_version": insp["row_version"]})
    o1.post(f"bookings/{x.id}/report/regenerate")
    rep = wait("regenerated", lambda: (lambda r: r if r["revision"] > before and r["status"] == "ready"
                                        and not r["updating"] else None)(o1.get(f"bookings/{x.id}/report")), 240, 5)
    ok = rep is not None
    if ok:
        pdf = o1.call("GET", f"bookings/{x.id}/report/download").content
        ok = "Fixed by Ops" in "".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    R.check(f"{x.ref[-2:]} new PDF has Ops' change", ok)

    # 10. Ops review ---------------------------------------------------------------
    R.step("10. Ops review; Admin changes a ₹ per km")

    def ops_answers(x: Visit) -> dict:
        late = bool(x.late and x.late > GRACE)
        return {"outcome": "cancelled_on_arrival" if x.cancel else
                "cancelled_after_wait" if x.stopped else "completed",
                "waited_hour": x.waited, "tshirt": True, "on_time": not late,
                "google_review": x.google and not x.cancel and not x.stopped, "payment_ok": True,
                "adjustment": x.adjustment, **({"adjustment_reason": x.reason} if x.reason else {})}

    def save(x: Visit, answers: dict, who=o1, ok=True):
        r = review(x)
        return who.call("PATCH", f"bookings/{x.id}/review",
                        {"answers": answers, "row_version": r["row_version"]}, ok=ok)

    for x in dayplan:
        save(x, ops_answers(x))
    if "02" in V:
        bad = save(V["02"], {"adjustment_reason": "", "approved": True}, ok=False)
        R.check("02 approve with an adjustment but no reason is refused", not bad.ok, str(bad.status_code))
    if "01" in V:
        r = review(V["01"])
        sent = save(V["01"], {"km_to_here": 1}, ok=False)
        R.check("Ops cannot change the system's km", not sent.ok or review(V["01"])["answers"].get("km_to_here")
                == r["answers"].get("km_to_here"), str(sent.status_code))
    if "08" in V:   # Admin raises e3's rate before Ops approve e3's day: open Reviews follow it
        admin.patch(f"users/{people['e3'].id}", {"travel_rate": 5})
        people["e3"].rate = 5
        x8 = V["08"]
        got = wait("recalc", lambda: (lambda a_: a_ if money(a_.get("travel_rate")) == money(5) else None)(
            review(x8)["answers"]), 120, 3)
        R.check("e3's ₹/km 4 → 5: open Reviews worked out again", got is not None)
    for x in dayplan:
        if x.approve:
            save(x, {**ops_answers(x), "approved": True}, who=o2)

    def fees_ok(x: Visit, when: str) -> None:
        r = review(x)["answers"]
        rate = Decimal(people[x.expert].rate or 0)
        want = fee(r, rate)
        if homes[x.expert] is None:   # owner, 2026-12-10: blank on purpose, so Ops set the home
            want["conveyance"] = want["total_fee"] = None
        diffs = [f"{k} {r.get(k)} ≠ {v}" for k, v in want.items()
                 if (money(r.get(k)) if r.get(k) is not None else None) != (money(v) if v is not None else None)]
        km = (r.get("km_to_here") or 0, r.get("km_back_home") or 0)
        R.check(f"{x.ref[-2:]} {when}: {money(want['total_fee']) if want['total_fee'] is not None else 'blank (no home)'} = {want['base_fee']} + "
                f"{want['bonuses']} + {want['waiting_fee']} + ({km[0]}+{km[1]})×{rate}"
                f"{'+' if x.adjustment >= 0 else ''}{x.adjustment}", not diffs, "; ".join(diffs))

    for x in dayplan:
        fees_ok(x, "fee")

    # 12. 9 PM --------------------------------------------------------------------
    R.step("12. 9 PM: the run, a check-in after it, @hisabvayu")
    only = ["--only", str(people[a.only].id)] if a.only else []   # never the others' days
    eod = subprocess.run([*shlex.split(a.eod), "--date", day.isoformat(), *only],
                         capture_output=True, text=True)
    R.check("9 PM job ran", eod.returncode == 0, eod.stderr.strip()[-200:])

    def summary(k: str) -> dict | None:
        return slack.wait_for("summary", lambda t: people[k].name in t and "Final Payout" in t, 60)

    def summary_ok(k: str, refs: list[str], msg: dict | None) -> None:
        if not R.check(f"{people[k].name}: day summary posted", msg is not None):
            return
        t = Slack.text(msg)
        total = Decimal(0)
        for ref in refs:
            r = review(V[ref[-2:]])["answers"]
            conv = money(r.get("conveyance"))
            total += conv or 0
            line = next((ln for ln in t.splitlines() if ref in ln), "")
            shown = re.findall(r"₹\s*(-?[\d.]+)", line)
            R.check(f"  {ref[-2:]} line ₹{conv}", bool(shown) and money(shown[-1]) == conv, line.strip()[:120])
        final = re.search(r"Final Payout:\s*₹\s*(-?[\d.]+)", t)
        R.check(f"  Final Payout ₹{money(total)}", bool(final) and money(final.group(1)) == money(total),
                final.group(0) if final else "missing")

    for k in ("e1", "e4", "e3"):
        if k in people:
            msg = summary(k)
            summary_ok(k, [x.ref for x in dayplan if x.expert == k], msg)
            for x in visits:
                if x.expert == k and x.cancel_before and msg is not None:
                    R.check(f"  {x.ref[-2:]} (cancelled in the morning) not in the day",
                            x.ref not in Slack.text(msg))
    if "e2" in people:   # the held day's bookings are asked of their lead owner, grouped by expert
        held = slack.wait_for("held", lambda t: "to approve" in t and people["e2"].name in t, 60)
        held_text = Slack.text(held) if held is not None else ""
        R.check(f"{people['e2'].name}: held, {V['06'].ref} asked of its lead owner "
                f"{people['o1'].name}",
                V["06"].ref in held_text and people["o1"].name in held_text
                and "No lead owner" not in held_text and "Lead owner not read" not in held_text)
    if "e5" in people:
        alert = slack.wait_for("e5", lambda t: people["e5"].name in t and "no home location" in t, 30)
        R.check(f"{people['e5'].name}: no home → alert at 9 PM too", alert is not None)

    # a check-in after 9 PM becomes the day's last: the trip home moves to it
    x10 = V.get("10")
    if x10 is not None:
        x9 = V["09"]
        checked_in(x10)
        phones["e3"].inspect(x10.ref, starts[x10.ref], at(day, x10.arrive) + timedelta(minutes=5), 50, x10.car,
                             {"taking_payment": True, "payment_amount": 2499, "payment_mode": "cash",
                              "taking_google_review": True, "are_you_giving_car_perfume": "no"})
        moved_home = wait("moved", lambda: review(x9)["answers"].get("km_back_home") == 0, 90)
        r10 = review(x10)["answers"]
        R.check("after 9 PM: 09's trip home moved to 10", moved_home is not None and bool(r10.get("km_back_home")),
                f"09 back {review(x9)['answers'].get('km_back_home')}, 10 back {r10.get('km_back_home')}")
        ok, why = km_ok(r10.get("km_to_here"), x9.place, x10.place)
        R.check("10 km from 09", ok, why)
        fees_ok(x9, "approved, trip home gone")

    # Ops approve the rest, then ask for the held days
    later = [V[r] for r in ("06", "10") if r in V]
    for x in later:
        save(x, ops_answers(x))
        save(x, {"approved": True}, who=o2)
    for k, refs in (("e2", ["04", "05", "06"]), ("e3", ["07", "08", "09", "10"])):
        if k not in people:
            continue
        ts = slack.post(f"@hisabvayu {people[k].name} {day:%d-%m-%Y}")
        requests.post(a.rockwell.rstrip("/") + "/slack/message/events", timeout=30, json={
            "type": "event_callback", "event": {"type": "message", "channel": slack.channel,
                                                "user": "UE2ETEST", "ts": ts,
                                                "text": f"@hisabvayu {people[k].name} {day:%d-%m-%Y}"}})
        got = wait("hisab", lambda: next((m for m in slack.thread(ts) if "Final Payout" in Slack.text(m)), None)
                   or next((m for m in slack.messages() if "Final Payout" in Slack.text(m)
                            and people[k].name in Slack.text(m) and float(m["ts"]) > float(ts)), None), 120, 4)
        summary_ok(k, [V[r].ref for r in refs], got)
    for x in later:
        fees_ok(x, "fee")

    # 13. pay: the Excel report ------------------------------------------------------
    R.step("13. Expert pay: the Excel payout report")
    tpl = next((t for t in admin.get("report-templates") or [] if t["name"] == "Expert payout"), None)
    if R.check("'Expert payout' report exists", tpl is not None):
        data = o1.call("GET", f"report-templates/{tpl['id']}/download", ok=False,
                       params={"date_from": day.isoformat(), "date_to": day.isoformat()})
        if data.status_code == 403:      # Ops without the download right: Admin takes it
            data = admin.call("GET", f"report-templates/{tpl['id']}/download",
                              params={"date_from": day.isoformat(), "date_to": day.isoformat()})
        ws = openpyxl.load_workbook(io.BytesIO(data.content), data_only=True).active
        rows = list(ws.iter_rows(values_only=True))
        head = [str(h) for h in rows[0]]
        mine = {r[head.index("Booking ID")]: r for r in rows[1:] if str(r[head.index("Booking ID")]).startswith(f"E2E{tag}")}
        for x in visits:
            if x.cancel_before:     # never visited: no Review, no pay
                row = mine.get(x.ref)
                R.check(f"{x.ref[-2:]} cancelled in the morning: no pay", row is None or
                        row[head.index("Total Inspection Fee")] in (None, "", 0))
                continue
            r = review(x)["answers"]
            row = mine.get(x.ref)
            blank = homes[x.expert] is None       # no home: blank on purpose
            total = row[head.index("Total Inspection Fee")] if row is not None else None
            conv = row[head.index("Per Day Conveyance")] if row is not None else None
            ok = row is not None and ((total in (None, "") and conv in (None, "")) if blank else
                                      money(total) == money(r.get("total_fee"))
                                      and money(conv or 0) == money(r.get("conveyance") or 0))
            R.check(f"{x.ref[-2:]} payout row: ₹{money(r.get('total_fee'))}", ok,
                    "missing" if row is None else f"{row[head.index('Total Inspection Fee')]}")
        total = sum((money(review(x)["answers"].get("total_fee")) or 0) for x in visits
                    if not x.cancel_before and review(x)["answers"].get("total_fee") is not None)
        R.say(f"- day's pay for the test experts: ₹{total}")

    # what Ops were told along the way ----------------------------------------------
    R.step("Ops' bell")
    notes = o1.get("notifications") or {}
    late = [n for n in notes.get("results", notes.get("items", [])) if n.get("kind") == "late"
            and f"E2E{tag}" in json.dumps(n)]
    R.say(f"- {len(late)} 'late start' notices for test bookings (expected: the bookings were "
          f"made for yesterday before their check-ins were sent)")
    if a.edges:
        edges(a, tag, day, admin, o1, people, visits, slack)
    for p in people.values():
        admin.patch(f"users/{p.id}", {"is_active": False})
    R.say("- the test's people were made inactive")


# ------------------------------------------------------------------ the edge cases (--edges)

BOOKING_KEYS = ("customer_name", "customer_phone", "address", "inspection_type", "obd_scanning",
                "car_make_model", "final_amount", "advance_amount", "city", "lead_owner",
                "service_history_taken")


def edges(a, tag: str, day: date, admin: Api, o1: Api, people: dict, visits: list, slack: Slack) -> None:
    """The cases the day leaves out, on a sixth expert of the run's own (so no beta tester's day
    and no real 9 PM changes): IDs as in docs/sanity-test.md. Bookings for tomorrow are cancelled
    at the end; the two checked in yesterday stay with the inactive test expert."""
    R.step("14. Edge cases (sanity test)")
    e6 = Person("e6", f"E2E Expert Six {tag}", "expert", "home1", rate=4,
                username=f"e2e{tag.lower()}e6", password=secrets.token_urlsafe(12) + "aA1!")
    e6.id = admin.post("users", {"username": e6.username, "name": e6.name, "role": "expert",
                                 "password": e6.password, "cities": [e6.city],
                                 "phone": f"98{random.randint(10_000_000, 99_999_999)}",
                                 "home_lat": P["home1"][0], "home_lng": P["home1"][1],
                                 "travel_rate": e6.rate})["id"]
    people["e6"] = e6                       # made inactive with the others at the end
    ph = Phone(a.vayu, e6)
    ph.sign_in()
    src = o1.get(f"bookings/{visits[0].id}")["answers"]
    tomorrow = day + timedelta(days=2)

    def book(n: int, when: date, hhmm: str) -> dict:
        """A booking cloned from the day's first one (the web's Clone: the same answers)."""
        b = o1.post("bookings", {"answers": {k: src[k] for k in BOOKING_KEYS if k in src} | {
            "booking_id": f"E2E{tag}{n}", "inspection_date": when.isoformat(),
            "inspection_time": hhmm}})
        o1.post(f"bookings/{b['id']}/assign", {"expert": e6.id})
        return b

    def job(ref: str) -> dict:
        ph.sync()
        return ph.jobs.get(ref) or {}

    # BK-CLONE, BK-DENY: a clone, denied on the phone, back to Unassigned, given again
    b1 = book(21, tomorrow, "11:00")
    got = o1.get(f"bookings/{b1['id']}")["answers"]
    R.check("BK-CLONE booking made from another's answers keeps them",
            all(got.get(k) == src.get(k) for k in BOOKING_KEYS if k in src))
    j = job(b1["booking_id"])
    if R.check("BK-ACK new lead asks the expert to Accept or Deny",
               (j.get("answer") or {}).get("state") == "needed", str(j.get("answer"))):
        ph.post(f"bookings/{b1['id']}/answer", {
            "client_uuid": str(uuid.uuid4()), "answer": "deny", "reason": "E2E: not free then",
            "slot_date": tomorrow.isoformat(), "slot_time": "11:00",
            "asked_at": j["answer"].get("since")}, headers={"X-App-Version": APP_VERSION})
        b = o1.get(f"bookings/{b1['id']}")
        R.check("BK-DENY deny → Unassigned; Ops see who and why",
                b["stage"] == "draft" and (b.get("last_deny") or {}).get("by", {}).get("id") == e6.id,
                f"{b['stage']} {b.get('last_deny')}")
        o1.post(f"bookings/{b1['id']}/assign", {"expert": e6.id})
        R.check("BK-REASSIGN given again: the phone asks again",
                (job(b1["booking_id"]).get("answer") or {}).get("state") == "needed")

    # BK-RESCHEDULE
    b2 = book(22, tomorrow, "12:00")
    reason = next((i["key"] for i in admin.get("master-lists/reschedule_reason/items") or []
                   if i.get("active", True)), None)
    later = tomorrow + timedelta(days=1)
    o1.post(f"bookings/{b2['id']}/reschedule", {"date": later.isoformat(), "time": "15:30",
                                                "reason": reason})
    j = job(b2["booking_id"]).get("answers") or {}
    R.check("BK-RESCHEDULE new date and time on the phone",
            j.get("inspection_date") == later.isoformat() and str(j.get("inspection_time"))[:5] == "15:30",
            f"{j.get('inspection_date')} {j.get('inspection_time')}")

    # UPD-FLOOR: a build under the floor may not start a lead
    floor = (ph.get("app/latest") or {}).get("min_version") or 0
    if floor > 1:
        jb = job(b2["booking_id"])
        r = ph.call("POST", f"bookings/{b2['id']}/start", {
            "client_uuid": str(uuid.uuid4()), "inspection_type": jb.get("inspection_type"),
            "client_started_at": datetime.now(IST).isoformat(), "start_answers": {}},
            ok=False, headers={"X-App-Version": str(floor - 1)})
        R.check(f"UPD-FLOOR build {floor - 1} (< floor {floor}) can't start a lead",
                r.status_code == 426 and "APP_TOO_OLD" in r.text, str(r.status_code))
    else:
        R.say("- UPD-FLOOR skipped: this server has no app floor yet (no required update)")

    # BK-TAKEOVER and MF-FINISH: two leads yesterday, checked in (backdated like the day's)
    b3, b4 = book(23, day, "15:00"), book(24, day, "17:00")
    out = subprocess.run([*shlex.split(a.backdate), b3["booking_id"], b4["booking_id"],
                          "--at", at(day, "07:00").isoformat()], capture_output=True, text=True)
    if not R.check("edge bookings made yesterday 7 AM", out.returncode == 0,
                   (out.stdout + out.stderr).strip()[-200:]):
        raise Stop("e2e_backdate failed")
    ph.check_in(b3["booking_id"], "sec29", at(day, "15:00"), "home", None, None)
    ph.post(f"bookings/{b3['id']}/begin", {"client_began_at": at(day, "15:05").isoformat(),
                                           "unverified_time": False})
    ph.post(f"bookings/{b3['id']}/progress", {"answers": {"inspection": {"variant": "half done"}}})
    o1.post(f"bookings/{b3['id']}/take-over")
    r = ph.call("POST", f"bookings/{b3['id']}/progress",
                {"answers": {"inspection": {"variant": "from the phone"}}}, ok=False)
    R.check("BK-TAKEOVER after Ops take over, the phone's copy is refused",
            not r.ok or r.json().get("kept") is False, r.text[:120])
    o1.post(f"bookings/{b3['id']}/give-back")
    r = ph.call("POST", f"bookings/{b3['id']}/progress",
                {"answers": {"inspection": {"variant": "from the phone"}}}, ok=False)
    R.check("BK-GIVEBACK after Give back, the phone's copy is kept", r.ok and r.json().get("kept") is True,
            r.text[:120])

    s4, _ = ph.check_in(b4["booking_id"], "saket", at(day, "17:00"), "previous_booking",
                        b3["booking_id"], None)
    ph.hold_files = True                    # the phone is lost before its files go
    ph.inspect(b4["booking_id"], s4, at(day, "17:05"), 50, "tata",
               {"taking_payment": True, "payment_amount": 2499, "payment_mode": "cash",
                "taking_google_review": True, "are_you_giving_car_perfume": "no"}, offline=True)
    ph.hold_files = False
    miss = o1.get(f"bookings/{b4['id']}/missing-files") or {}
    R.check("MF-LIST Ops see the missing files and may finish",
            o1.get(f"bookings/{b4['id']}")["stage"] == "submitted" and bool(miss.get("missing"))
            and miss.get("can_finish") is True, f"{len(miss.get('missing') or [])} rows")
    done = o1.post(f"bookings/{b4['id']}/finish", {"reason": "phone_lost", "note": "E2E"})
    R.check("MF-FINISH finished without them → Completed", (done or {}).get("stage") == "completed")

    # NOT-*: a notice to this one expert only (every other expert left out: beta phones too)
    n = notice_to(admin, e6.id, e6.city, f"E2E{tag} test notice")
    R.check("NOT-SEND urgent notice reaches only the test expert, pushed",
            n["people"] == 1 and n["push"] is True, f"people {n['people']}")
    mine = [x for x in (ph.get("notices") or {}).get("results", []) if x["id"] == n["id"]]
    R.check("NOT-PHONE the expert's app gets it", bool(mine))
    ph.call("POST", f"notices/{n['id']}/seen")
    ph.call("POST", f"notices/{n['id']}/done")
    rep = admin.get(f"admin/notices/{n['id']}")
    R.check("NOT-COUNTS read counts: seen 1, done 1, nobody waiting",
            rep["seen"] == 1 and rep["done"] == 1 and not rep["waiting"],
            f"seen {rep['seen']} done {rep['done']} waiting {rep['waiting']}")
    admin.post(f"admin/notices/{n['id']}/end")

    # KEY-*: a read-only key for booking forms (its secret is never printed)
    k = admin.post("api-keys", {"name": f"E2E{tag}", "scope": {"forms": {"booking": ["read"]}}})
    ext = requests.Session()
    ext.headers["Authorization"] = f"Api-Key {k['key']}"
    base = admin.base
    r = ext.get(base + f"ext/bookings/{b2['booking_id']}", timeout=30)
    R.check("KEY-READ read-only key reads a booking", r.ok, str(r.status_code))
    r = ext.post(base + "ext/bookings", json={"answers": {"customer_name": "x"}}, timeout=30)
    R.check("KEY-SCOPE read-only key can't create one (OUT_OF_SCOPE)", r.status_code == 403, str(r.status_code))
    admin.post(f"api-keys/{k['id']}/revoke")
    r = ext.get(base + f"ext/bookings/{b2['booking_id']}", timeout=30)
    R.check("KEY-REVOKE revoked key refused at once", r.status_code == 401, str(r.status_code))

    # MF-SLACK: the inspection card still posts for the finished booking. Finishing doesn't
    # hurry it: Vayu still waits up to 5 minutes after Submit for the files, then rockwell takes
    # about a minute (staging, 2026-12-11: 6 min 6 s), so give it 10
    hit = slack.wait_for("card", lambda t: b4["booking_id"] in t and "inspection completed" in t, 600)
    R.check("MF-SLACK card in #inspection_completed for the booking finished without files",
            hit is not None)
    for b in (b1, b2):          # Admin may delete any booking: staging's lists stay clean
        admin.call("DELETE", f"bookings/{b['id']}")
    R.say("- edge bookings for tomorrow deleted")


def users(api: Api, role: str) -> list[dict]:
    out, page = [], 1
    while True:
        j = api.get("users", params={"role": role, "page_size": 200, "page": page})
        out += j.get("results", []) if isinstance(j, dict) else j
        if not (isinstance(j, dict) and j.get("next")):
            return out
        page += 1


def notice_to(admin: Api, user_id: int, city: str, title: str) -> dict:
    """An urgent notice (pushed) that reaches one expert only: every other expert is left out,
    so no beta tester's phone gets it."""
    now = datetime.now(IST)
    others = [u["id"] for u in users(admin, "expert") if u["id"] != user_id]
    return admin.post("admin/notices", {
        "level": "urgent", "title": title[:60], "body": "Sanity test: tap Got it.",
        "audience": "expert", "cities": [city], "excluded": others[:500],
        "starts_at": now.isoformat(), "ends_at": (now + timedelta(hours=3)).isoformat()})


if __name__ == "__main__":
    sys.exit(main())
