# Vayu: the end-to-end flow (final)

Agreed with the owner on 2026-12-09; updated 2026-12-10 after the conveyance test days and review. This is how a
booking runs in Vayu once all planned changes are built (rockwell integration phases 1–4:
[plan-rockwell-integration.md](plan-rockwell-integration.md); requirements:
[plan-clappia-coexistence.md](plan-clappia-coexistence.md)). Clappia is left out on purpose.

## 0. Before day one (Admin, once)
- Every expert has a **home location** and **₹ per km** in Vayu. For today's experts they are copied once from
  Clappia's Expert Master (read only) into `staff.csv`, and setup fills them in. New experts later: Admin ›
  Users.
- An expert without a home location gets no conveyance: Slack says so at every check-in and at 9 PM. Their
  Review's conveyance and total fee stay **blank on purpose** until Admin sets the home (owner, 2026-12-10).

## 1. Booking (Ops)
- A lead comes in by call, the website or a payment.
- Ops create the booking: customer, car, address, time, type (PDI, Used Car or EV).
- Ops assign an expert.

## 2. Expert gets the lead (phone)
- The lead shows in the Vayu app: customer, address, time, call button.

## 3. Check-in at the customer
- The expert takes a selfie with the number plate; the location and time are saved.
- The expert answers "Coming from: Home or a previous booking?". For a previous booking, they pick it from a
  list of their own earlier check-ins today (the Lookup field).
  - No signal: the phone keeps the check-in and sends it only after the one it picked has been sent.
- Slack #attendance gets **one card, no thread**:
  - who reached, and the booking;
  - booked vs arrived time;
  - on time or late (with the reason);
  - lead owner;
  - links: Location · Selfie · Open in Vayu.
- Rockwell works out the expert's whole day again, straight away:
  - km to here for every booking of the day;
  - **the newest check-in counts as the day's last**: it gets the trip home. When the next check-in comes in, the
    trip home moves to that one and the earlier booking's goes back to 0;
  - the km go into each booking's Review (also on a Review Ops already approved: approved is just another field);
  - **a problem** (wrong previous booking, home again under 3 hours after the last booking, no location) goes to
    the conveyance channel at once, one line per problem, posted once, and into that Review's Problem note.
- A booking cancelled on arrival still counts: the expert travelled.

## 4. Inspection
- The expert taps Start and fills the form: checks, photos, videos, chassis scan.
- Vayu flags "too quick" if it finished faster than the minimum time.

## 5. Wrap-up
- Payment (amount, mode, screenshot), Google review, car perfume, then Submit.

## 6. Slack: inspection done
- Vayu sends it once the inspection's photos are checked, at most 5 minutes after Submit (as the check-in does):
  an offline phone sends them all at Submit, and the card's car photo and the report cover need them.
- #inspection_completed gets one card:
  - the booking;
  - customer · car · expert;
  - flags: too quick, late, defects, paid or pending, rating;
  - links: Car photo · Open in Vayu.
- The details go in that card's thread, one `Label: value` per line.
- Rockwell saves this thread at once in the inspection's **Slack thread** field (Admin can see it, nobody can
  change it; experts and Ops don't see it). Every later post for this booking goes there.

## 7. Rockwell fills the inspection (automatic)
- Manufacturing date from the chassis number (printed on PDI and EV reports; not on Used Car reports).
- The cleaned car company and variant.
- A cropped car photo for the report cover.
- It replies with the manufacturing date in the saved thread.

## 8. AI summary, then the report (automatic, same run)
- Rockwell writes the AI summary from Vayu's text of the inspection (sent with the "submitted"
  message; the same prompts as Clappia's), with its own date and car name in it, and posts it in the
  thread, then "Expert Comments: …".
- Vayu builds the PDF again with rockwell's changes. Rockwell posts it **last, exactly as Vayu made
  it** (never trimmed), for **PDI and EV only**, with "This report should not be shared without an
  approval" (owner, 2026-12-10). A Used Car thread gets the summary but no PDF.
- Files still coming in: rockwell waits (up to 30 minutes). No PDF by then, or Vayu could not make
  it: one line in the thread tells Ops to send the PDF from Vayu.

## 9. Ops check the analysis (in the Slack thread)
- Ops read the AI summary in the thread and look for problems in what the expert entered.
- **No problems:**
  - PDI and EV: nothing to do. The thread already has the final PDF.
  - Used Car: Ops download the PDF from the booking's Report tab in Vayu.
- **Problems found:**
  - Ops open the booking in Vayu → Inspection tab.
  - They fix the data: change answers on checkpoints, replace photos.
  - They regenerate the PDF and download it.
  - They upload it to the Slack thread by hand, so the thread holds the final report.

## 10. Ops review
- Ops open the booking's Review tab and check: T-shirt, on time, payment, report quality.
- **Conveyance**, filled by the system (Ops can't change it): From where, km to here, km back home, Problem note.
- Ops add an **adjustment** (toll, parking) if needed; a reason is required when it isn't 0. The conveyance ₹
  shows after Ops' first save: (km to here + km back home) × the expert's ₹ per km + adjustment.
- **What happened?** Completed, Cancelled on arrival, Cancelled after waiting, **No pay** (e.g. the customer was
  refunded for a poor inspection: everything ₹0, an adjustment too) or **Conveyance only** (no fee, the travel
  is paid). The last two need "Why no fee?" before approval (owner + Ops, 2026-12-10).
- Ops fix anything wrong, for example the previous booking, then Approve.
- **One booking pays one expert:** a booking handed to another expert after a check-in pays only the expert who
  has it now; the first expert's day leaves it out (her next trip counts from her stop before it, or home). To
  pay both, Ops copy the booking and give each expert their own (Ops practice, 2026-12-10).
- The last booking's trip home may still move after approval (step 3); the 9 PM post shows the final numbers.

## 11. Report to the customer
- Ops send the final PDF to the customer **over WhatsApp, by hand**: from the Slack thread (PDI, EV, or any
  report Ops re-uploaded), or from Vayu (Used Car).
- The QR code on the report opens Vayu's check page, which proves the report is real.

## 12. End of day (9 PM)
- Rockwell works each expert's day out once more with every rule, then, in the conveyance channel:
  - **every Review approved:** the day's summary: each booking's km and ₹, adjustments with their reasons, the
    day's total;
  - **any Review not approved:** one "Reviews to approve" message per lead owner (2026-12-10): the count in the
    title, each booking (linked to Vayu · customer · type) grouped by expert, the owner's name as plain text,
    and an amber bar with the `@hisabvayu` step. Bookings with no lead owner, or whose lead owner Vayu did not
    give, get their own message (and a tech alert). Nothing posts it later by itself: once Ops approve them, they type `@hisabvayu <expert name> <DD-MM-YYYY>` and the summary posts.
- Every run (each check-in, 9 PM, `@hisabvayu`) works the km out again with today's ₹ per km and homes, approved
  Reviews too: the latest run wins. `@hisabvayu` takes today or yesterday from anyone; an older date only from the
  Admins listed in rockwell (`VAYU_ADMIN_SLACK_USERS`), so paid days stay as paid (owner, 2026-12-10).
- A km rockwell couldn't save in Vayu: one line in the conveyance channel and an alert in #vayu-alerts.
- A check-in that arrives after 9 PM (late job, offline phone) becomes the last one when it arrives.

## 13. Expert pay
- Each booking's fee is worked out in Vayu: base + bonuses + waiting + conveyance pay (the conveyance with its
  adjustment; ₹0 on No pay).
- Vayu's Excel reports make the weekly payment sheet.

**Checked end to end by the day test:** `scripts/e2e-day.sh` plays one whole day (Admin, 2 Ops, 5 experts,
13 bookings) through every step above with real Maps, rockwell and Slack (#testvayu), about 3 minutes.

Accepted risks and items for later (Slack signature check, Maps key, homes in git, where the 9 PM job runs) are
in the go-live checklist at the top of [deploy-setup-log.md](deploy-setup-log.md).

Before each release the sanity test ([sanity-test.md](sanity-test.md), PR #155) runs the day test with its edge cases, a look sheet and a phone checklist on staging.
