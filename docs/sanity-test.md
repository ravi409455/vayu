# Vayu sanity test (before each release)

Agreed with the owner on 2026-12-11. A rerunnable check of the whole of Vayu on **staging**: every role
(Admin, Ops, Expert), every main flow and its edge cases, the report, rockwell's Slack posts and km, the
9 PM post, pay, and the look in both themes at both widths. It is run after each release reaches staging
and before beta testers get a new build.

## How a run goes

| Part | What | Who | Time |
|---|---|---|---|
| A. CI | backend tests, the web Playwright specs, the Android tests: green on main | CI | none |
| B. Day test | `scripts/e2e-day.sh staging --only e1 --edges`: one expert's real day, then the edge cases | script | ~10 min |
| C. Look sheet | Admin and Ops pages × light / dark × 1280 / 1440 → `web/look-out/index.html` | script, owner looks | ~5 min + a look |
| D. Phone | the owner's phone over wireless adb; offline and reboot on the emulator | Claude over adb | ~45 min |

1. `scripts/sanity.sh` runs A, B and C and writes the run sheet `docs/sanity-runs/<date>.md`, with every
   row below and the automatic results filled in.
2. `scripts/sanity.sh phone` makes the phone part's two test experts (`e2ephone` on the phone, `e2eemu`
   on the emulator), 4 leads for today and one notice. Their logins go in `.sanity-phone` (git-ignored).
   Claude signs in with them over adb and works through the PH and EMU rows, taking a screenshot for each.
3. `scripts/sanity.sh phone-done` deletes the phone part's bookings (so tonight's real 9 PM never sees
   them), ends the notice, makes both experts inactive and deletes the bot's Slack posts about the run.
4. Fill in the rest of the run sheet (Web, Slack and PDF rows by eye); each FAIL gets an F-id under
   *Failures*. Commit the run sheet with the fixes' PR or on its own.

**Clean and repeatable:** no reseed (beta testers' data stays, rockwell's key stays). Each run makes its
own test people and bookings, tagged (`E2E<tag>…` for the day test, `SAN<date>…` for the phone). Every
test login gets a fresh password each run, never printed, and is made inactive at the end. The day test
runs one expert only (`--only e1`), so the 9 PM run never posts a beta tester's day. Slack posts go to
Vayu's real channels (owner, 2026-12-10) and are deleted at the end. Edge-case bookings for tomorrow
are deleted.

**The emulator (set up once):** `avdmanager create avd -n vayu_sanity -k
"system-images;android-35;google_apis;arm64-v8a"` (2 GB RAM, 4 GB disk), then install the staging app from
`https://vayu-staging.carcid.in/api/v1/app/download`. Grant camera and location with `pm grant`, and
file access with `appops set --uid in.carcid.vayu.staging MANAGE_EXTERNAL_STORAGE allow`. For GPS,
`adb emu geo fix` does not reach the app; use the test providers instead:
`cmd location providers add-test-provider gps` (and `fused`), `set-test-provider-enabled … true`,
`set-test-provider-location … --location 28.4950,77.0890`. Go "offline" with `svc wifi disable` and
`svc data disable`, not airplane mode: the emulator's airplane mode turns its GPS off too.

**Never on staging:** a real required update (it would force every beta phone); the app floor is checked
through the API only (UPD-FLOOR). No reseed, no Clappia writes.

**Needs:** `ssh deploy@vayu-staging.carcid.in` and `ssh cidaws2`; `~/DevSpace/rockwell-vayu` (for the
Slack token); `gh` signed in; the owner's phone on wireless adb with the staging app; an Android emulator
(`vayu_small`) with the staging app.

The **How** column says who checks the row: `CI`, `Day test` (filled in by the script), `Look sheet`,
`Phone (adb)`, `Emulator (adb)`, `Web (eye)`, `Slack (eye)` or `PDF (eye)`.

## A. CI

| ID | Step | Expected | How |
|---|---|---|---|
| CI-MAIN | Latest CI run on main | success, on the commit staging runs | CI |

## ROLE — roles, sign-in, permissions

| ID | Step | Expected | How |
|---|---|---|---|
| ROLE-ADD | Admin adds 2 Ops and an expert with home and ₹/km (Users API) | saved; home and rate read back | Day test |
| ROLE-FIRSTPW | A new person's first sign-in | must choose a new password first | Day test |
| ROLE-MENU | Sign in as Admin, then Ops | Admin sees Forms, Library, PDF, Users, Roles, API keys, Notices; Ops never see them | Web (eye) |
| ROLE-ROLES | Admin › Roles: switch one Ops right off, reload as Ops | the page or button is gone; switch back on | Web (eye) |
| ROLE-PHONE-OPS | Ops sign in on the phone | Ops screens (Today, bookings), no expert lead list | Phone (adb) |

## BK — the booking lifecycle

| ID | Step | Expected | How |
|---|---|---|---|
| BK-CREATE | Ops create bookings (PDI, Used Car, EV) and assign | each on the expert's phone, nobody else's | Day test |
| BK-MOVE | A booking given to another expert | leaves the first phone, appears on the second | Day test |
| BK-CANCEL-BEFORE | Customer cancels in the morning | phone shows it Cancelled; no Review, no pay | Day test |
| BK-CANCEL-ARRIVAL | Cancelled on arrival after check-in | counts for km; Review outcome "cancelled on arrival" | Day test |
| BK-STOPPED | Begun, then stopped at the customer | Ops cancel; paid as "cancelled after waiting" | Day test |
| BK-CLONE | A booking made from another's answers | same answers kept | Day test |
| BK-ACK | New lead on the phone | asks Accept or Deny | Day test |
| BK-DENY | Expert denies with a reason | back to Unassigned; Ops see who and why | Day test |
| BK-REASSIGN | Ops give it again | phone asks again | Day test |
| BK-RESCHEDULE | Ops move date and time with a reason | phone shows the new date and time | Day test |
| BK-TAKEOVER | Ops take over a half-done inspection | the phone's copy is refused | Day test |
| BK-GIVEBACK | Ops give it back | the phone's copy is kept again | Day test |
| BK-DENIED-CHIP | The denied booking on web Bookings / Today | small Denied chip; its pop-up shows who, why, when | Web (eye) |
| BK-FILTERS | Ops Today: Date menu, status tabs, answer chips | counts agree with the rows; Today = today | Web (eye) |

## PH — the expert's phone (owner's phone over adb, `e2ephone`)

| ID | Step | Expected | How |
|---|---|---|---|
| PH-SIGNIN | Sign in | lead list shows SAN…01 and SAN…02 only | Phone (adb) |
| PH-PUSH | Lock the phone; Ops assign SAN…01 again from the web | "New lead" on the lock screen within a minute | Phone (adb) |
| PH-APPLINK | Tap "Open in Vayu" on SAN…01's Slack card on the phone | opens the lead in the app, not the browser | Phone (adb) |
| PH-ACCEPT | Accept SAN…01 | answered; Ops see Accepted | Phone (adb) |
| PH-DENY | Deny SAN…02 with a typed reason | gone from the list; web shows Denied (BK-DENIED-CHIP) | Phone (adb) |
| PH-CHECKIN | Check in SAN…01: selfie with plate, GPS, Coming from = Home | sent; #attendance card; km on the Review | Phone (adb) |
| PH-START | Tap Start inspection | the inspection form opens on page 1 | Phone (adb) |
| PH-CAMERA | Photo, video, chassis scan, a gallery-blocked field | camera opens per field default; 4:3 strip saved | Phone (adb) |
| PH-TYPED | A list with "Allow typed answers": type a new value | kept, shown in the PDF | Phone (adb) |
| PH-LOOKUP | A Lookup field | one card per row, long text cut | Phone (adb) |
| PH-WRAPUP | Wrap-up: payment amount, mode, screenshot; Google review; perfume | Submit allowed only when complete | Phone (adb) |
| PH-SUBMIT | Submit | files send; lead becomes Completed | Phone (adb) |
| PH-NOTICE | The urgent notice | push and a card; Got it → Admin's count shows done | Phone (adb) |
| PH-DARK | Profile › Look › Dark (the app's own setting; a new login starts on Light) | leads, a lead, Ready to start, Uploads all readable | Phone (adb) |
| PH-PROFILE | Profile | name, role and login, Look, app settings, Sign out, app version "up to date" | Phone (adb) |

## EMU — the emulator (`e2eemu`), for what would cut the phone's wireless adb

| ID | Step | Expected | How |
|---|---|---|---|
| EMU-OFFLINE | Network off; check in and fill SAN…03, submit | "sending when there is signal"; network on → all sent, Completed | Emulator (adb) |
| EMU-REBOOT | Half-fill SAN…04, reboot the emulator | draft reopens with every answer and photo | Emulator (adb) |
| EMU-UPDATE | Install an older staging build than the floor | forced-update screen; can't start a lead | Emulator (adb) |
| UPD-FLOOR | A build under the floor tries to start a lead | refused 426 APP_TOO_OLD (skipped while the floor is 0) | Day test |

## MF — missing files

| ID | Step | Expected | How |
|---|---|---|---|
| MF-LIST | Phone lost after Submit (files never sent) | stays "submitted"; Ops see the missing list, may finish | Day test |
| MF-FINISH | Ops finish without the files, reason "phone lost" | Completed | Day test |
| MF-SLACK | After the finish | #inspection_completed card still posts | Day test |
| MF-WEB | The Missing files checklist on the web booking | rows, reason pop-up, history line | Web (eye) |

## RV — Ops Review and conveyance

| ID | Step | Expected | How |
|---|---|---|---|
| RV-KM | Each check-in | rockwell writes km to here; newest check-in gets the trip home | Day test |
| RV-KM-LOCKED | Ops try to change km | refused | Day test |
| RV-ADJUST | Approve with an adjustment and no reason | refused | Day test |
| RV-FIX | Ops fix an answer, regenerate | new PDF has the change | Day test |
| RV-FEE | Every Review's fee | base + bonuses + waiting + km × rate + adjustment, to the rupee | Day test |
| RV-SAVE | Review tab on the web: edit, Save strip | saves once, shows the conveyance ₹ after the first save | Web (eye) |

## PDF — the report

| ID | Step | Expected | How |
|---|---|---|---|
| PDF-TEXT | Each inspected booking's PDF | names the booking; mfg date on PDI and EV, not on Used Car | Day test |
| PDF-EYE | Open SAN…01's PDF and one Used Car PDF | cover photo, photos top first, answer colours, no empty pages | PDF (eye) |
| PDF-QR | Scan the QR on the PDF | Vayu's check page says the report is real | PDF (eye) |

## SL — rockwell and Slack

| ID | Step | Expected | How |
|---|---|---|---|
| SL-ATTEND | Each check-in | one #attendance card, no thread | Day test |
| SL-FILL | After Submit | Slack thread saved, cover photo, mfg date, car name cleaned | Day test |
| SL-THREAD | The #inspection_completed thread | details, AI summary, Expert Comments, PDF last (PDI/EV) | Day test |
| SL-EYE | Read SAN…01's card and thread on Slack | wording, links (Car photo, Open in Vayu) work | Slack (eye) |
| SL-CLEAN | End of run | every test post deleted | Day test |

## EOD and PAY — 9 PM and expert pay

| ID | Step | Expected | How |
|---|---|---|---|
| EOD-SUMMARY | 9 PM run for the test expert | day summary: each booking's ₹, Final Payout = sum | Day test |
| EOD-MORNING | A booking cancelled in the morning | not in the day | Day test |
| PAY-EXCEL | "Expert payout" Excel for the day | each row's total and conveyance agree with the Review | Day test |

## FORM — Forms, Library, Designer

| ID | Step | Expected | How |
|---|---|---|---|
| FORM-BUILDER | Builder specs (add, move, publish, rules) | pass | CI |
| FORM-LIBRARY | Library specs (shared sections and fields) | pass | CI |
| FORM-EDIT | Admin: open the PDI form, change one label in a draft, discard | draft saves; discard leaves the live form unchanged | Web (eye) |
| FORM-DESIGNER | PDF Designer: change one text on a page | only that page redraws in about 1 s | Web (eye) |
| FORM-ENTRY | A booking-free Form: add an entry, export | the entry and the Excel row agree | Web (eye) |

## RPT, NOT, KEY — Reports, Notices, API keys

| ID | Step | Expected | How |
|---|---|---|---|
| RPT-SPEC | Reports spec (templates → Excel) | pass | CI |
| RPT-WEB | Ops: Reports › a template › download for today | Excel opens, headers right | Web (eye) |
| NOT-SEND | Urgent notice to the test expert only | reaches 1 person, pushed | Day test |
| NOT-PHONE | The expert's app | gets it | Day test |
| NOT-COUNTS | Seen and done | Admin's counts 1 / 1, nobody waiting | Day test |
| KEY-READ | Read-only key reads a booking | 200 | Day test |
| KEY-SCOPE | Read-only key creates a booking | 403 OUT_OF_SCOPE | Day test |
| KEY-REVOKE | Revoked key | 401 at once | Day test |

## LOOK — themes and widths

| ID | Step | Expected | How |
|---|---|---|---|
| LOOK-SCROLL | Every Admin and Ops page × light / dark × 1280 / 1440 | nothing scrolls sideways | Look sheet |
| LOOK-EYE | Flip through `web/look-out/index.html` | rows on one line, numbers agree, placeholders look unlike values, both themes readable | Look sheet |

## CLEAN — the end of a run

| ID | Step | Expected | How |
|---|---|---|---|
| CLEAN-PEOPLE | Test logins (e2eadmin, e2elook*, e2ephone, e2eemu, the day's people) | all inactive | Web (eye) |
| CLEAN-SLACK | Vayu's 4 channels | no test post left | Slack (eye) |
| CLEAN-PHONE | `scripts/sanity.sh phone-done` ran | the SAN… bookings gone; `.sanity-phone` removed | Phone (adb) |

## Not covered here, on purpose

- The other four experts' days of the full day test (too quick, offline sending, wrong previous booking,
  ₹/km change, after 9 PM, no home): run `scripts/e2e-day.sh` locally (rockwell's test channel).
- TalkBack, largest font, low-end phone, WebKit/Firefox: the manual test of
  [manual-test-2026-11.md](manual-test-2026-11.md); repeat it only when screens change a lot.
- Load: [plan-load-test.md](plan-load-test.md).
