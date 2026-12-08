"""Forms filled on their own that the setup makes: Service history orders, rebuilt from Clappia's
Service History app (SER179552, read 2026-12-08; docs/plan-custom-forms-impl.md, appendix).
Old Clappia entries are not moved. No PDF template (owner)."""
from typing import Any

from apps.accounts.models import User
from apps.forms import services as form_services
from apps.forms.models import Form, FormType

from . import build
from .clappia import slug

BRANDS = ["Audi", "BMW", "Chevrolet", "Citroën", "Fiat", "Ford", "Honda", "Hyundai", "Isuzu",
          "Jaguar", "Jeep", "Kia", "Mahindra", "Maruti Suzuki", "Mercedes", "MG", "Nissan",
          "Renault", "Skoda", "Tata", "Toyota", "Volkswagen", "Others"]
ORDER_TYPES = ["Along with Inspection", "Just service history", "Service history + Analysis"]


def _choices(labels: list[str], dropdown: bool = False) -> dict[str, Any]:
    options = [{"key": slug(x), "label": x} for x in labels]
    return {"options": options, **({"display": "dropdown"} if dropdown else {})}


def service_history_spec() -> dict[str, Any]:
    q: list[dict[str, Any]] = [
        {"key": "customer_name", "label": "Customer name", "type": "short_text"},
        {"key": "customer_phone", "label": "Customer phone", "type": "phone", "required": True},
        {"key": "car_brand", "label": "Car brand", "type": "single_choice", "required": True,
         "config": _choices(BRANDS, dropdown=True)},
        {"key": "car_brand_other", "label": "Car brand name", "type": "short_text",
         "required": True, "show_if": {"==": [{"var": "entry.car_brand"}, "others"]}},
        {"key": "registration_no", "label": "Registration number", "type": "short_text",
         "required": True},
        {"key": "chassis_no", "label": "Chassis number", "type": "short_text"},
        {"key": "engine_no", "label": "Engine number", "type": "short_text"},
        {"key": "order_type", "label": "Order type", "type": "single_choice", "required": True,
         "config": _choices(ORDER_TYPES)},
        {"key": "amount", "label": "Amount", "type": "currency", "required": True,
         "helper_text": "How much have we charged for service history"},
        {"key": "vendor", "label": "Vendor", "type": "single_choice",
         "config": _choices(["Vendor 1", "Vendor 2"])},
        {"key": "cancelled", "label": "Order cancelled?", "type": "yes_no", "required": True},
    ]
    for f in q:
        f.setdefault("config", {})
        f.setdefault("required", False)
    return {"pages": [{"title": "Page 1", "sections": [{"title": "Order details", "fields": q}]}]}


COLUMNS = ["customer_name", "car_brand", "registration_no", "order_type", "amount", "cancelled"]


def service_history(admin: User) -> str:
    """Made and published once; the Admin's later changes are never overwritten."""
    form = Form.objects.filter(key="service_history").first()
    made = form is None
    if form is None:
        form = form_services.create_form(admin, key="service_history", name="Service history",
                                          kind=FormType.ENTRY, entry_prefix="SH")
    result = build.apply(admin, form, service_history_spec())
    if made:
        form_services.save_entry_settings(admin, form, {
            "entry_columns": COLUMNS, "entry_access": {"ops": ["fill", "see", "edit", "archive"]},
            "ops_see": "all"})
    return result
