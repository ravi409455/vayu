# Plan: experts Accept or Deny their leads before check-in

Asked by Ops; settled with the owner on 2026-12-11 (grill, 21 decisions, then one change the same
day). Prototype approved the same day: `docs/prototypes/booking-acknowledgement.html`.
Status: **planned, not built.**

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
- `Booking` + 4 fields:
  - `asked_at` DateTime null: when the current expert was asked (assign, create with expert,
    date/time change). Null on bookings with no expert.
  - `accepted_at` DateTime null: when the expert's Accept reached the server for the current ask.
    "Waiting for answer" = `stage == assigned and accepted_at is null`.
  - `reminded_at` DateTime null: the 1 h reminder went for the current ask (once only).
  - `last_deny` FK → `LeadAnswer` null: the deny shown on Unassigned; cleared by the next assign.
- New `LeadAnswer` (the history, rule 15): `booking`, `expert`, `answer` (enum `accepted` /
  `denied`), `reason` (text ≤ 500, blank allowed when there is a voice note), `voice` FK →
  `MediaAsset` null, `voice_seconds` small int null, `slot_date`, `slot_time` (the slot the phone
  showed), `answered_at` (phone time), `received_at`, `client_uuid` unique. Index
  `(booking, -received_at)`. A DB check: a deny has reason or voice.
- `MediaAsset.KINDS` + `audio` (one registry entry: allowed types `audio/mp4`, `audio/aac`; max
  1 MB; never in reports, ZIPs or integrations). A voice note belongs to the booking with the
  reserved field key `_deny_voice`, which no form can use.
- Stage rules: `assigned → draft` becomes legal (deny only; the service is the one caller).

### 2. One place that asks (apps/bookings/answers.py, new)
- `ask(b, now)`: sets `asked_at = now`, `accepted_at = reminded_at = None`, `last_deny = None`.
  Called by `services.assign`, `services.create` (when an expert is picked: rule 1, API included)
  and `services.reschedule` / a booking edit that changes `inspection_date` or `inspection_time`
  while the stage is `assigned` (rule 8). Nothing else sets these fields.
- `accept(actor, b, client_uuid, slot, answered_at)` and
  `deny(actor, b, client_uuid, slot, answered_at, reason, voice_id)`: one transaction, booking row
  locked. Same `client_uuid` again → the first result (safe retry). Checks, in order:
  - `NOT_ASSIGNED` (409) "This lead is no longer assigned to you." (as check-in).
  - `INVALID_STAGE` (409) when not `assigned`.
  - accept only: `TIME_CHANGED` (409) "The lead's time changed. Look at the new time and answer
    again." when `slot` is not the booking's current date/time. A deny is taken even for an old
    slot: he said no, Ops should know.
  - accept when already accepted → no change, 200 (a double tap).
  - deny when already accepted → `ALREADY_ACCEPTED` (409) "You accepted this lead. Call Ops if you
    can't go." (rule 7; the phone hides the button, the server enforces it).
  - deny: `REASON_REQUIRED` (400) "Type a reason or record a voice note." when both are empty;
    `INVALID_VOICE` (400) when the asset is not this expert's verified `_deny_voice` audio on this
    booking, or longer than 60 s.
  - Accept: `accepted_at = now`, LeadAnswer row, activity `accepted`, event `lead.accepted`.
  - Deny: LeadAnswer row, `last_deny` = it, `stage = draft`, `assigned_expert = None` (and the
    answer copy, as `assign` keeps it), activity `denied` (reason in the activity changes), event
    `lead.denied`. Goes through `_changed`, so `booking.updated` fires as for any unassign.
- Check-in refuses an unaccepted lead: in `submissions._start`, after `NOT_ASSIGNED`:
  `NOT_ACCEPTED` (409) "Accept the lead before you check in." The phone always sends the Accept
  first (§5), so only an old app or a lost Accept hits it.
- Constants in one place (`answers.py`): `VOICE_MAX_SECONDS = 60`, `VOICE_KEEP_DAYS = 90`,
  `REMIND_BEFORE = timedelta(hours=1)`, `REASON_MAX = 500`.

### 3. API (openapi.yaml)
- `POST /bookings/{id}/answer` (expert, own leads only):
  `{client_uuid, answer: "accept"|"deny", slot_date, slot_time, answered_at, reason?, voice?}` →
  the lead as `sync/jobs` returns it (accept) or `204` (deny).
- `sync/jobs` lead + `answer`: `"needed"` | `"accepted"`, and `asked_why`: `"new"` |
  `"time_changed"` (so the card can say which). A denied lead is no longer the expert's, so it drops
  out as an unassigned lead does today.
- Ops booking list / detail + `answer`: `null` | `{state: "needed", since}` |
  `{state: "accepted", at}`, and `last_deny`: `{by: {id, name}, at, reason, voice: {id, seconds}}`
  or null. Voice plays through the existing file-link endpoint (signed, short-lived link).
- Assign picker: experts list for a booking + `denied_at` per expert (from `LeadAnswer`, one query).
- Activity rows: kinds `accepted`, `denied`, `asked_again` (time change), shown in plain words.
- New error codes added to `apps/platform/error_codes.py` (the table test catches a missing one).

### 4. Notifications (apps/notify)
- New lead (`_new_lead`, unchanged title "New lead · <when>"): push data + `ask=1` → phone shows
  Accept · Deny · Open.
- Time change on an assigned lead (rule 8): replaces today's "Lead time changed" for that case:
  title "Lead time changed · accept or deny", body "<old> → <new>", `ask=1`.
- Reminder: new beat task `answer_reminders` every 5 min: `stage=assigned`, `accepted_at` null,
  `reminded_at` null, slot − 1 h ≤ now < slot → push "Lead needs your answer · <time>", set
  `reminded_at`. At most 200 per run; time limit; safe to run twice (row lock + `reminded_at`).
  Index on `(stage, accepted_at, reminded_at)` partial where waiting.
- Deny → Ops: `lead.denied` added to `PROBLEMS` handling: `to_ops(b, "problem", "<expert> denied ·
  <bid>", body)`; body = reason (first 120 chars) or "Voice note · 0:14", then type · car. Lock
  screen shows the title only. Not mutable (problems never are). Quiet window as other problems
  (10 min, same title), so a flood can't happen but each real deny is told.
- Privacy: no customer name or address in any title (as today). The typed reason is the expert's
  own words; it is in the bell and push body only, never logged (logs carry the booking uuid and
  `has_reason`, `has_voice`).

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
- `Push.kt`: for `ask=1`, buttons Accept · Deny · Open. Accept → a receiver puts the Accept in the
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
- Activity: "Vikrant Singh accepted the lead", "Vikrant Singh denied the lead" + reason / player,
  "Time changed … Expert asked to answer again."
- Bell: the deny row uses the problem style.

### 7. Voice note clean-up
- `media.tasks.purge_expired`: `audio` assets older than `VOICE_KEEP_DAYS` are purged whatever the
  booking stage (the row stays as `purged`; the activity says "Voice note removed after 90 days").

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
   `manage.py ask_open_leads`: every `assigned` booking not started gets `ask()` and one "New lead"
   push with Accept · Deny (rule 16). It is safe to run twice (skips bookings already asked).
4. Raise the minimum app version the same day (publish app workflow, forced update).
5. Staging first: re-seed, run the E2E day script with one deny (text) and one deny (voice).

## Left out (owner said not now)
- Ops alert when an expert doesn't answer; ready-made deny reasons; Slack post; Ops accepting for
  the expert; deny after accept; any stats screen (the data is stored for a Report later).

## Open points for the build (not product questions)
- The booking edit path (`services.update`) can change date/time through the booking form; `ask`
  must run there too. Confirm with a test, not by reading.
- `MediaAsset` initiate checks the field key against the form; the reserved `_deny_voice` key needs
  its own branch there (one place).
