"""PDFs of entries (forms filled on their own): the same templates and renderer, fed from one
entry; made fresh on Download; a webhook's PDF link and every link that leaves Vayu work for the
days set in Settings, checked when opened."""
import base64
import io
from datetime import timedelta
from types import SimpleNamespace

import pypdf
import pytest
from freezegun import freeze_time
from rest_framework.test import APIClient

from apps.core import app_settings, links
from apps.entries import services as entries
from apps.entries.tests.test_entries import FIELDS, _version
from apps.forms.models import Form, FormType
from apps.media.tests.conftest import s3  # noqa: F401  (autouse: in-memory S3)
from apps.reports.models import PdfTemplateVersion

from .test_reports import one_page

pytestmark = pytest.mark.django_db
TEXT = {"type": "text", "html": "<p>{{ sys.entry_id }} for {{ entry.customer_name }}</p>"}


def _text(pdf: bytes) -> str:
    return " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)


@pytest.fixture
def penv(make_user):
    form = Form.objects.create(key="service_history", type=FormType.ENTRY, name="Service history",
                               entry_prefix="SH", entry_access={"ops": ["fill", "see"]},
                               ops_see="own")
    _version(form, 1, FIELDS)
    admin, ops, ops2 = make_user("admin"), make_user("ops"), make_user("ops")
    e = entries.save(ops, form, None, {"customer_name": "Karan", "registration_no": "DL1",
                                       "amount": 999}, submit=True)

    def client(u):
        c = APIClient()
        c.force_authenticate(u)
        return c

    return SimpleNamespace(form=form, entry=e, admin=client(admin), ops=client(ops),
                           ops2=client(ops2))


def _publish(penv, parts=(TEXT,)):
    t = penv.admin.post("/api/v1/pdf-templates", {"form": penv.form.pk}, format="json")
    assert t.status_code == 201, t.json()
    tv = PdfTemplateVersion.objects.get(template_id=t.json()["id"])
    assert tv.definition["pages"] == []                            # a blank canvas
    tv.definition = {**one_page(*parts), "filename": "{{ sys.entry_id }}.pdf"}
    tv.status = "published"
    tv.save()
    return tv


def test_no_layout_no_pdf(penv):
    r = penv.ops.get(f"/api/v1/entries/{penv.entry.id}/pdf")
    assert r.status_code == 404 and r.json()["code"] == "NO_TEMPLATE"


def test_whoever_sees_the_entry_downloads_its_pdf_made_from_its_answers(penv):
    _publish(penv)
    r = penv.ops.get(f"/api/v1/entries/{penv.entry.id}/pdf")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf"
    assert "SH0001.pdf" in r["Content-Disposition"]
    assert "SH0001 for Karan" in _text(r.content)
    assert penv.ops2.get(f"/api/v1/entries/{penv.entry.id}/pdf").status_code == 404   # not theirs


def test_the_designer_checks_entry_questions_and_previews_an_entry(penv):
    tv = _publish(penv)
    bad = {**one_page({"type": "text", "html": "<p>{{ entry.nope }}</p>"})}
    checks = penv.admin.post(f"/api/v1/pdf-template-versions/{tv.pk}/checks",
                             {"definition": bad}, format="json").json()
    assert any(i["ref"] == "entry.nope" for i in checks["issues"])
    r = penv.admin.post(f"/api/v1/pdf-template-versions/{tv.pk}/preview",
                        {"entry": str(penv.entry.id)}, format="json")
    assert r.status_code == 200 and "SH0001 for Karan" in _text(r.content)
    none = penv.admin.post(f"/api/v1/pdf-template-versions/{tv.pk}/preview", {}, format="json")
    assert none.json()["code"] == "INVALID_ENTRY"


def test_a_pdf_link_opens_without_a_login_until_the_settings_days_pass(penv):
    _publish(penv)
    url = links.url("pdf", f"entry:{penv.entry.id}").split("/api/v1/", 1)[1]
    assert APIClient().get(f"/api/v1/{url}").status_code == 200
    app_settings.put("links", {"days": 2})
    with freeze_time(timedelta(days=3)):                   # older than the new setting allows
        assert APIClient().get(f"/api/v1/{url}").status_code == 404


def test_the_link_setting_is_checked(penv):
    assert penv.admin.put("/api/v1/settings/links", {"days": 0}, format="json").status_code == 400
    assert penv.admin.put("/api/v1/settings/links", {"days": 45},
                          format="json").json() == {"days": 45}
    assert penv.ops.put("/api/v1/settings/links", {"days": 9}, format="json").status_code == 403


def test_the_designer_previews_an_unsaved_layout_on_an_entry(penv):
    tv = _publish(penv)
    r = penv.admin.post(f"/api/v1/pdf-template-versions/{tv.pk}/preview",
                        {"entry": str(penv.entry.id), "definition": one_page(TEXT)}, format="json")
    assert r.status_code == 200, r.json()
    assert "SH0001 for Karan" in _text(base64.b64decode(r.json()["pdf"]))
    bad = penv.admin.post(f"/api/v1/pdf-template-versions/{tv.pk}/preview",
                          {"entry": str(penv.entry.id), "definition": {"pages": "x"}},
                          format="json")
    assert bad.json()["code"] == "INVALID_TEMPLATE"


def test_an_entry_has_no_inspection_values_and_its_hidden_files_stay_out(penv):
    from apps.forms.models import Field
    from apps.reports.entry_pdf import EntrySource

    v2 = _version(penv.form, 2, [*FIELDS, ("car_photo", "photo", False)])
    Field.objects.filter(version=v2, key="car_photo").update(config={"hide_from_customer": True})
    e = entries.save(penv.entry.created_by, penv.form, None, {
        "customer_name": "Meera", "registration_no": "DL2", "amount": 5}, submit=True)
    src = EntrySource(e)
    assert src.customer_hidden == {"car_photo"} and src.key_checks() == {} \
        and src.ratings() == {}
    assert src.values()["sys"]["photo_count"] == "0"


def test_a_pdf_link_of_a_booking_opens_its_report_and_a_gone_entry_is_expired(penv, monkeypatch):
    from apps.reports.models import Report
    from apps.reports.views import storage

    url = links.url("pdf", f"entry:{penv.entry.id}").split("/api/v1/", 1)[1]
    penv.entry.delete()
    assert APIClient().get(f"/api/v1/{url}").json()["code"] == "LINK_EXPIRED"
    import uuid

    no_pdf = links.url("pdf", f"booking:{uuid.uuid4()}").split("/api/v1/", 1)[1]
    assert APIClient().get(f"/api/v1/{no_pdf}").status_code == 404        # no ready PDF (yet)
    report = SimpleNamespace(key="reports/x.pdf", filename="x.pdf")       # a booking's ready PDF
    monkeypatch.setattr(Report.objects, "filter", lambda **kw: SimpleNamespace(
        first=lambda: report))
    monkeypatch.setattr(storage, "presign_get", lambda key, name: f"https://s3/{key}")
    url = links.url("pdf", f"booking:{uuid.uuid4()}").split("/api/v1/", 1)[1]
    r = APIClient().get(f"/api/v1/{url}")
    assert r.status_code == 302 and r["Location"] == f"https://s3/{report.key}"
