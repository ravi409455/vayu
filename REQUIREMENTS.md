# Vayu — Car CID Inspection Platform: v1 Requirements

Decided across three grill sessions plus a spec review on 2026-11-22. This is a brand-new system: nothing is migrated from Clappia.
Reference report: `SA37926PDI.pdf` (PDI, 35 pp). Clappia (garuda) was reviewed read-only as a domain reference.

**Guiding principle:** the system **records data through admin-designed forms**. Ops apply the business judgement, and external systems compute things (distance) and write back through the API. Keep auto-calculation to a minimum. The only automatic logic is listed in §5.4; Admin's own **Calculation** questions are one of them (owner, 2026-12-02: e.g. an expert's fee from Ops' review answers).

---

## 1. Scope, scale, timeline
- **v1:** Booking → Expert check-in/ops → Inspection (PDI / Used Car / EV, and more later as forms) → PDF → webhooks.
- **Out of scope:** Service History, Expense Manager, Leave, customer messaging (Ops send reports manually), payout computation, calendar/scheduling, Hindi, data migration.
- **Users:** ~200 (≈150 experts, 40 ops, 10 admins). Design load is ≈500 inspections/month. Each inspection has 60–150 photos and 3–10 videos.
- **Timeline:** target was 3 months with full scope; **plan.md estimates ~21 weeks (range 18–22)**. Decide before plan Phase 10 between accepting ~21 weeks, a web-only launch at ~week 16, or cutting scope. Big-bang launch, with Clappia kept as a fallback for 2–4 weeks and any switch-back handled manually by Ops. **Changed (owner, 2026-12-09):** Clappia and Vayu run side by side for 3–4 months, split by expert; rockwell serves both (docs/plan-clappia-coexistence.md).
- **v1.1:** form-version diff and rollback, polished PDF designer UX. (Ops screens on Android were built in v1.)

## 2. Roles, users, security
- **Three roles:** Expert, Ops, Admin. No custom roles and no per-user exceptions: one role per user.
- **Permissions are configurable per role.** The Admin edits what Expert and Ops may do in a role-by-permission matrix (web, Admin only; audited). The **Admin role is locked to full access** (so nobody can lock everyone out), and `roles.manage` can't be granted to another role. **Admin-only, never grantable:** integrations, API keys, and editing forms, PDF templates and master lists.
  - **One permission per action** (~35), e.g. `bookings.delete`, `submissions.edit`, `forms.publish`, `pdf_templates.edit`, `ratings.override`. Permissions on bookings, submissions and reports are **scoped**: `own` (assigned to me) or `all`.
  - Only an Admin can create, change, reset or sign out an Admin user, whatever other permissions someone holds (no privilege escalation).
  - This is separate from **field-level access** (hidden/view/edit per role per stage, set in the form builder).
  - **Defaults.** Expert: own bookings/submissions, fill own inspections (payment answers are ordinary wrap-up form fields, §5.2). **Ops: daily operations only**: create/edit/assign/reschedule/cancel bookings, view and edit submission data and media, override ratings and Key Checks, regenerate/view reports, dashboards, force-release; read-only view of forms and library. **Ops cannot** change any template (forms, library, PDF templates, master lists), cannot delete bookings or submissions, cannot sign users out of their devices (an Admin may grant it), and cannot manage users, integrations, API keys or permissions. Admin: everything.
- **Users have:** name, email (stored, not used for sending), username, password, role, user ID, active/inactive (deactivate, never delete). Experts also have a home location, a travel rate (₹ per km) and cities, seen only with "See expert home and travel rate" (Admin; grantable) and changed only by an Admin. Ops and Admin users have none of these: the form never asks, and values sent for them are ignored (beta, 2026-12-07).
- **Surfaces:** Android (expert and Ops screens) and web (all roles). Form builder, PDF designer, master lists, users, integrations and API keys are **web-only**.
- **Field access:** per role **per stage** (hidden / view / edit), set in the form builder. A question someone may only view is shown greyed out and can't be typed in (owner, 2026-12-09).
- **Experts see only bookings assigned to them** (exception: their own unfinished drafts, see §6). They see the customer phone with tap-to-call.
- **Security:** every failed sign-in gets the same message; five wrong tries lock **that username from that address** for 15 minutes (not the whole account, not the whole address: many phones share one mobile-network IP); a role change signs the app out; a web sign-in posted from another site is refused; forced password change on first login or after an admin reset. Web sessions expire; Android sessions persist for offline work.
- **One active device per expert.** Logging in on a new phone signs out the old one after the old phone's data syncs. A phone that signed out still holding unsent work keeps blocking another phone; the same install of the app may sign back in and send it (`docs/plan-media-backup.md`). Expert files also get a backup copy in the phone's `Documents/Vayu` folder that survives an uninstall (owner-approved place customer data lives, 2026-11-26). **An Admin can force "sign out all devices"** (with a data-loss warning) for lost or broken phones; Ops only if an Admin grants it.
- **Config audit log:** who published, promoted or changed a form version or PDF template, master lists, webhooks, API keys, users or roles.
- **Privacy/DPDP:** legal review happens outside this project; nothing extra is built in v1.

## 3. Booking model
- **1 booking = 1 car.** Customer details are plain fields on the booking.
- **Two IDs:**
  - **Booking ID**: entered by Ops as free text; **unique, case-insensitive, trimmed**; editable by Ops/Admin; used by humans and experts.
  - **Internal ID**: system UUID, never changes. **Primary key for the API and integrations.** Webhooks carry both IDs, and a Booking ID edit fires `booking.updated` with old → new.
- **System stage** (fixed, drives the app): `Draft → Assigned → In progress → Submitted → Completed` or `Cancelled`.
- **Ops status:** an admin-defined dropdown, set freely by Ops.
- Only Ops/Admin can create, edit, reschedule, cancel or assign. Experts are assigned by user ID; any booking can go to any expert.
  - **Reschedule** keeps a history of old slots (who and why).
  - **Cancel** requires a reason from a master list ("On arrival" is one of them).
  - **Reassign** is blocked once the server knows the expert has started, unless **Ops/Admin force-release** the job (with a warning that the unsynced draft will be lost; if that draft turns up later it's flagged as a conflict).
- **Accept or Deny** (owner, 2026-12-11; docs/plan-booking-acknowledgement.md): every lead that lands on an expert (Ops assign, a booking made with an expert, the API) and every new date or time before check-in asks him to **Accept** or **Deny**. He sees the whole lead (Call, Directions work); **check-in is locked until he accepts**. **Deny needs a reason**: typed, or a voice note up to 60 s (kept 90 days). A deny sends the booking back to **Unassigned** and Ops get a problem notice they can't mute ("<expert> denied · <booking>" with the reason); Ops may assign it back to him, and he must accept again. **No Deny after Accept** (he calls Ops). Only he answers; Ops never answer for him. Offline: Accept and Deny wait in the phone's outbox (the Accept before the check-in). One reminder to him 1 h before the slot if he hasn't answered; Ops get no "no answer" alert. Ops see "Waiting for answer · 25 min" / "Accepted 10:05" on assigned bookings; the deny note (reason, play voice) shows on the Unassigned booking until the next assign. A deny's reason and voice are for Ops and Admin only, never another expert. Every accept and deny is kept (who, when asked, when answered, which slot, whether reminded).
- **Delete:** **Admin only** (web). Permanent; there is no trash.
- **Inspection type** can change **only before Start**. If the expert started offline and Ops changed the type meanwhile, the **expert's started type wins** on sync and Ops get a "type change rejected" alert.
- **Locked system fields** (admin can relabel, never remove):
  - Customer name, customer phone, city, lead owner, car make/model, address, inspection date/time: in the Booking form.
  - Search, tap-to-call, filters and dashboards use these.
  - The **chassis number is not one** (owner, 2026-12-08): an ordinary inspection question like any other, which a form may have or not. The seeded forms ask it (with the scan button); a report shows it only where its form asks it, empty when not answered; search never looks at it.
- **Master lists (admin-managed):** City, Car make/model, Cancel/reschedule reasons, Ops status, plus any custom list. Lead owner = **user picker** (Ops users).
- **Address:** text only. No geocoding or distance check.
- **Payout, conveyance, bonuses, distance:** plain fields filled by Ops or by external systems through the API.

## 4. Form engine (one engine, four form kinds)
- **Form kinds:** **Booking form**, **Ops/Check-in form**, **Inspection forms** (one per type), and **forms filled on their own** (§5.7, no booking), all built in one web builder (the Admin menu calls it **Form builder**; "Forms" is the word Ops see).
- **Answer colours** (owner, 2026-12-08; form buttons on web and phone, and the PDF): a chosen answer is light blue; amber for a minor problem, red for a worse one; **green only when Admin marks the option Green** (Door "OK" green, Fuel "Petrol" blue).
- **Hierarchy:** Form → Version → **Page** (one wizard step) → **Section** → **Field**. Order and visibility are controlled at every level.
- **Shared library** of sections and fields. When adding an item, the admin chooses: reuse from library, create in library, or create form-local.
  - Library items are **linked**: an edit lands in each form's draft ("update available") and goes live on that form's publish.
  - **A library item in use can't be deleted, only archived** (hidden from the picker; existing uses keep it).
- **Authoring and versioning:**
  - **Forms are built and tested on the staging server**, then **"Promote to production"**. Promotion carries the form version, linked library items, referenced master lists (matched by key) and the PDF template.
  - Production keeps draft → **PDF preview** → publish. No test mode in production.
  - An inspection's version is **frozen at Start**. Jobs not yet started move to the latest version on sync.
  - The expert never chooses a version: the phone pins the **latest published** version when the lead is started (offline too) and sends it with the start. The server keeps it if it really was the latest published version at the phone's start time (10-minute clock allowance; a start time before the booking existed counts from the booking), even if the Admin published a newer one before the start arrived (Ops alerted); an older one is refused and Ops are alerted. The phone keeps every form version its open drafts use (sync sends them again when missing).
  - v1.1: change diff vs live, one-click rollback.
- **Field settings:**
  - Stable machine key: **never editable**, unique within its form and in the library.
  - Form label, **helper text** shown to whoever fills the field, input type.
  - Options for choice fields, each with **defect flag + severity (Minor/Major/Critical)**, set by the admin.
  - Required, **required-if**, min/max, **regex pattern**, **cross-field checks**.
  - Media count min/max; role and stage access.
- **Input types:**
  - Choice: single/multi choice, yes/no, **master-list dropdown**, **user picker**. A multi-choice answer can be marked **"Only this"** (clears the other answers, owner 2026-12-08): picking it un-ticks the rest and picking another un-ticks it, like "Ok" next to the damages; several answers may each be "Only this"; the server refuses a mix (`ONLY_ALONE`). The seeded inspection forms mark every Ok, Not Applicable, Not Able to Check and Not Available this way, and both answers of EV insurance.
  - Text and numbers: short/long text, number (unit, min/max), currency, phone.
  - Date and place: date, time, datetime, GPS location.
  - Media: photo(s), video(s), file (photo or PDF ≤20 MB), signature.
  - **System-filled** (derived Key Checks, suggested ratings): read-only, and Ops can override.
  - **Show answer:** shows another form's answer (any kind, photos and videos too) read-only inside this form.
  - **Calculation:** an Excel-style formula Admin writes over other answers (this form, the booking, check-in, wrap-up). Shown read-only, worked out live on web and phone and again by the server, which keeps its own value. Admin may let Ops type over it (`docs/plan-review-and-calculation.md`).
  - **Lookup** (owner, 2026-12-09; `docs/plan-lookup-field.md`): picks an entry already submitted in any form (this one too; not the Review) from a list, and copies chosen answers from it at the pick, shown read-only and never changed after; a photo question copies its photos' ids at the pick (they stay the picked booking's photos, under its rules; no new files). Admin picks what a row shows and what is copied, and which entries are listed: submitted by the same person as this entry, on its day, earlier than it, an answer equal to a value or to one of this form's answers, and each entry picked only once. Nothing can be typed. The expert's phone builds the list from its own leads, offline; on the web the expert's check-in asks the server for the same list by booking, from their own entries only and never with an answer hidden from experts (owner, 2026-12-11); Ops changing an inspection pick from the same list on the web. The server checks every pick against the rules (not "only once": two offline check-ins may pick the same booking; rockwell checks the day).
  - No repeating blocks.
- **Conditions:** show/hide and required-if, based on **any field of the same booking, across forms** (e.g. a checklist rule reads fuel type from the Booking form).
- No built-in expert notes, photo annotation or damage diagram.

## 5. Inspection flow (expert, Android)
### 5.1 App basics
- Kotlin / Jetpack Compose, **Android 11+**, English, distributed as an **APK download link** with an in-app self-update.
- **Forced minimum app version:** an outdated app can't start new jobs but can finish a job already in progress, including one started offline before its version became too old (accepted; Ops alerted). Work on a form the Admin switched off after the start is accepted too (Ops alerted).
- **Visible push notifications** (Firebase) for: new job assigned (Accept · Deny), time changed (Accept · Deny again), cancelled / reassigned away, force-released by Ops, booking details changed (with field and option labels; never a field the booking form hides from experts, and no customer name when that is hidden). Ops' review (ratings, Key Checks, cleared alerts) is never shown to experts. The check-in answers are kept from Start, so Ops see the arrival selfie and GPS of a running job. Each push also triggers an immediate sync. Pull-to-refresh is also available.
- **My Jobs** list → **booking summary confirmation** → Start.
- **Check-in** on Start:
  - GPS and **server-corrected time** captured automatically (no distance check).
  - Source location and travel details.
  - Selfie / arrival photo.
- **Linear wizard** (Next/Back + page jump list). Every field starts **blank** and is answered one by one. A final review screen lists the gaps, and submit is blocked until all required fields are filled.
- Last wizard steps: **Payment → Google review → Submit** (one submit).

### 5.2 Payment
**Changed 2026-11-24 (owner): payment is ordinary wrap-up form fields**, built by Admin in the form
builder like any other field; there are no payment-specific screens, models or permissions ("they are
forms at the end of the day; the app keeps its generic nature").
- New wrap-up forms start with Taking payment?, mode, amount and screenshot as **ordinary** fields
  (not locked); Admin changes them freely: e.g. up to 2 payments, Paid now / Pay later, transaction
  ID, the payment QR (an image field), an Ops-only "Verified / Mismatch" choice and note.
- Who fills or sees each payment field, and whether it is in the report, is set on the field (field
  access by role and stage; the report designer).
- Pay later: Ops fill the payment in the wrap-up answers when it arrives (normal answer editing).
- No Needs-you item for payments; the expert is not told about a mismatch.
- To find payments: Bookings **filter by an answer** (generic, web and Android): pick any choice or
  yes/no field the person may see and a value, or "not filled".

### 5.3 Media
- Photo/video fields: the expert taps the camera repeatedly up to the configured count (a field without its own maximum takes **1 file**). Camera and gallery are both allowed.
- **In-app camera photos get a burned-in stamp** (booking ID, expert, server time, GPS, or **"GPS unavailable"**). Gallery photos aren't stamped. The source is tagged internally and never shown in the PDF.
- Stored as sent, plus a preview copy and, for an iPhone **HEIC** photo or one larger than 2048 px, a **separate JPEG copy** (≤ 2048 px) used for previews and the PDF. Videos are clips of up to 60 s at 720p, compressed on the phone. The server checks each video really is an MP4 / MOV file. A failed upload, or one left unfinished longer than the stuck-upload limit (6 h), does not use up a place on its field.
- Expert can **delete/retake** and review full-screen before submit.
- **Upload as you go** on any network: background, resumable, chunked, checksum-verified, **sent directly from the phone to R2** via pre-signed URLs (never through the API server).
- **Local copies:** cleared manually only; **unuploaded files can never be cleared**. Low-storage warning below 2 GB, and starting a job is blocked below 500 MB.

### 5.4 The only automatic logic
1. **Key Checks** (derived fields): any/all/count rules over other answers. Ops can override.
2. **Rating suggestions:**
   - Per form, with admin-defined categories.
   - Each category maps to sections, a points deduction per severity, an optional cap on Critical defects, and the rating-to-word cut-offs.
   - **Experts never see or set ratings.** Ops override freely (no reason required).
   - **Launch rules (configurable by Admin):**
     - Categories: PDI and Used Car use Engine, A.C., Electronics, Exterior, Tyres. EV uses **Battery & Charging**, A.C., Electronics, Exterior, Tyres. Every form also has an overall **Expert Rating**.
     - Section mapping:
       - Engine ← Engine, Transmission & Clutch, OBD, CNG, Axle
       - A.C. ← Air Conditioning
       - Electronics ← Electrical & Interior, Warning Lights
       - Exterior ← Exterior Body, Body Frame Accidental, Underbody
       - Tyres ← Tyres, Brakes & Steering, Suspension
       - Battery & Charging (EV) ← Battery/Charger/Hood, Auxiliary Battery
     - Each category starts at **5**. Each defect deducts **Minor 0.25 / Major 1 / Critical 3**, with a minimum of 1. Shown as a whole number, rounded half up.
     - Overall = average of the categories: **≥4.5 Excellent, ≥3.5 Good, ≥2.5 Average, else Bad**. Any Critical defect anywhere caps the overall at **Average**.
3. **Calculation questions** (§4): worked out from the formula Admin wrote. A Calculation waits ("Waiting for …") until every answer it uses is filled; Ops never see the formula. Where Admin allows it, Ops with permission to edit submissions may type over the value, and "Back to calculated" undoes it.
4. **Recalculation:** when Ops edit answers after submit, or the booking's answers change, Key Checks, suggestions and Calculations recalculate, but **any value Ops overrode stays as Ops set it**.

### 5.5 Ops' Review of a booking (owner, 2026-12-02)
- A fourth system form, **Review**, built in the form builder like check-in and wrap-up. Ops fill it on the booking's **Review** tab (the old Review tab is now **Ratings**) once the expert's check-in has reached the server: In progress, Uploading, Completed, and Cancelled after the check-in (owner, 2026-12-07: a customer who cancels on arrival or after a long wait still costs the expert's visit). Never before the check-in, and not while an inspection conflict is open. One Review per booking; it reads the booking and the inspection that counts (before one is sent, the expert's draft and its check-in). A **force release** empties it (the activity log keeps what it held): it was about the expert taken off.
- **What the visit pays** is form content, no code (owner, 2026-12-07): the starter Review asks **What happened?** (Completed / Cancelled on arrival / Cancelled after waiting) and **Expert waited about 1 hour?**; the starter Total fee pays ₹200 + conveyance on arrival, the full base + conveyance after a wait (no bonuses either), and ₹150 more on a completed one after a long wait (per-expert amounts by Admin in the formula). The starter **Expert payout** report counts Completed and Cancelled bookings.
- **Never experts:** the Review needs the **Fill review** permission, which the Expert role can never hold, and **See bookings**. Experts never see its questions, answers or activity.
- It starts with (owner, 2026-12-09, all plain form-builder questions Admin can change): **Visit**, **Expert conduct** (T-shirt, the check-in selfie, on time with the booked and check-in times and the expert's late reason), **Google review** (the wrap-up's answer and screenshot, then Google review taken?), **Payment** (what the expert took), **Conveyance** and **Expert pay**, and **Approved?**.
  - **Conveyance:** From where, km to here and km back home, filled by the system (rockwell, from the check-ins), plus a Problem note when it can't work them out; Ops see them, Admin may correct them. ₹ per km is the assigned expert's rate. **Adjustment ₹** (may be minus, starts at 0) needs a **reason** when it isn't 0. Conveyance = (km to here + km back home) × ₹ per km + adjustment.
  - **Expert pay:** one Calculation per line (base fee: ₹200 if cancelled on arrival, else ₹400; bonuses on a completed visit: T-shirt ₹50, on time ₹50, Google review ₹30; waiting ₹150; conveyance) and the total. Admin changes amounts per expert in the formulas, e.g. `IF({Booking · Assigned expert} = "priyanshu", 450, 400)`.
  - **Approved?** is refused while an adjustment has no reason (a check of the form, Admin can change it). It drives the 9 PM conveyance: an expert's day is posted only when every Review of that day is Approved.
- Saved when Ops press **Save** (owner, 2026-12-11; web and Ops phone, no autosave on the Review): a slim strip shows only while something is changed ("N changes not saved · Discard · Save") and stays in view while scrolling (owner chose this over a bottom bar); a required question still empty doesn't stop a save, and a failed save says why. Leaving with changes not saved asks first ("Discard N changes?"): on the web any way out (Back, the search, a link, another tab of the booking; closing or reloading the browser tab warns), on the phone Back; there a photo opens over the Review, and a link away keeps the changes for when the Review opens again. Each change is made over the saved answer Ops saw: if someone else changed that answer meanwhile, theirs shows and Ops' change gives way (named, never overwritten); a recalculation keeps the changes. One line says who changed the Review last and when (not a name under every answer).
- A Review follows the newest published Review form until it is Approved (answers carry over by question); an approved Review stays on the version it was approved on.
- **Defaults** (any form, any question with a typed answer; owner 2026-12-03): a question may have a default answer, typed in the form editor with the question's own input (a number for a number, ₹ for Money, Yes/No, text, a date or time, its options, its list, a person) and checked like any answer to it. It is never worked out from other answers. On a new booking and the expert's form (web and phone) it is filled in on a question nobody has answered yet, and people keep it or change it; one someone cleared stays empty, and an answer is never replaced. On the Review, Ops see it as a suggestion, saved with their next change. A Library question's default is set in the Library. Review Calculations can read the booking's timing (late, minutes late, too quick, inspection minutes) for people allowed to see timing, and the assigned expert's ₹ per km (`{expert.travel_rate}`, owner 2026-12-09).
- **Outputs:** the bookings list can filter by a Review answer (people with Fill review). An API key can be given the Review form and read it like other forms (one row per booking, by inspection date). Admin may place Review questions in the PDF report; none are there unless placed. A Review change never marks the report out of date (owner, 2026-12-08: every booking gets a Review after the visit; the report goes out of date only with the inspection and booking data). Expert pay is worked out with **Reports** (§5.6), not a pay-specific page (owner, 2026-12-02: keep the product generic).
- **Show answer** works in every form. On the expert's phone it reads the live draft and the photos on the phone (offline too), shows "Not answered yet" until the source is answered, and never shows a question hidden from experts; only the Review may show a Review answer.
- **Changed from the Review (owner, 2026-12-08):** a Show answer question of the Review can be set to **"Can be edited here"**. Then whoever may change the original answer (its own field access at the booking's stage, Edit submissions or Edit bookings) changes it right on the Review; the change is saved to the original question exactly as an edit there (History, report out of date, the Review worked out again), and refused if someone changed that answer since it was opened. Photos, videos and files can be added there too. When its own form needs more with the change (e.g. UPI needs its payment screenshot), the save stops and names what is also needed; the change waits (with Undo) and goes again with the next one, so they all save together. Default: view only.
- **On the Ops phone too:** the booking's top buttons are **Call · WhatsApp · Review** (Ops don't travel; Review from the check-in on, Fill review: dimmed before, and a tap says why); directions are a small button on the Address row. The questions read like the inspection's answers and a tap changes one. Photos and videos from other forms open full size there as on the web, and a Calculation Ops may type over can be typed over (and set back to calculated). Online only.

### 5.6 Reports: booking data as Excel (owner, 2026-12-02)
- A **Reports** page lists report templates: name, who created it and when, the last download, the number of columns, and a **Download** button.
- A template holds its **columns** (any question of the booking, check-in, inspection, wrap-up or Review forms, picked from a list grouped by form, page and section, plus booking facts: stage, created at, expert username, check-in and submit times, minutes late, inspection minutes), each with its **own header**; its **filters** (the bookings list's city, type, expert, stage and answer filters) and a **sort** on up to two of its columns.
- **Download:** pick the inspection dates (Today, Last 7 days, This week, Last week, This month, Last month or custom, up to a year) and get one Excel file: one row per booking, a bold frozen header (no filter arrows, owner 2026-12-03). **Every cell is text**, as the app shows the answer (choices by their labels, people by name, dates as dd-mm-yyyy); photo, video and file questions give download links that work for the days set in **Settings → Download links**. No type conversion and no Total row (owner, 2026-12-02: converting is done in the sheet).
- **Who:** "Create, edit and delete report templates" and "Download reports", Admin only by default; Admin can give them to Ops; never experts. A person only gets the columns and bookings they may see. Every download goes in the audit log (who, which report, which dates, how many bookings).
- The test data has a sample, **Expert payout**, with the columns of the owner's payout sheet that Vayu has.

### 5.7 Forms filled on their own (owner, 2026-12-08; Nitish #22)
- A form that is not part of a booking: no check-in, no wrap-up. Built in the Form builder (**New form → Filled on its own**), with an **entry ID prefix** of 2 to 4 capital letters; entries are numbered when submitted (**SH0001**…). The first one is **Service history** (rebuilt from the Clappia app; the car is picked from the shared **Car make/model** list, which takes typed answers, so no form needs an "Others" choice).
- **Who:** per form, per role and action: fill, see, edit, archive, delete; **Ops see own or everyone's** entries. Admin can do everything; experts never. A draft is private to its maker. A switched-off form is read-only. Archive can be undone; Delete is permanent and in the audit log.
- **Ops web, Work → Forms:** each form's entries with search, the Date menu, Filled by and **+ Answer** filters (as on Bookings); columns each person picks for themselves (saved on the server); a one-click **Excel** of exactly what the list shows. One entry reads like a booking's inspection data: pages, **Media** by section or by type, and a **Changes** log.
- **Ops phone, Forms tab:** the same lists and entry view; fill and edit with **Save draft** and **Submit**; photos, videos, files and signatures as on the expert's phone, sent at once to a saved entry; what is typed is kept on the phone until the server takes it. Online only.
- **Editing:** a change goes onto the form's newest version; answers to questions the form dropped are kept (archived), never lost.
- **PDF:** a form may have its own PDF layout, made in the same designer from a blank page with any of its answers and its own facts (Entry ID, filled by, submitted, photo and video links); made fresh on each Download (web) or Share (phone), for anyone who may see the entry. "Hide from customer" questions stay out. No verify link or QR.
- **Outputs:** webhooks **entry.submitted / updated / archived / deleted** (with a PDF link if asked), the outside read API, and a write API (create and edit by entry ID, scope `entries.write`; a missing required answer is a 400).
- **Export / import:** a form's file carries its prefix, access and PDF layout; a copy takes a new prefix.

### 5.8 Links that leave Vayu (owner, 2026-12-08)
- Every PDF, photo, video and file link that leaves Vayu (webhooks, the outside API, Excel, the links printed in a PDF) is opened through Vayu and works for the days set in **Settings → Download links** (Admin, default 30), checked when opened, so a change applies to links already sent. The report's verify link and QR never expire.

### 5.9 Clone (owner, 2026-12-10; Ops)
- A **Clone** button opens the plain **New booking** / **New entry** form filled with the answers of the one open, to make several bookings for one customer with several cars. Nothing is saved until **Create booking** / **Submit**, which makes a new one with its own ID. No "copied from" note anywhere.
- **Setting:** per form, in the Form builder's **Settings** tab (**Allow Clone**, On/Off). On for the booking form, off for every other form; only the booking form and forms filled on their own have it. Kept by Duplicate and export / import.
- **Who and where:** web and Ops phone; anyone who may make new bookings (booking form) or may fill the form; any booking they can open, or a **submitted** entry (not drafts, not archived). The phone offers it only with signal.
- **Copied:** every answer as it is, Booking ID too (it must be changed: a used ID is refused) and the date and time. **Not copied:** photos, videos, documents, signatures, places (GPS), automatic date/time stamps, worked-out values, the assigned expert, and nothing of a booking's check-in, inspection, wrap-up, Review or report. Answers to questions the form no longer asks are left out.

## 6. Offline & sync rules
- **Fully offline-first.** Jobs and frozen form versions are pre-downloaded. Answers are saved on the phone instantly. **Drafts live on the phone only**: if the phone is lost before submit, the inspection is redone (only photos already uploaded survive). Exception (beta, 2026-12-07): at **1 h, 1.5 h and 2 h** after check-in (three times only) the phone sends a **progress copy** of the inspection answers; each replaces the one before, and the submit replaces them all. Ops see the copy **read-only** while the expert may still be working. To change it they first **Take over** (web: a button on the Inspection tab; Ops phone: the ⋮ menu, whose pop-up shows when the last copy came; a confirmation: call the expert first); from then the expert's phone can no longer send it (it shows **Ops took over**, view or discard only). Ops then fill the gaps (answers, and missing photos or files; a draft may be saved with required answers missing) and **Complete** it for the expert (every required answer then needed); **Give back** undoes a take-over by mistake, Force release still makes the expert start again; the phone then shows **Completed by Ops**.
- **Submit:** answers lock, and the stage becomes Submitted with "uploading x/y". When all media is verified, the stage becomes **Completed**, the PDF is generated, and webhooks fire.
- **After submit, only Ops/Admin/API edit** (simple overwrite + `last_edited_by/at`). Nothing goes back to the expert.
- **Concurrent web edits:** a save is stopped if someone else saved since the form was opened ("Priya changed this 2 min ago – reload"). On retry only the fields you changed are applied.
- **Ops changes while the expert is offline:** push notification + banner on the next sync (old → new).
- **Cancelled while the expert has a draft:** the lead shows Cancelled, and a pop-up (once per lead) offers Continue or Discard. The expert never sees the cancel reason (not on the lead, in the push or in sync); Ops and Admin do. A draft sent anyway is kept on the cancelled booking with an alert for Ops (`SUBMITTED_AFTER_CANCEL`).
- **Discard (expert, once the inspection has started):** clears only the inspection pages, never check-in or wrap-up, after one confirmation ("Discard data?"). The answers go to the server first as a progress copy; photos already uploaded stay there, photos not sent yet are lost (the dialog says how many).
- **Reassigned while the expert has a draft:** the job **stays in that expert's list** as "Reassigned – submit or discard". If submitted, **the submission is accepted** and the booking is flagged "Conflict: two experts". If the new expert hasn't started, their job is withdrawn; otherwise Ops choose which inspection to keep. Nothing completes and no report is made from the late work until Ops choose.
- **Force-release** closes the expert's draft (released): a new start opens a new draft (one open draft per expert per booking); the released one is still accepted if it arrives, as a conflict.
- **A second submit** by the same expert on a lead they already submitted is **refused** ("Already submitted; Ops can edit it"); the same request id still returns the first result.
- **Logout is blocked while data is unsynced.** If Admin disables an account with unsynced data, the Admin sees a data-loss warning.
- **Web sign-out** first says what the browser still holds that has not reached the office (inspection drafts, photos and files not sent or not checked yet); signing out anyway deletes them. Every sign-out clears the inspection drafts and queued files from that browser, so nothing stays behind on a shared computer.
- **Time:** server-corrected using the offset from the last sync. If there's been no sync that day, the last known offset is used and the time is **flagged "unverified"**. The phone sends `unverified_time` with the start and every submit; the server keeps it (once true, it stays true) on the inspection and its booking, the booking API shows it and the Ops problem queue lists it (`problem=unverified_time`).

## 7. PDF reports
- **v1 includes a basic block designer** (web), with one template per inspection form and its own draft → preview → publish (built on staging, promoted with the form).
- **Report labels live in the template** (field key → report label). The app provides only values and photos.
- **Blocks:**
  - Cover + info grid.
  - Tables: 2-col label/value, ratings row, documents grid.
  - Photo grid (1/2/3 per row, captions; the admin picks field + photo positions; no photos by default).
  - Heading, rich text, page break, spacer.
- **Block-level show-if.** Inside a shown block, rows always print, even when empty.
- **Fields the inspection doesn't have** (older form version) **print blank**. **Publishing a form version warns** about new fields the PDF template doesn't use.
- **Branding:** header/footer per template, background watermark, value colours, font sizes per block.
- **Extras:**
  - Page numbers.
  - Footer with generated time + revision.
  - **Verification QR** linking to a verify page on your own subdomain. The page shows a summary only: booking ID, car, type, date, overall rating, current revision.
  - Admin-set filename pattern.
- **No PDF size limit.** Videos are internal only.
- **Generation:** automatic **once**, when the booking completes. After that nothing re-renders by itself: Ops edits, files Ops add or replace and booking changes only mark the PDF **"out of date"**; the "out of date" tag is a button that lists what changed since the PDF was made (question, old → new, where, who, when; from the booking's history, owner 2026-12-08); Ops press **"Regenerate PDF"** (one new PDF, one `pdf.ready`). Any booking change counts, also one the PDF does not show (an Ops status, a field another system writes): accepted, so nothing is missed; Ops judge whether to regenerate. The every-few-minutes sweep only retries failed or killed renders, and makes a first PDF that never came (lost or skipped, up to two days; after that it is a Needs-you item with a "Make the PDF" button). **Only the latest PDF is kept** (no old revisions). Renders run one at a time, with a memory limit and timeout. A later render that fails keeps the last PDF (the verify page keeps working); the failure is listed for Ops.
- **Which inspection the report uses:** the one that counts. During a two-expert conflict the customer **keeps the old report** and Regenerate is disabled; when Ops pick the inspection that counts, the PDF renders once automatically. If the first completion is already in conflict, there is no report until Ops resolve it.
- **Deleting a booking** removes all its files from storage (originals, previews, copies, the PDF, ZIPs). **Retention:** the photo setting also covers documents and signatures; cancelled bookings are purged too (counted from the cancel date); ZIPs go after their 7 days. Once the retention setting has purged a booking's photos, its **last PDF is kept** and Regenerate is disabled with the reason.
- **Photo / video ZIP links** in the report hold only the files the counted inspection uses, and **expire 30 days after the booking's first PDF**; a PDF regenerated after that leaves those links out. The verify page (QR) keeps working.
- An inspection on an older form version keeps the **layout made for that version** (the newest template version published before the next form version). "Not able to check" counts the option keys `not_checked` and `not_able_to_check`.
- **Access:** Ops + Admin (web), plus the webhook link.

## 8. Integrations
- **Webhooks:** multiple integrations per form. **One integration = one event** (a booking form integration: booking events only); to react to several events, make several (a Duplicate button copies one). It fires on every occurrence (no condition filters).
  - **Events:** booking created/updated/deleted (incl. stage changes); inspection started/submitted; check-in completed; media complete + PDF ready (also on each regenerate); conflict and stuck-upload alerts.
  - **Check-in completed** (owner, 2026-11-28; docs/plan-checkin-event.md): set up **once on the Check-in form**, for every inspection type (the type and form travel with it). Sent for every check-in (with its number), when every check-in file is verified or 5 minutes after the check-in reached Vayu (listing what is missing); an offline check-in sends it when it arrives, with the real check-in time. Carries booking and check-in answers, the expert (name, phone), the times, minutes late (phone time; server time when the clock is not trusted) and 7-day photo links.
  - **Hide from customer** (a file field setting) keeps the file out of the report, its download links and the Ops ZIP, **not** out of integrations (owner, 2026-11-28).
  - API writes fire webhooks too, including bulk updates. Spam is avoided by choosing the event, not by a silent flag.
  - **The request is designed in a visual editor:** method (POST, PUT, PATCH, GET, DELETE), URL (values allowed in the path only), query parameters, headers, and a body. Every text can hold **values picked from a searchable list** (form answers by form, job facts, results, links, event); nothing is typed as a raw key.
  - **Body:** *Standard* (the fixed JSON with toggles for data, PDF link, image ZIP link, video ZIP link, and a field checklist) or *Custom* (a JSON editor: the Admin writes the JSON and `{{` suggests the values; system-made lists such as photo links, Key Checks and ratings can be used; a string that is exactly one value keeps its type, `{{value | text}}` forces text, `{{value | label}}` sends it as people read it (a choice's label, a person's name, a date as dd-mm-yyyy; owner 2026-12-09), mixed text is text, missing is `null`). Job values include minutes late, arrived late, inspection minutes, too quick and the booking's Vayu link.
  - **Rockwell (owner, 2026-12-09):** the setup script makes the webhooks that send finished inspections and check-ins to rockwell (Slack cards in the same channels as Clappia's, tagged `[Vayu]`) and rockwell's API key when `ROCKWELL_URL` and `ROCKWELL_TOKEN` are set. Rockwell then fills the inspection's Ops-only Additional Details: Manufacturing Date (from the chassis number; left for Ops when it can't be read), the cleaned Car Company and Variant, the **Report cover photo** (the car cut out of the first car photo) and the Slack thread, and asks for the report again. The report's cover uses the Report cover photo when there is one, else the first car photo; the Used Car report never shows the manufacturing date.
  - **Preview** shows the whole request live (method, final URL, headers, body) for the latest job, a job picked by Booking ID, or sample values when the form has no job; it never sends anything or builds a ZIP.
  - **No HMAC signing:** the receiving system is authenticated by a token Admin puts in a header (over https). Retried with backoff, delivery log with re-send, test button (sends the designed request, marked `X-Vayu-Test`).
  - **Links:** PDF links are signed with 7-day expiry. **ZIP links open a "Preparing… x%" page**, which builds the ZIP once, caches it for 7 days, then downloads automatically.
- **REST API:** **API keys with permissions per form: Create, Read, Update, Delete** (and the same for the user list); any write includes Read; no field lists or other switches (owner, 2026-12-10). Update on Booking also allows **assign / reassign, cancel, reschedule and change type** (`POST ext/bookings/{ref}/assign|cancel|reschedule|change-type`); every action is audited and fires the same webhooks as on the web. The web screen adds one permission row per form (form + Create/Read/Update/Delete). Read-only: any form's submissions by date (`ext/forms/{id}/submissions`, ≤ 31 days; the Check-in form too, each check-in with its `last_of_day` after 9 PM India time) and the user list with experts' home location and travel rate (`ext/users`, Read on Users). An outside program works out distance and the travel allowance (docs/plan-expert-day-api.md). A choice answer may be sent as the option's key or its word in any letter case ("Audi" for `audi`; saved as the key, any other word refused unless the question allows typed answers), and `ext/forms/{id}` lists a form's questions with their options, so another system needs no keys copied by hand (owner, 2026-12-10). A key with Update on the inspection form may also **put a photo** into a photo question of the submitted inspection (`PUT ext/bookings/{ref}/inspection/files/{key}`, the image as the body: JPEG, PNG, WebP or HEIC up to 25 MB; checked to be a real picture first; a full question has its last photo replaced, kept as history) and **make the report again** (`POST ext/bookings/{ref}/report`, completed bookings only); both are audited (owner, 2026-12-09, for rockwell). A key with Read on the Review form reads its questions, and with Update writes them (`GET` / `PATCH ext/bookings/{ref}/review`), saved as the Review tab saves them; rockwell writes the conveyance km and reads Approved? this way.
  - **Delete is off by default** per key; Admin must grant it explicitly.
  - Writes use field keys, bulk updates are supported, and booking lookup works by internal ID (primary) or Booking ID.
  - Auto-generated **Swagger** docs. No rate limiting.

## 9. Ops web
- **Booking:** create, assign, reschedule, cancel, force-release, force sign-out; booking details can't be changed while the inspection is in progress (only before check-in or after it is sent; `BOOKING_LOCKED`); submission edit; photos open in a pop-up viewer, never a new tab; media gallery and video playback; add/replace/delete media; **download-all ZIP**; rating/Key Check override; PDF download/regenerate.
- **Job board:**
  - Today / date-range views with stage + Ops status.
  - Filters for city, expert, type and stage.
  - **Problem queue:** stuck uploads (checked every hour; files on finished or cancelled jobs, failed or replaced ones drop out; bell, push and webhook once per booking, the bell at most daily), conflicts, rejected type changes (Ops clear each alert once looked at), failed renders and completed bookings with no PDF, edited but not regenerated, unverified times (listed for the week, not counted in the badge: there is nothing to do), late starts and too-quick jobs not yet reviewed.
  - **Global search:** Booking ID, customer name/phone, car (never an inspection answer such as the chassis number).
- **Dashboards:** volume by day/week/month × type, city, expert, lead owner; **CSV export**. **Mine / All** (web and Ops phone, Ops only; Admin always sees all): Mine = bookings whose Lead owner is me (Ops start on Mine); the lists behind its numbers carry the same filter. The Ops phone offers the web's periods: Today, 7 days, 30 days, This month (from the 1st), Custom.
- **Inspection timing (Admin and Ops only, never Experts; see `docs/plan-timing.md`):**
  - **Settings page** (`/settings`): Admin sets the late-arrival grace (one number, default 15 min) and the minimum inspection time per inspection type (PDI 30, Used car 45, EV 40, others the default 30). Ops can see the page but not change it. Every change is in the audit log.
  - **Three times** (owner, 2026-11-29): **arrived** = check-in sent, **began** = the expert tapped **Start inspection** (the inspection pages stay locked until then; it asks "Customer and car ready?" and cannot be undone by the expert), **ended** = wrap-up sent. Each is the phone's own time, or the server's when the phone's clock was not checked (then "Time not verified"); never later than the server got it, never before the step before. A type with no check-in: the Start tap is both arrival and start.
  - **Late reason (beta, 2026-12-07):** form rules may read Settings values (`settings.late_grace_minutes`, `settings.min_minutes_default`, in check-in, inspection and wrap-up forms) and, in the check-in, how late the phone saw the arrival (`timing.late_minutes`, sent with the check-in and kept on the inspection). The seeded check-in asks "Why late?" only when late, and on "Original booking time changed" "Do the customer and Ops know?"; the Review shows both.
  - **Arrived late:** arrived more than the grace after the booked date + time (the only late flag). **Too quick:** ended less than the type's minimum after began. **Waiting** (arrived → began) is shown, never flagged; starting early is fine. A job whose check-in never reached the server is never flagged; a submit with no Start tap counts from the check-in. A changed limit re-flags old jobs at once.
  - **Checked in** shows as its own stage word (between Assigned and In progress) while the expert has arrived but not tapped Start; filters and Today count it apart. Admin/Ops can **correct the start time** on the web (between check-in and wrap-up, with a reason kept in the history). The `inspection.started` event fires at the Start tap; `checkin.completed` at arrival.
  - Shown as: two **Today** cards, two **Bookings** tabs ("Arrived late", "Too quick") with the usual filters, **Dashboard** counts and % (vs the previous period, and per expert), a badge on the **job page**, and **Needs you** (jobs from the last 7 days) until someone clicks **Mark reviewed**. The two are separate problems: each has its own tab, card, Needs-you group and Mark reviewed (who and when go in the timeline); reviewing one leaves the other open.

## 10. Stack & ops
- **Backend:** Django + DRF, Postgres, Celery + Redis (PDF rendering with WeasyPrint, webhooks, ZIPs, media processing, push).
- **Web:** React. **Android:** Kotlin/Compose. Push via Firebase Cloud Messaging.
- **Hosting:** one **DigitalOcean Bangalore** VPS (**4 vCPU / 8 GB**) running Docker, with **Cloudflare R2** for media, PDFs and ZIPs.
- **Domains:** `vayu.carcid.in` (web + API at `/api/v1`, QR page at `/report/verify/<token>`), `vayu-staging.carcid.in`.
- **APK** download is public: the welcome pages (`/welcome/engineers`, `/welcome/ops`) and the web app's Android page link to `/api/v1/app/download` (latest build in R2, rate-limited; nothing in the APK is secret and the app still needs a sign-in). The in-app updater checks the same place.
- **Staging server** (separate VPS + bucket) is **also the form-authoring environment**, so it needs backups too.
- **Error tracking** for app, web and server.
- **Backups:** configured by you.
- **APK signing key** backed up offline: losing it means existing installs can never be updated.
- Media retention: keep everything; set a policy later.

## 11. Launch seed forms
Admins can change these in the builder; they're the launch seed and the test data. **Bold** = locked system field.
- **Booking form** (Ops):
  - System fields: **Booking ID**, **Customer name**, **Customer phone**, **Address**, **City**, **Date**, **Time**, **Inspection type**, **Car make/model**.
  - Car variant (text), OBD scanning (Y/N), OBD amount.
  - Final amount, Advance amount, Pending amount, Extra conveyance *(hidden from expert)*.
  - Any offer given (Y/N), Service history taken (Y/N).
  - **Lead owner**, **Assigned expert**.
- **Ops form**: one form with 3 pages, using stage access:
  1. **Check-in** (expert, at Start): GPS + time *(auto)*, Selfie, **Coming from** (Home / Previous booking) and, for a previous booking, **Previous booking** (a Lookup of the expert's own earlier check-ins that day, each picked once, showing Booking ID, customer, address and check-in time; owner 2026-12-09). Is last booking today (Y/N): not asked; rockwell works it out at 9 PM.
  2. **Wrap-up** (expert, before submit): Taking payment / Pay later, Payment slots 1–2, Google review taken (Y/N), Review screenshot, Car perfume given (Y/N), Perfume photo.
  3. **Ops** (Ops/API only):
     - Status: Ops status, Handled by, Cancellation on arrival (Y/N), Delayed > 45 min (Y/N), Delayed > 1 h (Y/N).
     - Amounts: Booking amount, Total inspection fee, Booking conveyance, Final conveyance, Adjustment amount.
     - Distance: Distance travelled, Cumulative distance, Distance to home.
     - Bonuses: On-time bonus, Testimonial bonus, T-shirt bonus.
- **Inspection forms**: PDI, Used Car and EV, seeded from the SA37926 report sections and the Clappia section lists.

## 11a. Non-functional targets
- PDF render ≤ 2 min for a 150-photo report (one render at a time).
- API p95 < 500 ms for list, open and save.
- Upload chunks of 8 MB, resumable.
- Zero answers lost when the app is killed; zero media lost before checksum verification.

## 11b. Setup checklist (you create, under the company account)
DigitalOcean (prod + staging droplets) · Cloudflare R2 (prod + staging buckets, **CORS allowing app/staging origins**) · GitHub repo · Firebase project (FCM) · Sentry (3 projects: server, web, android) · DNS records for vayu / vayu-staging.carcid.in · Android signing keystore, backed up offline.

## 12. Accepted risks
- **3 months, solo, at a scope estimated at 5–6 months:** very likely to slip, and the offline edge cases and PDF designer are where shortcuts would hurt correctness.
- Big bang with no pilot; the Clappia fallback is manual and can split data across two systems.
- Phone-only drafts: a lost or broken phone mid-job means redoing the inspection.
- Simple overwrite with only the latest PDF kept: no proof of what an earlier report revision said in a dispute.
- Permanent deletes (Admin only), with no trash.
- No test mode in production: all testing depends on staging matching production.
- Single VPS: no high availability. No uptime alerts.
- No PDF size limit: large PDFs may be too big for email.
- APK sideloading: the update UX is yours to run.
- DPDP compliance deferred to an external legal review.
