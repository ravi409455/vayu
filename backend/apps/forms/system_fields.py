"""Locked system fields per form type (REQUIREMENTS §3, §11). The system relies on these keys for
search, tap-to-call, filters and dashboards; admins can relabel or move them, never remove them."""
from .access import STAGES

PAID = {"==": [{"var": "end.taking_payment"}, True]}

SYSTEM_FIELDS: dict[str, list[dict]] = {
    "booking": [
        {"key": "booking_id", "label": "Booking ID", "type": "short_text", "required": True},
        {"key": "customer_name", "label": "Customer name", "type": "short_text",
         "required": True},
        {"key": "customer_phone", "label": "Customer phone", "type": "phone", "required": True},
        {"key": "address", "label": "Address", "type": "long_text", "required": True},
        {"key": "city", "label": "City", "type": "master_list", "config": {"list": "city"},
         "required": True},
        {"key": "inspection_date", "label": "Date", "type": "date", "required": True},
        {"key": "inspection_time", "label": "Time", "type": "time", "required": True},
        {"key": "inspection_type", "label": "Inspection type", "type": "form_choice",
         "required": True},
        {"key": "car_make_model", "label": "Car make/model", "type": "master_list",
         "config": {"list": "car_make_model"}, "required": True},
        {"key": "lead_owner", "label": "Lead owner", "type": "user_picker",
         "config": {"role": "ops"}},
        {"key": "assigned_expert", "label": "Assigned expert", "type": "user_picker",
         "config": {"role": "expert"}},
    ],
    # an inspection form has none: the chassis number is an ordinary question like any other,
    # added by whoever builds the form (owner, 2026-12-08)
    "custom": [],
    # the check-in the expert does before the inspection
    "start": [
        {"section": "Check-in",
         "key": "checkin_gps", "label": "Your location", "type": "gps", "required": True,
         "config": {"auto": True}},
        {"section": "Check-in",
         "key": "checkin_time", "label": "Date and time", "type": "datetime", "required": True,
         "config": {"auto": True}},
        {"section": "Check-in",
         "key": "selfie", "label": "Your selfie", "type": "photo", "required": True,
         "config": {"max_count": 1, "capture": "camera", "camera": "front"}},
    ],
    # the wrap-up has no locked fields: payment is ordinary form fields (owner, 2026-11-24)
    "end": [],
    # nor the review: everything in it is the Admin's (owner, 2026-12-02)
    "review": [],
}

# the expert's pay (owner, 2026-12-02 and 12-07): bonuses T-shirt ₹50, on time ₹50, Google
# review ₹30; cancelled on arrival ₹200, cancelled after waiting the full base, both without
# bonuses; a completed one after a long wait adds ₹150. Per expert, Admin changes the formulas.
# One line at a time (owner, 2026-12-09): the Review shows each line and their total.
DONE = '{review.outcome} = "completed"'
# Ops' own outcomes (owner, 2026-12-10): "No pay" (a refunded, poor inspection) pays nothing at
# all, an adjustment included; "Conveyance only" pays the travel, no fee
NO_PAY = '{review.outcome} = "no_pay"'
NO_FEE = f'OR({NO_PAY}, {{review.outcome}} = "conveyance_only")'
BASE_FEE = f'IF({NO_FEE}, 0, IF({{review.outcome}} = "cancelled_on_arrival", 200, 400))'
BONUSES = (f'IF({DONE}, IF({{review.tshirt}}, 50, 0) + IF({{review.on_time}}, 50, 0) + '
           'IF({review.google_review}, 30, 0), 0)')
WAITING = f'IF({DONE}, IF({{review.waited_hour}}, 150, 0), 0)'
PAY = '{review.base_fee} + {review.bonuses} + {review.waiting_fee} + {review.conveyance_pay}'
# filled by the system (rockwell): Ops only read them, Admin may correct them; the Review is
# never an Expert's
SYSTEM_WRITES = {"ops": {stage: "view" for stage in STAGES}}
ADJUSTED = {"!!": [{"var": "review.adjustment"}]}
CONVEYANCE_FIELDS = [
    {"section": "Conveyance", "key": "from_where", "label": "From where", "type": "short_text",
     "helper_text": "Filled by the system", "access": SYSTEM_WRITES},
    {"section": "Conveyance", "key": "km_to_here", "label": "km to here", "type": "number",
     "helper_text": "Filled by the system", "access": SYSTEM_WRITES},
    {"section": "Conveyance", "key": "km_back_home", "label": "km back home", "type": "number",
     "helper_text": "Filled by the system", "access": SYSTEM_WRITES},
    {"section": "Conveyance", "key": "conveyance_problem", "label": "Problem note",
     "type": "long_text", "helper_text": "Filled by the system when the km can't be worked out",
     "access": SYSTEM_WRITES},
    {"section": "Conveyance", "key": "travel_rate", "label": "₹ per km", "type": "calc",
     "helper_text": "The assigned expert's rate (Admin › Users)",
     "config": {"formula": "{expert.travel_rate}", "money": True, "decimals": 2}},
    # a plain number with ₹: money can't be below 0, an adjustment can; 0 to start with, so the
    # conveyance never waits for it
    {"section": "Conveyance", "key": "adjustment", "label": "Adjustment ₹", "type": "number",
     "helper_text": "Minus allowed, e.g. -20",
     "config": {"unit": "₹", "decimals": 2, "default": 0}},
    {"section": "Conveyance", "key": "adjustment_reason", "label": "Reason for the adjustment",
     "type": "short_text", "show_if": ADJUSTED, "required_if": ADJUSTED},
    {"section": "Conveyance", "key": "conveyance", "label": "Conveyance", "type": "calc",
     "helper_text": "(km to here + km back home) × ₹ per km + adjustment",
     "config": {"formula": "({review.km_to_here} + {review.km_back_home}) * "
                           "{review.travel_rate} + {review.adjustment}",
                "money": True, "decimals": 2}},
]
# Approved only once an adjustment says why: a check the Review starts with, Admin may change it
APPROVE_CHECK = {"or": [{"!": [{"var": "review.approved"}]}, {"!": [ADJUSTED["!!"][0]]},
                        {"!!": [{"var": "review.adjustment_reason"}]}]}
# Approved only once a "No pay" / "Conveyance only" says why
NO_FEE_CHECK = {"or": [{"!": [{"var": "review.approved"}]},
                       {"!": [{"in": [{"var": "review.outcome"}, ["no_pay", "conveyance_only"]]}]},
                       {"!!": [{"var": "review.no_fee_reason"}]}]}
OUTCOMES = [{"key": "completed", "label": "Completed"},
            {"key": "cancelled_on_arrival", "label": "Cancelled on arrival"},
            {"key": "cancelled_after_wait", "label": "Cancelled after waiting"},
            {"key": "no_pay", "label": "No pay"},
            {"key": "conveyance_only", "label": "Conveyance only"}]
NO_FEE_SHOWN = {"in": [{"var": "review.outcome"}, ["no_pay", "conveyance_only"]]}
# what happened at the visit: the Review opens from the check-in, also on a cancelled booking
VISIT_FIELDS: list[dict] = [
    {"section": "Visit", "key": "outcome", "label": "What happened?", "type": "single_choice",
     "config": {"options": OUTCOMES}, "required": True},
    {"section": "Visit", "key": "no_fee_reason", "label": "Why no fee?", "type": "short_text",
     "helper_text": "e.g. Customer refunded: poor inspection",
     "show_if": NO_FEE_SHOWN, "required_if": NO_FEE_SHOWN},
    {"section": "Visit", "key": "waited_hour", "label": "Expert waited about 1 hour?",
     "type": "yes_no", "required": True},
]

# fields a new form of a type starts with, as ordinary fields the Admin may change or remove
STARTER_FIELDS: dict[str, list[dict]] = {
    "review": [
        *VISIT_FIELDS,
        {"section": "Expert conduct", "key": "tshirt", "label": "Wore the CarCID T-shirt?",
         "type": "yes_no", "required": True},
        # what Ops judge by, shown from the expert's own forms (Show answer)
        {"section": "Expert conduct", "key": "checkin_selfie", "label": "Check-in selfie",
         "type": "show_answer", "config": {"source": "start.selfie"}},
        {"section": "Expert conduct", "key": "on_time", "label": "Reached on time?",
         "type": "yes_no", "required": True},
        {"section": "Expert conduct", "key": "google_review", "label": "Google review taken?",
         "type": "yes_no", "required": True,
         "helper_text": "Yes only if the screenshot shows the review posted. Bonus ₹30."},
        # to judge "on time" by (owner, 2026-12-09)
        {"section": "Expert conduct", "key": "booked_time_shown", "label": "Booked for",
         "type": "show_answer", "config": {"source": "booking.inspection_time"}},
        {"section": "Expert conduct", "key": "checkin_time_shown", "label": "Checked in at",
         "type": "show_answer", "config": {"source": "start.checkin_time"}},
        # both payments an expert can take: the delay one (inspection forms, "Inspection Delay";
        # the same keys in PDI, Used Car and EV) and the wrap-up one (owner, 2026-12-02); Ops
        # correct a wrong wrap-up payment right here (owner, 2026-12-10: "Can be edited here")
        {"section": "Payment", "key": "delay_shown", "label": "Inspection 45 minutes delayed?",
         "type": "show_answer", "config": {"source": "inspection.inspection_45_minutes_delayed"}},
        {"section": "Payment", "key": "delay_amount_shown", "label": "Delay: amount",
         "type": "show_answer", "config": {"source": "inspection.delay_amount"}},
        {"section": "Payment", "key": "delay_mode_shown", "label": "Delay: payment mode",
         "type": "show_answer", "config": {"source": "inspection.delay_payment_mode"}},
        {"section": "Payment", "key": "delay_screenshot_shown",
         "label": "Delay: payment screenshot",
         "type": "show_answer", "config": {"source": "inspection.delay_payment_screenshot"}},
        {"section": "Payment", "key": "payment_mode_shown", "label": "Wrap-up: payment mode",
         "type": "show_answer",
         "config": {"source": "end.payment_mode", "editable": True}},
        {"section": "Payment", "key": "payment_amount_shown", "label": "Wrap-up: amount taken",
         "type": "show_answer",
         "config": {"source": "end.payment_amount", "editable": True}},
        {"section": "Payment", "key": "payment_screenshot_shown",
         "label": "Wrap-up: payment screenshot", "type": "show_answer",
         "config": {"source": "end.payment_screenshot", "editable": True}},
        {"section": "Payment", "key": "payment_ok", "label": "Payments taken properly?",
         "type": "yes_no"},
        # how far the expert travelled for this booking (docs/plan-clappia-coexistence.md §2.4):
        # rockwell works the km out from the check-ins and writes them (Ops see, Admin may fix);
        # Ops add or take off money with a reason; the rest is a formula
        *CONVEYANCE_FIELDS,
        # one Calculation per line, so Ops see what the total is made of (owner, 2026-12-09)
        {"section": "Expert pay", "key": "base_fee", "label": "Base fee", "type": "calc",
         "helper_text": "₹200 if cancelled on arrival, ₹0 if No pay or Conveyance only, "
                        "else ₹400",
         "config": {"formula": BASE_FEE, "money": True}},
        {"section": "Expert pay", "key": "bonuses", "label": "Bonuses", "type": "calc",
         "helper_text": "Completed only: T-shirt ₹50, on time ₹50, Google review ₹30",
         "config": {"formula": BONUSES, "money": True}},
        {"section": "Expert pay", "key": "waiting_fee", "label": "Waiting", "type": "calc",
         "helper_text": "Completed after about 1 hour's wait: ₹150",
         "config": {"formula": WAITING, "money": True}},
        {"section": "Expert pay", "key": "conveyance_pay", "label": "Conveyance pay",
         "type": "calc",
         "helper_text": "From the Conveyance section; ₹0 if No pay",
         # here, not in the conveyance: an outcome not yet answered would leave it empty
         "config": {"formula": f"IF({NO_PAY}, 0, {{review.conveyance}})", "money": True,
                    "decimals": 2}},
        {"section": "Expert pay", "key": "total_fee", "label": "Total inspection fee",
         "type": "calc", "helper_text": "Base fee + bonuses + waiting + conveyance",
         "config": {"formula": PAY, "money": True, "decimals": 2}},
        {"section": "Approval", "key": "approved", "label": "Approved?", "type": "yes_no"},
    ],
    # a starting point for the wrap-up's payment questions
    "end": [
        {"section": "Payment",
         "key": "taking_payment", "label": "Taking payment?", "type": "yes_no", "required": True},
        {"section": "Payment",
         "key": "payment_mode", "label": "Payment mode", "type": "single_choice",
         "config": {"options": [{"key": "cash", "label": "Cash"}, {"key": "upi", "label": "UPI"},
                                {"key": "card", "label": "Card"},
                                {"key": "bank_transfer", "label": "Bank transfer"},
                                {"key": "cheque", "label": "Cheque"}]},
         "required_if": PAID, "show_if": PAID},
        {"section": "Payment",
         "key": "payment_amount", "label": "Amount", "type": "currency",
         "required_if": PAID, "show_if": PAID},
        {"section": "Payment",
         "key": "payment_screenshot", "label": "Payment screenshot", "type": "photo",
         "config": {"max_count": 1, "hide_from_customer": True}, "required_if": PAID,
         "show_if": PAID},
    ],
}

# the checks a new form of a type starts with (VersionCheck: rule, message, its fields)
STARTER_CHECKS: dict[str, list[dict]] = {
    "review": [{"rule": APPROVE_CHECK, "fields": ["approved"],
                "message": "Add a reason for the adjustment before approving."},
               {"rule": NO_FEE_CHECK, "fields": ["approved"],
                "message": "Say why there is no fee before approving."},
               # the pay lines wait for it: approved without it, the payout would read blank
               {"rule": {"or": [{"!": [{"var": "review.approved"}]},
                                {"!!": [{"var": "review.outcome"}]}]},
                "fields": ["approved"], "message": "Say what happened before approving."}],
}

# the one page each of these forms starts with
PAGE_TITLE = {"booking": "Page 1", "custom": "Page 1", "entry": "Page 1", "start": "Check-in",
              "end": "Wrap-up", "review": "Review"}
