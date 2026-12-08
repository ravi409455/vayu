"""Export and import of a form filled on its own (2026-12-08 check from the owner): its entry ID
prefix, access and PDF layout travel with it; a copy takes a new prefix; a file brought back to
the server it came from reuses its pictures instead of making second copies."""
import pytest

from apps.entries.tests.test_entries import FIELDS, _version
from apps.forms import promote
from apps.forms.models import Form, FormAsset, FormType
from apps.media.tests.conftest import png, s3  # noqa: F401  (in-memory S3 for the pictures)
from apps.reports.models import PdfTemplate, PdfTemplateVersion
from apps.reports.service import ENTRY_DEFINITION

pytestmark = pytest.mark.django_db


@pytest.fixture
def sh():
    form = Form.objects.create(key="service_history", type=FormType.ENTRY, name="Service history",
                               entry_prefix="SH", entry_access={"ops": ["fill", "see"]},
                               ops_see="own")
    v = _version(form, 1, FIELDS)
    t = PdfTemplate.objects.create(form=form)
    PdfTemplateVersion.objects.create(template=t, number=1, status="published",
                                      definition=ENTRY_DEFINITION)
    return promote.export_bundle(v)


def _elsewhere(bundle):
    """The file arriving on another server: the form isn't there."""
    Form.objects.filter(key="service_history").delete()
    return bundle


def test_settings_and_the_pdf_layout_come_along(admin, sh):
    r = admin.post("/api/v1/promote/import", _elsewhere(sh), format="json")
    assert r.status_code == 201, r.json()
    form = Form.objects.get(pk=r.json()["form"])
    assert (form.type, form.entry_prefix, form.entry_access, form.ops_see) == \
        ("entry", "SH", {"ops": ["fill", "see"]}, "own")
    assert PdfTemplateVersion.objects.filter(template__form=form, status="draft").exists()


def test_same_key_adds_a_draft_and_keeps_this_servers_settings(admin, sh):
    Form.objects.filter(key="service_history").update(entry_access={"ops": ["see"]})
    r = admin.post("/api/v1/promote/import", sh, format="json")
    assert r.status_code == 201 and r.json()["created"]["form"] is False
    assert Form.objects.get(key="service_history").entry_access == {"ops": ["see"]}


def test_a_prefix_used_here_by_another_form_is_a_conflict(admin, sh):
    _elsewhere(sh)
    Form.objects.create(key="other", type=FormType.ENTRY, name="Other", entry_prefix="SH")
    r = admin.post("/api/v1/promote/import", sh, format="json")
    assert r.json()["code"] == "IMPORT_CONFLICTS"
    assert "'SH' is used by form 'other'" in r.json()["conflicts"][0]
    bad = admin.post("/api/v1/promote/import", {**sh, "form": {**sh["form"], "key": "x2",
                                                               "entry_prefix": "s"}},
                     format="json")
    assert "needs an entry ID prefix" in bad.json()["conflicts"][0]


def test_a_copy_takes_a_new_prefix(admin, sh):
    r = admin.post("/api/v1/promote/import?as_new_key=sh_copy&as_new_name=SH%20copy"
                   "&as_new_prefix=SC", sh, format="json")
    assert r.status_code == 201, r.json()
    assert Form.objects.get(key="sh_copy").entry_prefix == "SC"
    form_id = Form.objects.get(key="service_history").id
    dup = admin.post(f"/api/v1/forms/{form_id}/duplicate", {"key": "sh_two", "name": "SH two",
                                                             "entry_prefix": "ST"}, format="json")
    assert dup.status_code == 201, dup.json()
    assert Form.objects.get(key="sh_two").entry_prefix == "ST"
    end = admin.post("/api/v1/promote/import?as_new_key=e2&as_new_name=E2",
                     {**sh, "form": {**sh["form"], "type": "end"}}, format="json")
    assert end.json()["code"] == "NOT_DUPLICABLE"


def test_a_file_brought_back_reuses_its_pictures(admin):
    from apps.forms import assets

    pic = assets.create_asset(None, png())
    bundle = {"content_type": "image/png", "name": "", "data": assets.export(pic)["data"]}
    assert assets.import_from_bundle(None, bundle, same_as=str(pic.id)).pk == pic.pk
    assert assets.import_from_bundle(None, bundle, same_as="not-an-id").pk != pic.pk
    assert FormAsset.objects.count() == 2
