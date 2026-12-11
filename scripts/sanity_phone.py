"""The sanity test's phone part (docs/sanity-test.md, PH-* and EMU-*): its test experts and leads
on staging, and their clean-up. Run by `scripts/sanity.sh phone` / `phone-done`, never alone.

    setup   two test experts (the phone's and the emulator's) get a home, a rate and leads for
            today; one urgent notice reaches the phone's expert only. Their logins go in
            .sanity-phone (this folder's root, git-ignored) for Claude to type over adb.
    done    the run's bookings deleted (so tonight's real 9 PM never sees them), the notice
            ended, both experts inactive, the bot's Slack posts about the run deleted.
"""
from __future__ import annotations

import json
import os
import random
import sys
from datetime import datetime, timedelta

from e2e_day import IST, P, ROOT, Api, Slack, notice_to, users

STATE = ROOT / ".sanity-phone"
EXPERTS = {"e2ephone": "Sanity Phone", "e2eemu": "Sanity Emulator"}
# (number, whose, type, minutes from now): the phone does 01 (whole inspection) and 02 (deny);
# the emulator 03 (offline) and 04 (reboot in the middle of a draft)
LEADS = [(1, "e2ephone", "pdi", 30), (2, "e2ephone", "used_car", 90),
         (3, "e2eemu", "used_car", 45), (4, "e2eemu", "pdi", 120)]


def admin() -> Api:
    a = Api(os.environ["E2E_VAYU"], "Admin")
    a.login(os.environ["E2E_ADMIN_USER"], os.environ["E2E_ADMIN_PASSWORD"])
    return a


def setup() -> None:
    a = admin()
    tag = "SAN" + datetime.now(IST).strftime("%m%d%H%M")
    ids = {u["username"]: u["id"] for u in users(a, "expert") if u["username"] in EXPERTS}
    for name in EXPERTS:     # sanity.sh made them (active, the password in the state file)
        a.patch(f"users/{ids[name]}", {"cities": ["gurgaon"], "home_lat": P["home1"][0],
                                       "home_lng": P["home1"][1], "travel_rate": 4})
    cars = sorted(i["key"] for i in a.get("master-lists/car_make_model/items") or [])
    # the leads' owner must be Ops: the run's own (sanity.sh made it), never a real one
    me = next(u["id"] for u in users(a, "ops") if u["username"] == "e2esanops")
    now = datetime.now(IST)
    made = []
    for n, who, itype, mins in LEADS:
        when = now + timedelta(minutes=mins)
        b = a.post("bookings", {"answers": {
            "booking_id": f"{tag}{n:02d}", "customer_name": f"Sanity Customer {n}",
            "customer_phone": f"97{random.randint(10_000_000, 99_999_999)}",
            "address": "Near Cyber Hub, Gurgaon", "inspection_date": when.date().isoformat(),
            "inspection_time": when.strftime("%H:%M"), "inspection_type": itype,
            "obd_scanning": "no", "car_make_model": next((c for c in cars if c.startswith("tata")),
                                                         cars[0] if cars else ""),
            "final_amount": 2999, "advance_amount": 500, "city": "gurgaon", "lead_owner": me,
            **({"service_history_taken": "no"} if itype == "used_car" else {})}})
        a.post(f"bookings/{b['id']}/assign", {"expert": ids[who]})
        made.append(b["id"])
        print(f"  {b['booking_id']} {itype} {when:%H:%M} → {who}")
    notice = notice_to(a, ids["e2ephone"], "gurgaon", f"{tag} sanity notice")
    state = json.loads(STATE.read_text())
    STATE.write_text(json.dumps(state | {"tag": tag, "bookings": made, "notice": notice["id"],
                                         "experts": [*ids.values(), me]}, indent=1))
    print(f"Phone run {tag}: {len(made)} leads, 1 notice. Logins in {STATE.name}.")


def done() -> None:
    a = admin()
    state = json.loads(STATE.read_text())
    for b in state.get("bookings", []):
        r = a.call("DELETE", f"bookings/{b}", ok=False)
        print(f"  booking {b}: {'deleted' if r.status_code in (204, 404) else r.status_code}")
    if state.get("notice"):
        a.call("POST", f"admin/notices/{state['notice']}/end", ok=False)
    for e in state.get("experts", []):     # and the run's Ops
        a.patch(f"users/{e}", {"is_active": False})
    if state.get("tag"):
        gone = Slack(os.environ["E2E_SLACK_TOKEN"], os.environ["E2E_SLACK_CHANNEL"])
        gone.since = f"{datetime.now(IST).timestamp() - 86400:.6f}"     # the last day's posts
        print(f"  Slack: {gone.clean_up(state['tag'])} test posts deleted")
    STATE.unlink()
    print("Phone run cleaned up; .sanity-phone removed.")


if __name__ == "__main__":
    {"setup": setup, "done": done}[sys.argv[1]]()
