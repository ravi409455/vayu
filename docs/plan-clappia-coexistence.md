# Plan: Clappia and Vayu side by side (3–4 months) — workflows and integrations

Status: **agreed 2026-12-09 (grill-me); being built: see [plan-rockwell-integration.md](plan-rockwell-integration.md).** Sources read: rockwell repo (`~/DevSpace/rockwell`),
n8n workflow "CID Ops Unclosed Processor", and every Clappia app's Workflows tab (read-only, writes blocked).

## 1. What runs today (Clappia)

| Clappia app | On new entry | On edit |
|---|---|---|
| New Car 3.0 (PDI) `NEW680932` | Slack #inspection_completed: car, chassis, photo link, payment, Submission ID | `POST api.carcid.com/analyze-pdf` (`new_car`) |
| Used Car 3.0 `USE765994` | same Slack message (+ reg no, km, fuel); "wait 60 s" step is off | `/analyze-pdf` (`used_car`) |
| EV 3.0 `EVR323132` | same Slack message; an empty REST step (no URL) | `/analyze-pdf` (`ev_car`) |
| CID-Ops 3.0 `CID572852` (check-in) | Slack "X reached for inspection for AA123" + `GET /conveyance/calculate?expert_id&date` | ngrok conveyance call, **off** |
| Experts Master `AZB221170` | `POST /expert-master/sync` | same |
| Service History `SER179552` | brand → vendor 1 (Santosh: Honda, Jaguar, Jeep, Nissan, Renault, Maruti, Hyundai, BMW, Tata, VW) or vendor 2 (Vishwajeet: others) → 2 Slack posts | – |
| BookingCreation 3.0, Ops Team Master | – | – |

Not read: Expense Manager, Leave Grant, Raise Support Ticket, Old Apps (HR, out of scope).

**Inspection chain:** expert submits → Clappia posts to Slack → rockwell reads the bot message (regex) →
VIN → manufacturing date, OpenAI → car company + variant, YOLO crop → `top_page_p`, PDI/EV default ratings →
**edits the Clappia entry** (+ `slack_thre`) and replies the date in the thread → that edit fires
`/analyze-pdf` → OpenAI summary + cleaned expert comments in the thread; PDI/EV also get the trimmed PDF
(`<BookingID>PDI.pdf`, "do not share without approval").

**Conveyance:** CID-Ops check-in → `/conveyance/calculate` → rockwell reads Experts Master + that expert's
CID-Ops entries for the day (Clappia v4 `getSubmissions`), Google Maps road km, writes 9 fields back into
CID-Ops, Slack #conveyance (interim / errors / EOD); 7 PM EOD cron; `@hisabkaro <id> today|yesterday|DD-MM-YYYY`;
weekly Excel from CID-Ops.

**Unclosed:** n8n, 10 AM daily + webhook + form: CID-Ops entries with empty `booking_am` → #operations.

**Service History sale:** Razorpay `payment.captured` → Slack #order_service_history + Clappia Service
History entry (→ vendor flow above) + Superfone contact.

Rockwell parts that do not touch Clappia stay as they are (lead crawler, pbig, Slack reminders, calling
report, help bot, payslips).

## 2. Agreed for the overlap

**Split:** by expert. An expert works in one system at a time; one expert's day never mixes both.
Ops create and assign bookings by hand in the expert's system (no sync code).

**Where the logic lives:** rockwell, with a Vayu adapter: Vayu webhooks → new rockwell endpoints →
rockwell writes back through the Vayu API. Clappia paths in rockwell stay unchanged.

### 2.1 Inspection finished (Vayu)
1. `inspection.submitted` (first per booking) → rockwell posts the Slack message with its **bot** (so it
   gets the thread) to the **same channel**, same lines as Clappia, with a **"Vayu" tag**.
2. Rockwell writes back into the inspection:
   - **Manufacturing date** from the VIN (PDI, EV **and Used Car**: add the field to Used Car).
   - **Car Company** (option if one matches, typed text otherwise) + **Car Variant**: always cleaned and written.
   - **Cropped car photo** into a new **"Report cover photo"** field; the report uses it when filled,
     else the expert's first Pictures photo. Expert's photo untouched.
   - **No** PDI/EV default ratings (Vayu scores itself).
   - All rockwell-written fields: **hidden from experts, Ops can edit** (form-builder field access).
3. In the same run, after that write-back: AI summary + cleaned expert comments in the thread (from
   Vayu's text of the inspection, same prompts as Clappia), then Vayu's PDF **as it is** for **PDI and
   EV only**, with the approval note (owner, 2026-12-10: sample approved). Later rebuilds are not posted.

### 2.2 Check-in (Vayu)
- `checkin.completed` → rockwell posts "X reached for inspection" to the same Slack channel, tagged (changed
  2026-12-09: all Vayu Slack messages go through rockwell's `vayu_bridge`). Build order:
  [plan-rockwell-integration.md](plan-rockwell-integration.md).
- New check-in questions: **"Coming from: Home / Previous booking"**; if Previous booking → a **lookup** of
  the previous booking showing Booking ID, customer name, address, time.

### 2.3 New generic form-builder field: Lookup
Prototype **approved by the owner 2026-12-09**: https://claude.ai/artifact/7o2gVUPgdd9tCteZFB6bjE (Admin builder, expert phone, Ops web).

Like Clappia "Get data from other apps", in Vayu's form builder for any form:
- Source: any form, including the same form; submitted entries only.
- Admin picks search/label fields and the **fields copied in** (copied at pick time, shown read-only).
- Filter rows: source field compared with *the person who submitted this entry* (not whoever is editing,
  so Ops editing later see the expert's list), *same day as this entry*, *earlier than this entry*, a fixed
  value, or a field of this form. Switch: **each source entry can be picked only once** (the current
  answer always stays listed).
- Expert picks from the **filtered list** (no free typing).
- Offline: list built from the phone's own data.
- **Vayu only limits the list; no flags, no special buttons.** Rockwell validates the day when it works
  out conveyance (e.g. two offline check-ins picked the same booking) → Problem note + Slack exception.
  Ops fix it with the section's normal **Edit** (same picker), then run the Vayu Slack command.
- Check-in setup: same person as this check-in, today (IST), earlier than this one, not already used.

### 2.4 Conveyance (Vayu experts) — money, correctness first
- Points: **check-in GPS** of each booking; Home = expert's home lat/lng in the Vayu user profile.
- Per booking: **km to here** (from Home or the previous booking's check-in), **km back home** = 0 except
  the **last booking** (latest check-in of the day, final after **9 PM**) or a booking whose **next check-in
  says "from Home"**.
- Example (₹4/km): B1 Home 10 km, back 0 → ₹40; B2 from B1 6 km, back 8 (B3 from Home) → ₹56;
  B3 Home 12 km, last, back 15 → ₹108; day ₹204.
- New Review section **"Conveyance"**: km to here, from where, km back home, problem note (written by
  rockwell; **Expert hidden, Ops view-only**), **Adjustment ₹** (can be minus) + **reason, required when ≠ 0**
  (Ops edit). **Conveyance ₹ = Calculation formula** (km to here + km back home) × expert's ₹/km + adjustment;
  the total inspection fee formula uses it.
- Rockwell calculates **silently on each check-in** (`checkin.completed`) and again at **9 PM**; every run
  **overwrites** the km fields.
- Slack: no routine messages during the day; **exceptions only, at once** (missing GPS, broken
  previous-booking pick, Maps failure) so Ops fix the data.
- 9 PM: per expert, if **every** booking of the day has its Review **Approved** → summary (total km, ₹ per
  booking, adjustments with reasons); otherwise **hold the whole day** and post "waiting for review:
  AA30012, …". A held day is posted only by the Vayu command.
- Separate Slack command for Vayu experts (suggested `@hisabvayu <login> today|yesterday|DD-MM-YYYY`):
  recalculates and posts the summary to share with the expert.
- Correctness proof: **automated test days** (home mid-day, last booking, cancelled on arrival, offline
  check-in, missing GPS, wrong/used previous booking, adjustment) must pass before go-live. No shadow run.
- Rounding (default, from Clappia): each leg's km rounded **up** to a whole km. Change here if wanted.

### 2.5 Other
- Unclosed bookings: **no n8n for Vayu**; Review not Approved = "pending review".
- Weekly payment sheet: **Vayu Reports / Payouts**; rockwell's Excel stays Clappia-only.
- Experts Master sync: not needed for Vayu experts (home + rate live on the Vayu user).
- Service History: **stays in Clappia** for now.
- Security: **only new parts** secured — Vayu → rockwell calls carry a token header; the Vayu API key lives
  in rockwell's env. Accepted risk: rockwell's existing secrets in code, open endpoints and plain-http
  Clappia calls stay as they are for now.
- Clappia itself is not changed.

## 3. Build list

**Vayu**
1. Lookup field type (web designer, web + Android filling, offline rule checks, server validation).
2. Check-in: "Coming from" + Previous booking lookup.
3. Inspection forms: "Report cover photo" field (+ report uses it); Manufacturing Date on Used Car;
   access hidden-for-expert / Ops-edit on rockwell-written fields.
4. Review: "Conveyance" section; Conveyance becomes a Calculation; formulas can read the **assigned
   expert's ₹/km**.
5. Ext API: upload a photo into a field; write Review answers; read Review approval status.
6. Setup/seed: webhooks (inspection.submitted, checkin.completed → rockwell; checkin.completed →
   Slack), "Vayu" tag in bodies.

**Rockwell**
1. Vayu endpoints (token-checked, idempotent by `X-Vayu-Delivery`, ignore changes caused by its own writes).
2. Inspection pipeline for Vayu (bot post, VIN, car name, crop, write-back, summary from Vayu's text + PDF upload).
3. Conveyance for Vayu (read API, per-check-in silent calc, 9 PM run, hold rule, exceptions, Vayu command).
4. Test days for conveyance.

## 4. To check later (not decided here)
- The report's "Car" row prints the **booking's** car + variant, not the inspection's Car Company.
