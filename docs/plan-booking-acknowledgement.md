# Plan: experts Accept or Deny their leads before check-in

Asked by Ops; settled with the owner on 2026-12-11 (grill, 21 decisions, then one change the same
day). Prototype approved the same day: `docs/prototypes/booking-acknowledgement.html`.
Status: **built** on branch `feat/booking-ack` (2026-12-11): backend + review fixes, Ops web, and
Android (expert Accept / Deny with voice, push buttons; Ops chips, deny box, Assign note). Not
pushed or reviewed yet; rollout steps below still to run. Sections 1–4 and 7 describe the backend as built.

## Why
Today Ops assign a booking and only learn that the expert can't go when he doesn't turn up. Ops
want a clear yes or no from the expert, with a reason when it is no, so they can reassign at once
or call him and talk him round.

## The rules agreed with the owner
1. **Every way a booking lands on an expert needs an answer**: Ops assign, Ops create with an
   expert picked, the API / ERP creates with an expert.
2. The expert must **Accept** or **Deny**. Until he accepts he cannot check in. He sees the whole
   lead before answering; Call and Directions work. Only check-in is locked.
3. **Deny needs a reason**: typed text, or a voice note (hold the mic, up to **60 s**). One of the
   two is required. No list of ready reasons.
4. A denied booking leaves his list and goes back to **Unassigned**. Ops get a bell row and a push
   "<expert> denied · <booking>" with the reason. It is a problem: Ops can't mute it. No Slack post.
5. The deny note (reason, play button) shows on the Unassigned row and the booking page **until
   Ops assign anyone**; after that only in the booking's activity.
6. Ops may assign it back to the same expert. He **must Accept again** (a fresh push). The Assign
   picker shows "Denied this at 10:42" under his name; he can still be picked.
7. **No Deny after Accept.** He calls Ops, who unassign or reassign as today.
8. **Date or time changed before check-in** → the lead goes back to "needs your answer" even if he
   had accepted, with a push "Lead time changed · accept or deny". He may then Accept or Deny.
   Other edits keep the answer (the usual "Lead details changed" notice).
9. **Only the expert answers.** Ops cannot accept for him.
10. **No signal:** Accept is saved and sent before the check-in; he can check in at once. Deny is
    saved too: the lead leaves his list at once with a "waiting for signal" strip; Ops hear when it
    arrives.
11. **No Ops alert when he doesn't answer.** The usual "Not checked in" alert still comes after
    the slot. The expert gets **one reminder push 1 h before the slot** if he still hasn't answered.
12. New-lead push buttons: **Accept · Deny · Open**. Accept works from the notice; Deny opens the
    app on the Deny sheet.
13. Ops see a chip on assigned bookings: "Waiting for answer · 25 min" (amber) or "Accepted 10:05"
    (green). No new tab or filter. Web and the Ops phone app show the same.
14. Voice notes are kept **90 days**; the activity line stays after.
15. Every accept and deny is stored (who, when, for which slot). No stats screen now.
16. **Rollout:** every assigned, not-started booking needs an answer on launch day, and the minimum
    app version is raised the same day (forced update), so no old app is left without the button.

## Words
- Expert: "lead", "Needs your answer", "Time changed · needs your answer", "Accept", "Deny",
  "Deny lead", "Why can't you take this lead?", "Check in opens after you accept.",
  "Can't go any more? Call Ops.", "Lead sent back to Ops."
- Ops: "booking", "Waiting for answer · 25 min", "Accepted 10:05", "Denied by Vikrant Singh ·
  10:42 am", bell / push title "Vikrant Singh denied · AA30017".
- Stage words do not change: an unanswered booking is still **Assigned**; a denied one is
  **Unassigned**. The answer is shown as a chip, not as a new stage.

## Design

### 1. Data (apps/bookings, one migration)
- `Booking` + 5 fields: `asked_at` (when the current expert was asked; null = no expert, or assigned
  before asking existed, which counts as accepted), `asked_why` (`AskedWhy`: `new` |
  `time_changed`), `accepted_at`, `reminded_at`, `last_deny` (FK → `LeadAnswer`, the deny Ops see
  on Unassigned, cleared by the next assign). "Waiting for answer" = `stage == assigned`,
  `asked_at` set, `accepted_at` null.
- `LeadAnswer` (the history, rule 15): `booking`, `expert`, `answer` (`accepted` / `denied`),
  `reason` (≤ 500), `voice` (FK → `MediaAsset`, SET_NULL), `voice_seconds`, `slot_date`,
  `slot_time` (what the phone showed), `asked_at` (when he was asked), `reminded` (the 1 h reminder
  went first), `answered_at` (phone), `received_at`, `client_uuid` (unique). Index
  `(booking, -received_at)`. DB check: a deny has a reason or a voice length (`voice_seconds`, so
  the row survives its file being removed with the booking).
- `MediaAsset.KINDS` + `audio` (`audio/mp4` only, AAC in MP4, max 1 MB, MP4 box checked like a
  video). A voice note belongs to the booking under the reserved key `_deny_voice`.
- Stage table: `assigned → draft` (a deny).

### 2. One place that asks (`apps/bookings/lead_answers.py`)
- `ask(b, why)` from `services.create` (expert picked, API included), `services.assign`,
  `services.reschedule` and `services.edit` (date or time changed while assigned). The timeline row
  of a time change gets `"asked_again": true` (never sent with the event).
- `accept(actor, b, Reply)` / `deny(actor, b, Reply, DenyReason)`; `Reply` = client_uuid, slot,
  answered_at. Row locked; same `client_uuid` → same result. Refusals:
  `INVALID` (slot not `YYYY-MM-DD` / `HH:MM`, reason not text or over 500), `NOT_ASSIGNED`,
  `NOT_ANSWERABLE` ("This lead was cancelled." / "You have checked in to this lead already."),
  `TIME_CHANGED` (accept only; a deny for an old slot is taken), `ALREADY_ACCEPTED` (deny after
  accept, or of a lead given before answers existed), `DENY_REASON_REQUIRED`, `INVALID_VOICE`.
- Accept: activity `accepted` with `{"slot": "2026-10-14 15:30"}`. Deny: activity `denied` with
  `reason` / `voice` (timeline only, never in `booking.updated`), stage → Unassigned, event
  `lead.denied`.
- Check-in (`submissions._start`): `NOT_ACCEPTED` "Accept the lead before you check in." via
  `must_accept`: only for an expert who has answered a lead before. An expert who never answered
  is on an app without the button and checks in as before until the forced update (rollout step 4)
  — marked `ponytail:` with its removal.
- Privacy: `accepted` / `denied` rows are left out for experts (timeline and phone sync), and
  `_deny_voice` files are hidden from experts (no link, not in media-links). `forget_values` (a
  deleted booking) drops a deny's reason and voice.
- Seeds, test data, the load test and `scripts/e2e_day.py` accept before they check in, as the app
  does (`lead_answers.accept_if_asked` for server-side code).

### 3. API (openapi.yaml)
- `POST /bookings/{id}/answer` (expert, own leads; `submissions.fill`): `{client_uuid,
  answer: accept|deny, slot_date, slot_time, answered_at?, reason?, voice?, voice_seconds?}` →
  200 with the booking (accept) or 204 (deny).
- Every booking body (list, detail, sync/jobs): `answer` = `null` | `{state: "needed", since,
  why: new|time_changed}` | `{state: "accepted", at}`; `last_deny` = `{by: {id, name}, at, reason,
  voice: {id, seconds} | null}` | null (always null for experts).
- `GET /bookings/{id}` + `denials`: `[{expert, at}]`, each expert who denied it, latest deny (the
  Assign picker's note; `[]` for experts).
- Voice plays through `GET media/{id}/url` (Ops / Admin); a voice note past 90 days answers 410
  `VOICE_REMOVED` "This voice note was deleted after 90 days."

### 4. Notifications (apps/notify)
- New lead: unchanged ("New lead · <when>", kind `assigned`). The phone puts Accept · Deny · Open
  on kinds `assigned`, `ask_again`, `answer_remind` while the lead waits (a push carries only the
  bell row's id; no extra flag).
- Date / time change of an assigned lead: kind `ask_again`, "Lead time changed · accept or deny",
  body "AA30017 · <old> → <new>" over "PDI · Maruti Swift VXi" (the old "rescheduled" notice is
  gone: only a lead not checked in can be moved).
- Reminder: beat `answer_reminders` every 5 min, once per ask, 1 h before the slot, not when he was
  asked inside that hour: "Lead needs your answer · 11:00 am", body "AA30017 · PDI · Maruti Swift
  VXi" over "Accept or deny to check in." Uses the existing `(stage, inspection_date)` index.
- Deny → Ops: kind `problem` (never muted), "Vikrant Singh denied · AA30017", body "“reason”" and /
  or "Voice note · 0:14", then "PDI · Maruti Swift VXi" (labels, never list keys). Every deny is
  told (no quiet window).

### 5. Android (expert)
- `JobsModel` / store: `answer` and `asked_why` per lead. A lead with `answer = needed`: amber card,
  chip, Accept / Deny on the card; a banner "N leads need your answer" on top. Detail: banner,
  everything visible, Call + Directions, Check in replaced by a locked note; bottom bar
  Deny / Accept. After Accept: Check in, "Can't go any more? Call Ops."
- Deny sheet (bottom sheet): text box, "or", hold-to-record mic (MediaRecorder, AAC in MP4,
  mono 32 kbps, stops at 60 s, < 1 s ignored with a hint), play back / delete, "Deny lead" enabled
  when there is text or a voice note. Needs `RECORD_AUDIO` (owner approved the mic in the
  requirement); asked when he first holds the mic; denied → typed reason still works and a link to
  Settings is shown.
- Outbox: new item kinds `answer`. Accept is saved at once and the lead unlocks check-in on the
  phone at once (rule 10). The outbox sends a lead's Accept **before** its check-in (same lead,
  same queue order). Deny: the voice file is registered and fully uploaded first, then the deny is
  sent (after a deny the expert no longer owns the booking, so nothing may wait on it). The lead is
  hidden at once; a strip "1 deny waiting for signal" shows until it is sent.
- Refusals: `TIME_CHANGED` → the lead goes back to "needs your answer" with the new time (a check-in
  queued behind it is held, not lost, and shown as today's refusals are); `NOT_ASSIGNED` → as today;
  `ALREADY_ACCEPTED` → the lead comes back as accepted with "You accepted this lead. Call Ops."
- `Push.kt`: for kinds `assigned` / `ask_again` / `answer_remind` on a lead that waits, buttons Accept · Deny · Open. Accept → a receiver puts the Accept in the
  outbox (WorkManager), updates the notice to "Accepted", no app open. Deny → opens the lead with
  the Deny sheet up. Reminder and time-change pushes use the same buttons.
- Words checker (`android-lead-words` test) covers the new texts.

### 6. Android (Ops) and web (Ops / Admin)
- Shared chip rule in one place per layer (web `src/lib/answer.ts`, Android `OpsCommon.kt`):
  `answer` → text + tone. Shown on Bookings rows, Today board cards and the booking header.
- Unassigned rows and the booking page: the deny box (who, when, reason or a voice player), Assign
  and "Call <expert>" next to it. Voice: `<audio>` / MediaPlayer on the signed link; "Uploading…"
  is impossible by design (§5 uploads first).
- Assign dialog / picker: "Denied this at <time>" under each expert who denied this booking.
- Activity (done with the backend, so nothing reads wrong meanwhile): "Vikrant Singh accepted the
  lead for <slot>", "Vikrant Singh denied the lead · “reason” · Voice note 0:14", "Rescheduled to
  … · expert asked to answer again". The voice player on the deny line comes with the web part.
- Bell: the deny row uses the problem style.

### 7. Voice note clean-up
- `media.tasks.purge_expired`: `audio` assets older than 90 days are purged whatever the booking
  stage (the row stays as `purged`; the timeline line stays).

## Tests (first, per layer)
- Backend: ask on assign / create / API create / date change / time change, not on other edits;
  accept + deny happy paths; every refusal code above; same `client_uuid` twice; deny on an old
  slot is taken, accept on an old slot is refused; check-in refused until accepted; deny puts the
  booking in Unassigned and clears on next assign; reassign to the same expert asks again; Ops
  problem notice once, not mutable; reminder once, not for accepted, not after the slot; voice
  checks (owner, kind, length, booking); purge at 90 days; query-count tests on the list and
  sync endpoints; the new modules join the 100% branch-coverage gate.
- Web: chip rule unit test; deny box with text and with voice; Assign picker note; activity
  words; Playwright: assign → (API accept) → chip turns green; deny → row in Unassigned.
- Android: outbox order (Accept before check-in; voice before deny); offline accept unlocks
  check-in; offline deny hides the lead; refusal handling; Roborazzi for card, detail, Deny sheet
  (empty, recording, recorded), Ops chips and deny box; Robolectric for the push actions; on a
  phone: notification buttons, mic permission, airplane mode.

## Rollout
1. Build in one branch, parts reviewed one by one (backend, web, Android).
2. Publish the new app version first. It treats a missing `answer` as accepted, so it works
   against the old server.
3. Deploy the server. The migration leaves fields null; then run once
   `manage.py ask_open_leads`: every `assigned` booking not started and booked for today or later
   gets `ask()` and one "New lead" push with Accept · Deny (rule 16); older ones count as accepted
   (nobody is pushed about a day gone by). Safe to run twice; logged and audited. Until step 4, an
   expert still on the old app checks in as before (`must_accept`).
4. Raise the minimum app version the same day (publish app workflow, forced update).
5. Staging first: re-seed, run the E2E day script with one deny (text) and one deny (voice).

## Left out (owner said not now)
- Ops alert when an expert doesn't answer; ready-made deny reasons; Slack post; Ops accepting for
  the expert; deny after accept; any stats screen (the data is stored for a Report later).
