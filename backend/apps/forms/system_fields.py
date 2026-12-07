"""Locked system fields per form type (REQUIREMENTS §3, §11). The system relies on these keys for
search, tap-to-call, filters and dashboards; admins can relabel or move them, never remove them."""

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
    "custom": [
        # scan: the phone reads it off the chassis plate with the camera; the expert can correct it
        {"key": "chassis_no", "label": "Chassis number", "type": "short_text", "required": True,
         "config": {"scan": True}},
    ],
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

# the expert's pay (owner, 2026-12-02): bonuses T-shirt ₹50, on time ₹50, Google review ₹30; the
# base fee differs by expert, written by Admin as IF({booking.assigned_expert} = "name", …)
PAY_V1 = ('400 + IF({review.tshirt}, 50, 0) + IF({review.on_time}, 50, 0) + '
          'IF({review.google_review}, 30, 0) + {review.conveyance}')
# and by what happened (owner, 2026-12-07): cancelled on arrival ₹200, cancelled after waiting the
# full base, both without bonuses; a completed one after a long wait adds ₹150 (per expert, by
# Admin like the base fee)
PAY = ('IF({review.outcome} = "cancelled_on_arrival", 200 + {review.conveyance}, '
       'IF({review.outcome} = "cancelled_after_wait", 400 + {review.conveyance}, '
       '400 + IF({review.tshirt}, 50, 0) + IF({review.on_time}, 50, 0) + '
       'IF({review.google_review}, 30, 0) + IF({review.waited_hour}, 150, 0) + '
       '{review.conveyance}))')
OUTCOMES = [{"key": "completed", "label": "Completed"},
            {"key": "cancelled_on_arrival", "label": "Cancelled on arrival"},
            {"key": "cancelled_after_wait", "label": "Cancelled after waiting"}]
# what happened at the visit: the Review opens from the check-in, also on a cancelled booking
VISIT_FIELDS = [
    {"section": "Visit", "key": "outcome", "label": "What happened?", "type": "single_choice",
     "config": {"options": OUTCOMES}, "required": True},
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
         "type": "yes_no", "required": True},
        # both payments an expert can take: the delay one (inspection forms, "Inspection Delay";
        # the same keys in PDI, Used Car and EV) and the wrap-up one (owner, 2026-12-02)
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
         "type": "show_answer", "config": {"source": "end.payment_mode"}},
        {"section": "Payment", "key": "payment_amount_shown", "label": "Wrap-up: amount taken",
         "type": "show_answer", "config": {"source": "end.payment_amount"}},
        {"section": "Payment", "key": "payment_screenshot_shown",
         "label": "Wrap-up: payment screenshot", "type": "show_answer",
         "config": {"source": "end.payment_screenshot"}},
        {"section": "Payment", "key": "payment_ok", "label": "Payments taken properly?",
         "type": "yes_no"},
        {"section": "Expert pay", "key": "conveyance", "label": "Conveyance", "type": "currency",
         "required": True},
        {"section": "Expert pay", "key": "total_fee", "label": "Total inspection fee",
         "type": "calc", "config": {"formula": PAY, "money": True}},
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

# the one page each of these forms starts with
PAGE_TITLE = {"booking": "Page 1", "custom": "Page 1", "start": "Check-in", "end": "Wrap-up",
              "review": "Review"}
