# Implementation plan: Vayu ↔ Rockwell integration

Status: **plan v2, 2026-12-09 (after a review against the code). P0–P2, P3.3 (Review) and P3.4
(Review API) built and reviewed; P3.1–3.2 (Lookup + check-in Travel) built: Vayu PR #133, rockwell PR #1.
P3.5–3.8 (rockwell conveyance) built; P4 (AI summary + PDF in the thread) built 2026-12-10. The Android app with the Lookup needs a release (forced update)
before a server gets the new check-in.** What and why:
[plan-clappia-coexistence.md](plan-clappia-coexistence.md) (agreed requirements; Lookup prototype approved).
This file is the **how and in what order**.

Two repos:
- **Vayu**: this repo; PRs squash-merged by the owner, never pushed to `main`.
- **Rockwell**: `~/DevSpace/rockwell` (`git@github.com:ravi409455/rockwell.git`), Flask on gunicorn at
  `api.carcid.com`. That checkout is on `car_name_normalize` with **uncommitted work**: never touched. Rockwell work
  goes in a **separate worktree off `main`** (`~/DevSpace/rockwell-vayu`, branch `feat/vayu-bridge`).

## Facts the plan rests on (checked 2026-12-09)

| Fact | Where | Consequence |
|---|---|---|
| Vayu sends `X-Vayu-Event`, `X-Vayu-Delivery`; times out after **10 s**; retries timeouts, 429 and 5xx at 1 m, 5 m, 30 m, 2 h, 6 h, 12 h with the **same** delivery id | `integrations/webhooks.py`, `settings/base.py` | Rockwell skips a delivery id it has already handled |
| Admin's **Resend** makes a **new** delivery id | `integrations/views.py` `Resend` | Resend posts again, on purpose: it is the manual "do it again" |
| Outside local, Vayu refuses webhook URLs that are not **https** | `webhooks.py` `check_url` | **api.carcid.com has no https today** (https does not answer, http does): must be fixed before staging |
| Photo links exist only in **Custom** bodies; links expire after Admin's "link days" | `values.py`, `core/links.py` | Slack messages' photo links die after that many days (Clappia's did not) |
| The check-in integration has its own body: check-in facts + photo links | `webhooks.py` `_checkin_body` | Check-in message needs no Custom body |
| An API write to an inspection fires `inspection.updated`, never `inspection.submitted` | `bookings/submissions.py` | Rockwell's writes cannot loop back into its own handler |
| `PATCH ext/bookings/{ref}/inspection` without `row_version` writes on the current version | `integrations/ext_views.py` | No conflict-retry loop needed |
| Rockwell runs **1 gunicorn worker × 1 thread**, 30 s timeout | `gunicorn_config.py` | A slow `/analyze-pdf` blocks everything; set `threads = 4` |
| Rockwell's Clappia handler takes every bot message in #inspection_completed and stops when the message has no attachments | `slack_module/event_handler.py`, `inspection_handler.py` | Vayu messages stay plain text; a test proves the Clappia handler ignores them |
| Rockwell already has in-memory duplicate detection | `core/utils.is_duplicate_event` | Reused; no database |

## Shape

```
Vayu event ──webhook──► rockwell POST /vayu/events ──► Slack (bot)
                         token check · skip seen delivery     │
                         P2+: background thread ──► Vayu ext API (write fields, cover photo, Slack thread id)
```

Rules for every phase: config from env for new code; Bearer token checked at the door; turning a piece off =
switching its integration off in Vayu; each part reviewed (bug + standards) before its PR; rockwell tests run
locally (no CI there).

---

## P0 — Groundwork

| # | Task |
|---|---|
| 0.1 | Rockwell worktree `~/DevSpace/rockwell-vayu` off `origin/main`, branch `feat/vayu-bridge`, venv, requirements |
| 0.2 | Env for the local run: `VAYU_WEBHOOK_TOKEN`, `VAYU_SLACK_CHANNEL_INSPECTIONS` (#inspection_completed), `VAYU_SLACK_CHANNEL_ATTENDANCE` (**owner to give the channel**; the bot must be a member), `VAYU_SLACK_TAG=[Vayu TEST]`; `PORT=5050 python app.py` |
| 0.3 | Vayu branch `feat/rockwell-p1`; `scripts/local.sh up` (worker on the host reaches `127.0.0.1:5050`; local allows http) |
| 0.4 | **In parallel, needed before staging:** https for api.carcid.com (certbot on its nginx, or a proxy in front), keeping http open for Clappia's calls |

---

## P1 — Vayu posts to Slack through rockwell

**Rockwell** (2 files + 1 test):
- `vayu_bridge/routes.py`: blueprint `POST /vayu/events`, registered in `app.py`.
  - Bearer token checked with `hmac.compare_digest`; a missing or wrong token gets 401.
  - A delivery id already seen gets 200 (`is_duplicate_event`).
  - Unknown event: 200, ignored.
  - Slack failure: 502, so Vayu retries.
  - Dispatches `inspection.submitted` and `checkin.completed`.
  - Posts with the existing `slack_module.services.post_message_to_slack_channel`.
- `vayu_bridge/messages.py`: pure functions building the Clappia-style text.
  - Inspection message per type: customer, booking, time, issues, car, chassis, tyre dates, photo link, late, lead owner, pending amount, payment.
  - Check-in message: "<expert> reached for inspection for <booking>", with selfie, location, arrival and booked time.
  - Empty values are left out. Tag from `VAYU_SLACK_TAG`. Plain text only.
- `test/test_vayu_bridge.py` covers:
  - 401 on a bad token;
  - a duplicate delivery posts once;
  - an unknown event posts nothing;
  - the message text for each type;
  - Slack failure gives 502;
  - the Clappia inspection handler ignores a Vayu message.
- `gunicorn_config.py`: `threads = 4`.

**Vayu: configuration only:**
- Integrations, each with header `Authorization: Bearer …` and URL `http://127.0.0.1:5050/vayu/events`:
  - PDI, Used Car and EV inspection forms: `inspection.submitted`, Custom body with exactly the message values.
  - Check-in form: `checkin.completed`, standard body.
- Each one is checked with Preview and Test first. A value the Custom body can't give becomes one small Vayu fix
  in this phase.

**Done 2026-12-09 (local):**
- **Vayu fix:** `{{ref | label}}` sends an answer the way people read it (a choice's label, a list item's name, a person's name, a date as dd-mm-yyyy). It reuses the Excel reports' `Names.text`. Without it the body carried `audi_q5`, `manual`, and a user id `78`.
- **Check-in** also uses a **Custom body**, so the lead owner and type come out as names.
- **Integrations made locally** with the script `scratchpad/p1/make_integrations.py`. Its bodies go into the setup script before staging.
- **Checks passed:**
  - PDI, Used Car and EV each posted to #inspection_completed with the right values.
  - A check-in posted to #attendance (`C088BQ1KNNP`).
  - The same delivery sent again was skipped.
  - A wrong token gave 401, no post, and Vayu marked it failed.
  - With rockwell down, the first try failed (`connection_error`), Vayu's retry 1 minute later succeeded, and the message was posted once.
  - Unit tests: rockwell 10, Vayu designer 80 (integrations and exports 298).
- **Found on the way:** an orphaned Celery worker and beat from `~/DevSpace/vayu-round2` was taking jobs from the local 5173 stack (stopped, with owner OK).
- **Rockwell base branch:** `origin/car_name_normalize`. It contains `develop`, `conveyance` and the others; `origin/main` is an old layout from 2025-08.

**Checks (local, real channels, `[Vayu TEST]`):**
1. A PDI, a Used Car and an EV submitted → one message each, right values.
2. A check-in → a message in the attendance channel.
3. Stop rockwell, submit, start it again → Vayu's retry delivers the message once.
4. Resend → posts again, which is expected.
5. A wrong token → 401 in Vayu's delivery log.
6. No reaction from the Clappia handler.

Photo links point to localhost here, so they won't open for the team.

PR: rockwell `feat/vayu-bridge`, plus the Vayu fix PR if one was needed.

---

## P2 — Rockwell fills Vayu inspections

**Vayu (one PR):**

| # | Task |
|---|---|
| 2.1 | Inspection forms: **Report cover photo** (photo field, Expert hidden, Ops edit), which the report uses when filled; **Manufacturing Date** on Used Car, with its report row; **Slack thread** (text field for rockwell's `channel|ts`, like Clappia's `slack_thre`; **hidden from experts and Ops**, Admin view only; rockwell writes it right after its first post and replies there with the manufacturing date, the analysis and the report); access on rockwell-written fields (Car Company / Variant, Mfg date): Expert hidden, Ops edit. Setup script and seed. |
| 2.2 | `POST ext/bookings/{ref}/inspection/files/{field_key}`: upload a photo into a photo field (key scope checked; replaces that field's files). |
| 2.3 | API key "Rockwell": per-form permissions (2026-12-10): Read + Update on PDI, Used Car, EV and the Review; Read on Check-in, Booking and Users. Setup adds a form rockwell newly needs once and never gives back what an Admin removed. |

**Rockwell:**

| # | Task |
|---|---|
| 2.4 | `vayu_bridge/vayu.py`: three calls with `requests` (base URL + API key from env): read the inspection, `PATCH` answers, upload a file. |
| 2.5 | `inspection.submitted`: post the Slack message, answer 200, then do the rest in **one daemon thread per delivery**:<br>- reuse `vin_service` (manufacturing date) and `car_inspection.car_name_normalizer` (company matched to a choice option, else typed text; variant);<br>- reuse `clappia.image_services.CarPhotoProcessor` for the crop (bytes, not base64);<br>- write everything plus the Slack thread id in one `PATCH` and one upload;<br>- reply the date in the thread.<br>Each step can fail on its own. A failure posts one exception line in the thread ("press Resend in Vayu to retry"). `# ponytail:` a restart in the middle loses that job; Resend recovers it. |
| 2.6 | Tests: the right keys are written per type; one failing step doesn't stop the others; a re-run only overwrites rockwell's own fields. |

**Checks (local):**
- Within about 30 s of a submit, the fields are filled and the report rebuilds with the cover photo and the date.
- The thread has the date reply.
- An Ops edit and then a Resend: rockwell overwrites its own fields only.

---

**Built 2026-12-09 (local):**
- **Vayu, Ops-only "Additional Details":**
  - Manufacturing Date is now on every type.
  - New `report_cover_photo` (photo, max 1). The report cover shows it when filled, else the first car photo.
  - New `slack_thread`, hidden from Ops and experts.
  - The changes were hand-edited into `setup/frozen/*.json` (`freeze_forms` would wipe earlier hand edits). They reach a server through `setup_platform --force --confirm <server>`.
- **Vayu API:** new `PUT ext/bookings/{ref}/inspection/files/{key}` (the raw image as the body). It reuses Ops' `attach`: replace-when-full, the usual file check and previews, the report marked out of date.
- **Owner decision:** the expert still fills Car Company and Car Variant; rockwell overwrites them after submit.
- **Rockwell:** `vayu_bridge/vayu.py` (client) and `vayu_bridge/enrich.py`, one background thread per delivery:
  - Manufacturing Date from the VIN, left empty and noted in the thread when it can't be decoded;
  - OpenAI car name;
  - the YOLO cut-out as the cover photo;
  - the thread id saved;
  - one reply in the thread, with the manufacturing date only, or "couldn't decode" so Ops fill it in (owner, 2026-12-09: the rest shows in the report). Each step fails on its own; failures go to the log.
- **Rockwell env:** `VAYU_URL`, `VAYU_API_URL` (optional) and `VAYU_API_KEY`. Links in messages are limited to the `VAYU_URL` host and Google Maps.
- **Checked locally:** the card, the details and the fill-in reply posted; the cover photo uploaded and verified; the regenerated PDF's cover shows the cut-out.
- **Local-only snags:**
  - **macOS crash:** faiss (the help bot) and torch together segfault on macOS, so rockwell is started with torch imported first. Production is Linux and already crops there.
  - **EV not republished:** the local EV form has an open draft, so its new version wasn't published here.
- **Report rebuild (owner, 2026-12-09):** rockwell asks Vayu to rebuild the report once after its writes (`POST ext/bookings/{ref}/report`). If the booking isn't completed yet, the report is made at completion with rockwell's values already in. API photos are checked in the request, because the report prints verified photos only. Verified locally.

## P3 — Conveyance

Starts with a **Review form prototype** for approval (sectioning and design).

**Vayu (two PRs):**

| # | Task |
|---|---|
| 3.1 | **Lookup** question type, as in the approved prototype.<br>- **Server:** type, config schema, an options endpoint built for the entry's **submitter** (the current answer always listed), answer = `{entry_id, copied}`, exposed to integrations and the read API, shared rule vectors.<br>- **Web:** builder inspector, filling, and Ops edit.<br>- **Android:** bottom sheet, with an offline list from the phone's own entries. Needs an app release; check first how old apps treat an unknown field type. |
| 3.2 | Check-in "Travel" section: Coming from + Previous booking (Lookup: same submitter, same IST day, earlier, pick once). |
| 3.3 | Review redesign as approved.<br>- **Conveyance** section: km to here, from where, km back home, problem note (Ops view only); Adjustment ₹ + reason, required when ≠ 0 (Ops edit); Conveyance ₹ is a Calculation.<br>- Expert's ₹/km readable in formulas (server, web, Kotlin, shared vectors). |
| 3.4 | `GET/PATCH ext/bookings/{ref}/review`: read approval, write the conveyance fields. **Built 2026-12-09:** saved as the Review tab saves (checked, worked out again, logged); rockwell's key gets Read + Update on the Review (2026-12-10: permissions are per form, no field lists). **Open for the owner before 3.6:** rockwell's 9 PM run may change km on a Review Ops already approved (the last booking's trip home); decide whether that re-opens approval. |

**3.3 built 2026-12-09** (prototype approved; built with the form builder only, owner: the Review stays
editable as a form, today's layout, one row per Show answer):
- **Review starter** (new servers and seeds; an existing server needs a re-seed, since `conveyance`
  changes type and Vayu never reuses a key with another type):
  - Expert conduct adds Booked for / Checked in at; Google review keeps its own section.
  - **Conveyance:** From where, km to here, km back home, Problem note: "Filled by the system", Ops
    view only (greyed). ₹ per km (Calculation of the expert's rate). Adjustment ₹ (Number, minus
    allowed, starts at 0). Reason (shown and required when the adjustment isn't 0). Conveyance =
    (km to here + km back home) × ₹ per km + adjustment.
  - **Expert pay:** one Calculation per line (base, bonuses, waiting, conveyance) and the total.
  - **Approved?** is refused while an adjustment has no reason (a starter check Admin can change).
- **New formula fact** `{expert.travel_rate}` (the assigned expert's ₹ per km, Admin › Users), Review
  only; server and web, plus a shared formula vector. No Kotlin: the phone never works the Review out.
- **Limits:** a formula can't treat an empty answer as 0, so the conveyance waits for both km and the
  rate (rockwell writes 0 km plus a problem note when it can't work them out). The Problem note always
  shows (a field can't hide on its own answer). A rate changed later counts at the Review's next save.
- **Also:** every view-only or disabled input is greyed out; the Review tab locks the fields the person
  may only view. The pre-2026-12-07 Review upgrade step is removed.
- **Code review 2026-12-09** (engineering standards): the API photo is checked before it is attached
  (a non-picture is refused and never pushes out a good one), the upload moved into the media service,
  answer labels moved into `forms/labels.py` (no sideways import), fewer queries for `| label`.

**Rockwell:**

| # | Task |
|---|---|
| 3.5 | Silent calculation on each `checkin.completed`, using the existing Maps service. |
| 3.6 | 9 PM run: post the day only when all Reviews are approved; otherwise post that the day is held. |
| 3.7 | Exceptions only to Slack, plus the `@hisabvayu` command. |
| 3.8 | **Test days** (money): home mid-day, last booking, cancelled on arrival, offline check-in, missing GPS, previous booking already used, adjustment. |

**Rockwell P3 built 2026-12-09/10** (rockwell PR 1; flow in [flow-vayu-end-to-end.md](flow-vayu-end-to-end.md)):
- **Reuse, not a rewrite:** Vayu check-ins run through Clappia's own pipeline (`process_expert_day`: the same
  checks, km maths and Maps service). Only fetch and write differ (`vayu_bridge/conveyance.py`): the day from
  `ext/forms/{check-in}/submissions`, home and ₹/km from `ext/users`, km to each booking's Review.
- **Each check-in** works the expert's whole day out again. The newest check-in is the day's last at once (gets
  the trip home, which moves to the next check-in). A problem posts one line in the conveyance channel (once:
  the Review's Problem note remembers it) and goes into the Problem note. Missing GPS: 0 km plus a note.
- **9 PM** (`python -m vayu_bridge.eod`): every rule once more; the day's summary when every Review is approved,
  else one "Reviews to approve" message per lead owner, bookings grouped by expert. A held day posts only with `@hisabvayu <name> <DD-MM-YYYY>`.
- **Found by the test days:** Clappia's "lead closed" rule passes for Vayu (approving the Review is that gate);
  two overlapping runs no longer get 409 on the Review (a write without `row_version` takes the latest, locked).
- **Real run** on local Vayu with real Maps into a test channel: all 7 days as expected.
- **Homes and rates:** copied once from Clappia's Expert Master into `staff.csv`; setup fills them where none is set.

---

## P4 — Then

- **AI summary + PDF — built 2026-12-10** (owner's design and sample thread approved that day):
  - Trigger: `inspection.submitted` only. Its body carries `inspection_text` (`{{result.text}}`: the
    whole inspection as the report reads it, only what Ops may see and the rules show, no files) next
    to `any_issues` (the expert's "Any issues found in the car?": what Clappia's flow sent as the
    comments, found 2026-12-10 from a real thread). No second read; no `pdf.ready` handler.
  - Rockwell, one run in order: manufacturing date, car name, cover → save to Vayu → date reply →
    the same OpenAI prompts as Clappia's PDF (pdf_analyzer `prompts.json`; saved prompt ids are gone
    at OpenAI) on the text, with rockwell's answers swapped in once Vayu has them → summary, then
    "Expert Comments: …" (no comments: no AI call) → `POST ext/bookings/{ref}/report` → the PDF
    **as Vayu made it, never trimmed** (PDI/EV, approval note), last. Used Car: made, not posted.
  - The report call waits up to 60 s (two callers at most; more get "making" at once), never asks
    twice for one render, says `REPORT_FAILED` at once. Rockwell asks again every 20 s (60 s while the
    files still arrive) for up to 30 min; past that, or failed, one "PDF could not be posted" line in
    the thread tells Ops to send it from Vayu.
  - Checked: side by side on 5 bookings (old PDF text vs new text: same findings, AI reads ~9k
    characters instead of ~21k); the day test checks the thread order on every booking.
  - Not done: Resend runs everything again (a second card, summary and PDF); the report link is
    given to any key with the inspection form in scope (rockwell's own key).
- Rollout:
  - Vayu integrations and the Rockwell API key go into the setup script (URL and token from env), so staging and production match. Integrations aren't promoted between them. **Built** (`setup/rockwell.py`; `ROCKWELL_URL` / `ROCKWELL_TOKEN`).
  - Rockwell deploys with its env (needs P0.4 https).
  - Staging first, then production and the first expert batch.
- Decide the "link days" setting, given that Slack keeps photo links forever.

## Decided

- Local tests post to the **real** #inspection_completed and attendance channels, tagged **`[Vayu TEST]`**
  (owner, 2026-12-09); production uses `[Vayu]`.
- Order re-cut after review (owner, 2026-12-09): rockwell filling inspections comes before the conveyance forms.

## Left out on purpose (add only if needed)

| Left out | Add when |
|---|---|
| A rockwell database for deliveries, threads and jobs | Rockwell runs more than one process, or lost jobs show up in practice |
| A job queue with backoff | Resend proves too manual |
| An "actor" on Vayu events | Rockwell starts listening to `inspection.updated` |
| A conflict-retry loop on writes | A real 409 appears |
