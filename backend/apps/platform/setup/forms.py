"""The forms the setup puts on a server: our own form files in setup/frozen/, made once from the
Clappia apps (`manage.py freeze_forms`, see convert.py) and kept by hand from then on. Each holds
{"spec": pages → sections → fields, "extra": version settings (Key Checks, rating config)}."""
import json
from pathlib import Path

FROZEN = Path(__file__).parent / "frozen"
# (form key, name, inspection type, Clappia app it was made from)
INSPECTIONS = [("pdi", "PDI", "pdi", "new_car_3_0"),
               ("used_car", "Used Car", "used_car", "used_car_3_0"),
               ("ev", "EV", "ev", "ev_3_0")]


def load(name: str) -> tuple[dict, dict]:
    data = json.loads((FROZEN / f"{name}.json").read_text())
    return data["spec"], data.get("extra", {})


def booking() -> dict:
    return load("booking")[0]


PICTURES = (("@pay_qr", "Payment QR", "pay-qr.jpg"), ("@review_qr", "Google review QR",
                                                      "review-qr.png"))


def _with_pictures(admin, data: dict) -> dict:
    """Form data whose "image" fields point at the QR pictures: Clappia's CarCID payment QR and
    the Google review QR, uploaded once and found by name after (the Admin can replace them in
    the form builder)."""
    from apps.forms import assets
    from apps.forms.models import FormAsset

    text = json.dumps(data)
    for marker, label, file in PICTURES:
        if json.dumps(marker) not in text:
            continue
        pic = FormAsset.objects.filter(name=label).first() or assets.create_asset(
            admin, (Path(__file__).parent / "data" / file).read_bytes(), label)
        text = text.replace(json.dumps(marker), json.dumps(str(pic.id)))
    return json.loads(text)


TRAVEL = "Travel"


def travel_ready() -> bool:
    """Old apps can't answer the Travel section's Lookup (an expert who came from a booking
    would be stuck at check-in): it goes in only once a forced release that answers it is out
    (LOOKUP_APP_BUILD), or on a local server."""
    from django.conf import settings

    from apps.notify.models import min_app_version

    if settings.SERVER_KIND == "local":
        return True
    return bool(settings.LOOKUP_APP_BUILD) and min_app_version() >= settings.LOOKUP_APP_BUILD


def start(travel: bool = True) -> dict:
    """The check-in; without its Travel section while old apps may still check in."""
    spec = load("start")[0]
    if not travel:
        for page in spec["pages"]:
            page["sections"] = [s for s in page["sections"] if s["title"] != TRAVEL]
    return spec


def end(admin) -> dict:
    """The wrap-up, with its payment and Google review QR pictures."""
    return _with_pictures(admin, load("end")[0])


def inspection(form_key: str, admin=None) -> tuple[dict, dict]:
    """With an Admin, the pictures are put in place (the Inspection Delay payment QR)."""
    spec, extra = load(form_key)
    return (_with_pictures(admin, spec) if admin else spec), extra


def library(admin=None) -> dict:
    """The library sections and fields the inspection forms are built on (setup/common.py).
    With an Admin, the pictures are put in place (the Inspection Delay payment QR)."""
    data = json.loads((FROZEN / "library.json").read_text())
    lib = {"sections": data["sections"], "fields": data["fields"]}
    return _with_pictures(admin, lib) if admin else lib
