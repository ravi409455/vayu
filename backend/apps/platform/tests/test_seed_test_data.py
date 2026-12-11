"""Test data for outside testers: guarded wipe, then every flow filled in."""
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.bookings.models import Booking
from apps.media.tests.conftest import s3  # noqa: F401  (in-memory storage)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)
PW = "Tester-pass-123"


def test_it_refuses_on_production_or_without_the_name(settings, s3):  # noqa: F811
    settings.SERVER_KIND = "production"
    with pytest.raises(CommandError, match="production"):
        call_command("seed_test_data", confirm="local", password=PW)
    settings.SERVER_KIND, settings.SERVER_NAME = "test", "staging-1"
    Booking.objects.create(booking_id="AV66022", answers={}, inspection_type="pdi")
    with pytest.raises(CommandError, match="name"):
        call_command("seed_test_data", confirm="wrong", password=PW)
    assert Booking.objects.filter(booking_id="AV66022").exists()        # nothing wiped


def test_it_fills_every_flow(settings, s3):  # noqa: F811
    settings.SERVER_KIND, settings.SERVER_NAME = "test", "staging-1"
    call_command("seed_test_data", confirm="staging-1", password=PW)
    stages = {b.booking_id: b.stage for b in Booking.objects.all()}
    import re

    assert all(re.fullmatch(r"[A-Z]{2}\d{5}", k) for k in stages), sorted(stages)
    for stage in ("draft", "assigned", "submitted", "completed", "cancelled"):
        assert stage in stages.values(), stage
    assert "in_progress" not in stages.values()             # testers start their own
    from apps.accounts.models import User

    # the real staff, as production gets them (staff.csv): sign-in name = first name + the
    # phone's last three digits; "Delhi NCR" is every NCR city, and bookings stay in an
    # expert's own cities
    staff = {u.username: u for u in User.objects.all()}
    assert {k: (staff[k].name, staff[k].role) for k in ("nitish690", "vikrant141", "rahul155")} \
        == {"nitish690": ("Nitish Yadav", "admin"), "vikrant141": ("Vikrant Mishra", "ops"),
            "rahul155": ("Rahul Kumar", "expert")}
    assert all(u.check_password(PW) for u in staff.values()) and len(staff) == 19
    assert all(u.username.endswith(u.phone[-3:]) for u in staff.values())
    assert len(staff["priyanshu021"].cities) == 8 and "noida" in staff["priyanshu021"].cities
    assert staff["mitesh072"].cities == ["ahmedabad"] and staff["vikrant141"].cities == []
    for u in staff.values():                                  # no expert's sign-in is empty
        if u.role == "expert":
            mine = set(Booking.objects.filter(assigned_expert=u).values_list("stage", flat=True))
            assert mine, u.username
    assert {"assigned", "completed"} <= set(Booking.objects.filter(
        assigned_expert=staff["mitesh072"]).values_list("stage", flat=True))
    for b in Booking.objects.exclude(assigned_expert=None):
        assert b.assigned_expert and b.answers["city"] in b.assigned_expert.cities, b.booking_id
    assert not Booking.objects.filter(inspection_type="tour").exists()    # the form, no bookings
    # owner, 2026-12-10: the check-in's Travel, the km rockwell writes, the wrap-up payment
    from apps.bookings.models import BookingReview, Inspection

    sent = Inspection.objects.filter(status="submitted")
    came = [i.answers["start"].get("coming_from") for i in sent]
    assert {"home", "previous_booking"} <= set(came), came
    assert all(i.answers["start"]["previous_booking"]["label"] for i in sent
               if i.answers["start"].get("coming_from") == "previous_booking")
    # a real place in the booking's city, and the check-in's GPS there (rockwell's km are real)
    from apps.platform.setup.testdata import PLACES

    for i in sent:
        a, gps = i.booking.answers, i.answers["start"]["checkin_gps"]
        lat, lng = next((la, ln) for name, la, ln in PLACES[a["city"]]
                        if a["address"].endswith(name))
        assert abs(gps["lat"] - lat) < 0.01 and abs(gps["lng"] - lng) < 0.01, a["booking_id"]
    assert any(i.answers["end"].get("taking_payment") for i in sent)
    assert any(i.answers["end"].get("payment_mode") == "upi"
               and i.answers["end"].get("payment_screenshot") for i in sent)
    km = [r.answers for r in BookingReview.objects.filter(booking__stage="completed")]
    assert km and all(a.get("km_to_here") and a.get("from_where") for a in km)
    assert any(a.get("km_back_home") for a in km) and any(a.get("conveyance") for a in km)
    quick = Booking.objects.filter(inspection_type="quick_pdi")
    assert sorted(quick.values_list("stage", flat=True)) == \
        ["assigned"] * 3 + ["completed"] * 2 + ["draft"]
    from apps.forms.models import Field, Form, Page

    pages = Page.objects.filter(version__form__key="quick_pdi").order_by("order")
    # five checks a page; the first also asks the chassis number (an ordinary question)
    assert [Field.objects.filter(section__page=p, is_system=False).count() for p in pages] == [6, 5]
    assert Form.objects.filter(key="tour").exists()
    from apps.exports.models import ReportTemplate

    payout = ReportTemplate.objects.get(name="Expert payout")         # the sample report
    assert payout.filters == {"stage": "completed,cancelled"}
    assert [c["header"] for c in payout.columns][:2] == ["Engineer", "Expert ID"]
    assert "Total Inspection Fee" in [c["header"] for c in payout.columns]
    from apps.media.services import missing_files

    waiting = [missing_files(b) for b in Booking.objects.filter(stage="submitted")]
    assert any(rows and not any(r["required"] for r in rows) for rows in waiting)  # can finish
    assert any(any(r["required"] for r in rows) for rows in waiting)    # needs an upload first
    # a rule that looks at the booking counts here too: a Used Car's body frame photo is required
    from apps.media.models import MediaAsset

    used = next(b for b in Booking.objects.filter(stage="submitted", inspection_type="used_car"))
    counted = used.counted_inspection()
    assert counted is not None
    frame = counted.answers["inspection"]["driver_side_a_pillar_image"]
    MediaAsset.objects.filter(id__in=frame).update(status="uploading")
    row = next(r for r in missing_files(used) if r["key"] == "driver_side_a_pillar_image")
    assert row["required"] is True
    # Ops' own key checks print in a table of their own, only on a report that has some
    import io

    import pypdf

    from apps.reports.tasks import build_pdf, published_template

    oldest = list(Booking.objects.filter(stage="completed").order_by("created_at")[:9])

    def report_text(nth: int) -> str:
        b = oldest[nth - 1]                                   # the nth booking the seed made
        insp = b.counted_inspection()
        assert insp is not None
        template = published_template(b, insp)
        assert template is not None
        pdf, _ = build_pdf(b, insp, template, "tok", 1)
        return "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)

    named = report_text(1)
    assert "Additional key checks" in named and "Service history" in named
    assert "Verified, 3 services" in named and "Clean car overall" in named
    assert "Key Check 3" not in named                       # an unnamed pair prints nothing
    for text in (named, used_report := report_text(2)):   # a late start is not printed
        assert "Inspection Delay" not in text and "45 Minutes Delayed" not in text
    plain = report_text(9)
    assert "Additional key checks" not in plain and "Key Check 1" not in plain
    assert "Mfg. Date" in named and "March, 2024" in named          # on the cover (PDI, EV)
    assert "Estimated Price" in used_report and "12,50,000" in used_report
    assert "Service history" in used_report and "36,400 km" in used_report
    assert "Not able to check" in used_report           # an empty answer prints its fallback
    # a Used Car has the date in Vayu (rockwell fills it) but not on its report (owner)
    assert "Mfg. Date" not in used_report and "Estimated Price" not in named
    # the cover counts everything the expert recorded; "Not able to check" has no tile or list
    for text in (named, plain, used_report):
        cover = text.upper().split("DOCUMENTS")[0]            # the table headings print in capitals
        assert "CHECKPOINTS INSPECTED" in cover and "CHECKS DONE" not in cover
        assert "NOT ABLE TO CHECK" not in cover and "Not able to check:" not in text
    # the count is the form's predefined checkpoints: the same on every inspection of a type
    from apps.reports import context

    counts: dict[str, set[str]] = {}
    for done in Booking.objects.filter(stage="completed"):
        made = done.counted_inspection()
        assert made is not None
        src = context.Source(done, made, revision=1, token="t")
        counts.setdefault(done.inspection_type, set()).add(src.values()["sys"]["points"])
    assert counts == {"pdi": {"336"}, "used_car": {"350"}, "ev": {"303"}, "quick_pdi": {"11"}}, counts
    # the expert's own summary text is never printed (as in Clappia): only Ops' comment is
    assert "Expert comments" in named and "Minor issues noted" not in named
    assert "Expert comments" not in plain and "Minor issues noted" not in plain
    quick_done = quick.filter(stage="completed").first()            # Quick PDI has its own report
    assert quick_done is not None
    made = quick_done.counted_inspection()
    assert made is not None
    template = published_template(quick_done, made)
    assert template is not None
    pdf, _ = build_pdf(quick_done, made, template, "tok", 1)
    text = "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    assert "QUICK PDI REPORT" in text and quick_done.booking_id in text
    assert "Front bumper" in text and "Engine noise" in text
    assert any("Photos of Issues" in t for t in (named, plain, used_report))   # its photos are
    # a second run is allowed, bookings made by hand since are wiped with the rest
    Booking.objects.create(booking_id="BY-HAND", answers={}, inspection_type="pdi")
    call_command("seed_test_data", confirm="staging-1", password=PW)
    assert not Booking.objects.filter(booking_id="BY-HAND").exists()
    from apps.entries.models import Entry  # Service history, SH0001 on
    got = dict(Entry.objects.values_list("entry_id", "status"))
    assert got == {"SH0001": "submitted", "SH0002": "submitted", "SH0003": "archived",
                   "": "draft"}                                  # a draft is numbered on submit
    assert Entry.objects.get(status="draft").created_by.username == "vikrant141"
    from apps.forms.models import Field  # the car from the shared list (owner, 2026-12-08)
    car = Field.objects.get(version__form__key="service_history", key="car_make_model")
    assert (car.type, car.config["list"]) == ("master_list", "car_make_model")
    from apps.forms.models import MasterList  # a car not in the list is typed in
    assert MasterList.objects.get(key="car_make_model").allow_typed is True
    assert Entry.objects.get(entry_id="SH0001").answers["car_make_model"] == "hyundai_creta"


def test_a_local_settings_flag_never_wipes_a_production_database(settings, s3):  # noqa: F811
    """F-213: the database says what server it is (written by setup_platform)."""
    from apps.core.models import Setting

    Setting.objects.create(key="server", value={"kind": "production", "name": "prod"})
    settings.SERVER_KIND, settings.SERVER_NAME = "local", "local"      # the wrong --settings
    with pytest.raises(CommandError, match="production"):
        call_command("seed_test_data", confirm="local", password=PW)


def test_e2e_reset_only_wipes_an_e2e_database(settings):
    settings.SETTINGS_MODULE = "vayu.settings.e2e"
    with pytest.raises(CommandError, match="e2e database"):
        call_command("e2e_reset")                    # the test database is no e2e one


@pytest.mark.parametrize("clock", ["06:00", "13:10", "23:50"])
def test_today_looks_like_a_real_day_whenever_it_is_seeded(settings, s3, clock):  # noqa: F811
    """Owner, 2026-11-29: nothing in progress, nothing finished before it could have happened,
    no expert in two places at once, one city per expert, what is left of today still to come."""
    from datetime import timedelta

    from django.utils import timezone
    from freezegun import freeze_time

    from apps.bookings import timing
    from apps.bookings.models import Inspection

    settings.SERVER_KIND, settings.SERVER_NAME = "test", "staging-1"
    with freeze_time(f"2026-11-28 {clock}:00+05:30", tick=True):
        call_command("seed_test_data", confirm="staging-1", password=PW)
        now, today = timezone.now(), timezone.localdate()
        assert not Booking.objects.filter(stage="in_progress").exists()
        # Mine and All differ: more than one Lead owner
        assert len({b.answers.get("lead_owner") for b in Booking.objects.all()}) > 1
        assert not Booking.objects.filter(started_at__gt=now).exists()
        assert not Inspection.objects.filter(submitted_at__gt=now).exists()
        day: dict[str, list] = {}
        for b in Booking.objects.filter(inspection_date=today, assigned_expert__isnull=False) \
                .exclude(stage="cancelled").select_related("assigned_expert"):
            when, expert = timing.slot(b), b.assigned_expert
            assert when is not None and expert is not None
            day.setdefault(expert.username, []).append((when, b.city))
            if b.stage == "assigned":
                assert when - now >= timedelta(minutes=55), (b.booking_id, clock)
            else:
                assert b.stage == "completed", (b.booking_id, b.stage)
        for who, mine in day.items():
            slots = sorted(when for when, _ in mine)
            gaps = [later - sooner for sooner, later in zip(slots, slots[1:], strict=False)]
            assert all(g >= timedelta(hours=2) for g in gaps), (who, clock, slots)
            assert len({city for _, city in mine}) == 1, who
        done_today = Booking.objects.filter(inspection_date=today, stage="completed").count()
        to_come = Booking.objects.filter(inspection_date=today, stage__in=("assigned", "draft"))
        assert (done_today, to_come.count()) == {"06:00": (0, 11), "13:10": (5, 11),
                                                 "23:50": (9, 0)}[clock]
        assert Booking.objects.filter(timing.quick_q(timing.config())).count() == 1   # "too quick"
        assert Booking.objects.filter(late_minutes__gte=45).count() == 1   # and one late start


def test_the_wipe_keeps_published_app_builds(settings, s3):  # noqa: F811
    """A reseed must not take the app off the welcome page: release rows and app/ files stay."""
    from apps.media import storage
    from apps.notify.models import AppRelease
    from apps.platform.setup import testdata

    AppRelease.objects.create(version_code=101, version_name="0.5.6", file_key="app/vayu-101.apk",
                              size=3, sha256="0" * 64, notes="x")
    c = storage.client()
    for key in ("app/vayu-101.apk", "media/photo.jpg"):
        c.put_object(Bucket=settings.S3_BUCKET, Key=key, Body=b"abc")
    testdata.wipe()
    assert list(AppRelease.objects.values_list("version_code", flat=True)) == [101]
    keys = {o["Key"] for o in c.list_objects_v2(Bucket=settings.S3_BUCKET).get("Contents", [])}
    assert keys == {"app/vayu-101.apk"}
    AppRelease.objects.create(version_code=102, version_name="0.5.7", file_key="app/vayu-102.apk",
                              size=3, sha256="1" * 64, notes="")    # the next publish still works


def test_the_wipe_never_reuses_a_form_versions_id(settings, s3):  # noqa: F811
    """A phone keeps a published form by its id (staging, 2026-12-03: it showed an old check-in)."""
    from apps.forms.models import Form, FormVersion
    from apps.platform.setup import testdata

    form = Form.objects.create(type="custom", key="x", name="X")
    FormVersion.objects.create(form=form, number=1)
    used = set(FormVersion.objects.values_list("pk", flat=True))
    testdata.wipe()                                 # makes the check-in and wrap-up forms anew
    form = Form.objects.create(type="custom", key="x", name="X")
    FormVersion.objects.create(form=form, number=1)
    assert not used & set(FormVersion.objects.values_list("pk", flat=True))


def test_a_file_the_store_refuses_is_sent_again_and_a_lasting_failure_stops_the_seed(monkeypatch):
    """Staging, 2026-11-30: one "ServiceUnavailable" after 17 minutes lost the whole seed."""
    from apps.platform.setup import testdata

    calls: list[str] = []

    def put(key, data, ctype):
        calls.append(key)
        if len(calls) < 3:
            raise RuntimeError("ServiceUnavailable")

    monkeypatch.setattr(testdata.storage, "put", put)
    monkeypatch.setattr(testdata.clock, "sleep", lambda s: None)
    testdata._send("k", b"x", "image/jpeg")
    assert calls == ["k"] * 3                                    # two refusals, then it went
    monkeypatch.setattr(testdata.storage, "put", lambda *a: 1 / 0)
    pics = testdata.Pictures()
    pics.sent.append(pics.pool.submit(testdata._send, "k", b"x", "image/jpeg"))
    with pytest.raises(ZeroDivisionError):
        pics.wait()


def test_the_wipe_deletes_again_what_the_store_refused(settings, s3, monkeypatch):  # noqa: F811
    from apps.media import storage
    from apps.platform.setup import testdata

    c = storage.client()
    for n in range(3):
        c.put_object(Bucket=settings.S3_BUCKET, Key=f"bookings/{n}", Body=b"x")
    real, calls = c.delete_objects, []

    def refuse_twice(**kw):
        calls.append(kw)
        if len(calls) == 1:
            raise RuntimeError("ServiceUnavailable")
        if len(calls) == 2:                           # the call went, the files did not
            return {"Errors": [{"Key": "bookings/0", "Code": "InternalError"}]}
        return real(**kw)

    monkeypatch.setattr(c, "delete_objects", refuse_twice)
    monkeypatch.setattr(testdata.clock, "sleep", lambda s: None)
    testdata.wipe()
    assert len(calls) == 3
    assert c.list_objects_v2(Bucket=settings.S3_BUCKET).get("KeyCount") == 0
