# Plan: read-only API for an outside program (expert day, travel allowance)

Agreed with the owner on 2026-11-29 (grill-me, then two review rounds, the first against
`docs/engineering-standards.md`). Status: **built** (one PR, 2026-11-29).

## Why
The company pays experts a travel allowance: home → 1st booking → 2nd … → last booking → home,
km × the expert's rate. An outside program will do the distance and money maths. Vayu only
**collects** the data and lets that program **read** it.

The hard part — "which booking is the expert's last today?" — cannot be known live, because leads
keep coming. Rule agreed: after **9 PM** the expert's latest check-in that day is the last one.

## What exists today (unchanged)
- Every check-in is a submission of the shared Check-in form (type `start`). Its `checkin_gps`
  field ("Current Location") is **required** and filled in by the phone automatically, so every
  check-in carries a location. Stored in `Inspection.answers["start"]`.
- Each `Inspection` has the expert, `client_started_at` (phone time), `created_at` (server time)
  and `unverified_time` (phone clock not trusted). A redone or reassigned booking has one
  inspection per check-in.
- API keys and an outside API (`ext/bookings…`) already exist, each key limited to the forms and fields an Admin ticks (booking and inspection forms only).

## The rules agreed with the owner
1. **Home and rate on experts.** Two new things on a user, **only for experts**, on the user page:
   *Home location* (pasted as `12.9716, 77.5946`, e.g. from Google Maps) and *Travel rate*
   (₹ per km, e.g. `4.50`). A new permission **"See expert home and travel rate"** decides who sees
   them: Admin always; any other role only if an Admin grants it on the Roles page (off by
   default). Only an Admin changes them (it needs `users.manage` too). Experts never see their own.
   **Current values only**: no history; the outside program keeps its own if it needs one.
2. **API keys: the ones that already exist** (Admin → API keys, `integrations/apikeys.py`,
   `ext/…` endpoints, `docs/integrations/rest-api.md`): shown once, stored as a hash, revocable,
   every call logged and audited. A key reads only the forms it has ticked; to read everything the
   Admin ticks every form with all fields. The users list is one more tick on the key, off by
   default.
3. **Submissions API.** Give a form id, get that form's submissions, filtered by date, paged.
   Raw answers: we do **not** work out order in the day, "came from", distance or money.
4. **Users API.** Every user, **including deactivated ones** (last month's check-ins still name an
   expert who has since left): id, name, role, phone, active; experts also home location and rate.
5. **Last of the day (Check-in rows only).** `last_of_day` is worked out each time the API is
   called: `true` if this is the expert's latest check-in on that date and it is past 9 PM of that
   date; `false` if a later check-in exists that day; `null` ("not known yet") before 9 PM.
   No 9 PM job: a check-in that arrives after 9 PM (late job, offline phone) moves the flag by
   itself on the next read.
6. "That day" = the India (IST) date of the check-in time: the **same moment the booking already
   stores as `arrived_at`** (`timing.moment`: the phone's time, never later than the server got
   it; the server's time when the clock is not trusted or the phone sent none). One rule, not a
   second copy. Limit: an untrusted-clock check-in from a phone that was offline lands on the day
   it reached the server.
7. **Every** check-in counts, including ones whose booking was later released or cancelled (the
   expert still travelled). Each row says what happened (`inspection_status`, booking `stage`).
8. Fields marked "Hide from customer" are included (company tools; the same rule as integrations).

## Design

**Review finding (2026-11-29, while building):** API keys, the Admin key page and an outside
API (`ext/bookings…`) already exist, with a per-form scope. The first drafts of this plan made a
second key system. Everything below **reuses** them: no new key model, page or sign-in.

### Data
- `accounts.User`: `home_lat`, `home_lng` (`DecimalField(9, 6)`, null), `travel_rate`
  (`DecimalField(7, 2)`, null).
  - Permission `users.travel` "See expert home and travel rate" in `catalog.py`
    (group Users, grantable, off for Ops and Expert by default).
  - `UserSerializer` returns and accepts the three fields only when the caller has
    `users.travel`; for anyone else (and with no request: sign-in, `auth/me`) they are neither
    returned nor writable (§2e).
  - Both coordinates or neither; lat −90…90, lng −180…180; rate 0…10 000. Only for experts
    (`VALIDATION_ERROR` otherwise); a role change away from expert clears them.
  - Audit: a change writes `user.travel_change` ("Changed home or travel rate", never the values).
- `bookings.Inspection.checked_in_at` (indexed) = `b.arrived_at` as `_start` sets it, when a
  check-in is used. The booking's `arrived_at` is cleared on release and overwritten by the next
  check-in, so each check-in keeps its own copy. Set once, never changed. Old rows: a data
  migration copies the booking's `arrived_at` to its newest check-in, others get `created_at`.

### The key's scope (existing `ApiKey.scope`)
- `scope.forms` may now also hold the **Check-in** and **Wrap-up** forms (today only booking and
  inspection forms), in the API and on the Admin key page.
- New `scope.users: true` — "Can read the user list (with expert home and travel rate)". Off by
  default; audited with the key's other changes.

### New endpoints (`ext/…`, API key, read only)
- `GET ext/forms` → the forms the key may read: `id`, `key`, `name`, `type`,
  `inspection_type`, `is_active`.
- `GET ext/forms/{id}/submissions?from=YYYY-MM-DD&to=YYYY-MM-DD[&expert=<id>][&page=]` — dates
  IST, both required, at most **31 days**, oldest first, the usual pages (50, `page_size` ≤ 200).
  A form outside the key's scope: `OUT_OF_SCOPE`; bad dates: `INVALID_RANGE`.
  | Form type | A row is | Its date |
  |---|---|---|
  | booking | a booking | created |
  | start (Check-in) | a check-in, any status (draft, submitted, released) | `checked_in_at` |
  | custom (inspection) | a submitted inspection of that form | submitted |
  | end (Wrap-up) | a submitted inspection's wrap-up | submitted |

  Every row: `booking` (`id`, `booking_id`, `stage`, `inspection_type`), `expert` (`id`, `name`),
  and for inspection rows `inspection` (`id`, `status`), `client_time`, `server_time`,
  `unverified_time`, `form_version`. `data` = the answers, only the key's fields. Photo, video,
  file and signature answers stay the stored file ids plus `files: {field: [7-day links]}`.
  Check-in rows add `checked_in_at`, `day` and `last_of_day` (rule 5).
  Fixed number of queries per page; a query-count test.
- `GET ext/users[?role=expert]` (needs `scope.users`) → every user, deactivated included: `id`,
  `name`, `role`, `phone`, `is_active`; experts also `home: {lat, lng} | null`, `travel_rate`.
  Paged.

### Fix carried from PR 79 (merged)
`checkin.late_minutes` (`integrations/values.py`) works out the check-in time itself and uses the
phone's time even when it is ahead of the server, so it can differ from the booking's late minutes
Ops see. Use `insp.checked_in_at` (one rule, `timing.moment`). Test: phone ahead → same minutes.

### Web
- User page (only with `users.travel`), experts only: "Home location" (one text box
  "lat, lng", with an "Open in Google Maps" link) and "Travel rate (₹ per km)".
- Admin → API keys: the Check-in and Wrap-up forms appear in the form list; a tick "Can read the
  user list (with expert home and travel rate)".

### Docs
`docs/integrations/rest-api.md` (the two endpoints, an example check-in row, the last-of-day rule,
the 31-day limit, "past days can change"), its change log in `README.md`, `docs/guides/admin.md`,
REQUIREMENTS, openapi, error codes.

## Tests
- Home/rate: Admin sees and sets; Ops without `users.travel` neither see nor set; Ops granted it
  do; not on sign-in or `auth/me`; only experts; half a location or out of range refused; cleared
  on a role change; audit row.
- `checked_in_at`: equals `arrived_at` at Start; kept after a release and a second check-in; the
  data migration fills old check-ins.
- Scope: Check-in / Wrap-up forms accepted; `users` tick; a key without the form → `OUT_OF_SCOPE`;
  without `users` → `OUT_OF_SCOPE`; field scope respected (superseded 2026-12-10: per-form Create/Read/Update/Delete, no field lists); a person's login on `ext/` → 401.
- Submissions for each form type; IST date filter; 31-day limit; paging; file links; query count.
- `last_of_day`: before 9 PM null; after 9 PM the latest true, others false; a later check-in
  moves it; a released booking's check-in still counts; just after midnight = the new day.
- `checkin.late_minutes` with the phone ahead of the server = the booking's.
- Users: a deactivated expert listed; home/rate only for experts.

## Security
A key ticked for every form and the users list reads: every customer's name, phone and photos, and
every expert's phone and home. The owner accepted this. To limit the harm: the key is shown once
and stored only as a hash, can be revoked at once, reads only what is ticked, and
every call is logged with the key's prefix (the existing `api_key.used`). The owner keeps a copy in Phase (`vayu` →
Production → `READ_API_KEY_<name>`) and hands it to the outside program by a one-time secret
link, never by chat or email.

## What the outside program must know (in rest-api.md)
- **Past days can change.** `last_of_day` is worked out on every read: an offline phone that syncs
  late, or a late job, moves it — even days later. Read the whole period again just before paying.
- **Home and rate are current values only.** A rate changed on the 20th applies to every day when
  read later. Save the values you paid with on your side.

## Not in this plan
Distance, money, order in the day, "came from", a dated history of home/rate, a map picker,
pushing the data (integrations), a rate limit per key (none, decided in `docs/plan-quality.md`) — all can come later if asked.
