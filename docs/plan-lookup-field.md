# Lookup question type: the contract (server, web, Android)

Status: **building 2026-12-09** (prototype approved: https://claude.ai/artifact/7o2gVUPgdd9tCteZFB6bjE;
requirements: [plan-clappia-coexistence.md](plan-clappia-coexistence.md) §2.3). First use: the
check-in's "Previous booking".

## Config (`type: "lookup"`)

```json
{"source": "start",
 "show": ["booking.booking_id", "booking.customer_name", "booking.address", "start.checkin_time"],
 "copy": ["booking.booking_id", "booking.customer_name", "booking.address", "start.checkin_time"],
 "rules": [{"op": "same_person"}, {"op": "same_day"}, {"op": "before"},
           {"op": "equals", "ref": "booking.city", "value": "delhi"},
           {"op": "equals_field", "ref": "booking.city", "field": "city"}],
 "once": true,
 "order": "newest"}
```

- **source**: a form key. Its *entries*:

  | source | an entry is | by | at |
  |---|---|---|---|
  | `booking` | a booking | who created it | created |
  | `start` (Check-in) | an inspection that checked in | its expert | its `checkin_time` |
  | a custom form's key | a submitted inspection of it | its expert | submitted |
  | `end` (Wrap-up) | a submitted inspection | its expert | submitted |
  | an entry form's key | a submitted entry | who created it | submitted |

  Not the Review (Ops' own judgement, never an expert's list).
- **show** (1–4) and **copy** (0–8): refs into the entry: `booking.<key>`, and for inspection sources
  `start.<key>` / `inspection.<key>` / `end.<key>`; for an entry form `entry.<key>`. `show`: text
  answers only. `copy` may also name a **photo** question: its photos' ids as they were at the pick
  (owner, 2026-12-09: the ids, not new files). They stay the picked booking's photos: its access,
  "hide from customer" and retention apply (purged there, they show as removed here); a retake
  there does not change them. Shown here as thumbnails, view only; never in this booking's report
  or ZIPs.
- **rules**, all must hold. *This entry* is the one being filled: its person is the expert of the
  inspection (check-in, inspection, wrap-up), the creator of the booking or entry; its time is the
  check-in's `checkin_time`, else its submit or create time, else now.
  - `same_person`: the entry's *by* is this entry's person.
  - `same_day`: the entry's *at* is on this entry's day (India time).
  - `before`: the entry's *at* is earlier than this entry's time.
  - `equals`: the entry's `ref` equals `value`; `equals_field`: equals this form's `field` answer.
- **once**: an entry another answer of this question already picked is not listed (the current
  answer always is). **order**: `newest` (default) or `oldest`, by *at*.
- The entry being filled is never listed.

## Answer

`{"id": "<the entry's id: the booking's id for booking, check-in, inspection and wrap-up sources (one entry per booking, its newest inspection); the entry's id for an entry form>", "label": "AA30041 · Rohit Sharma · …", "copied": {"booking": {"customer_name": "…"}, "start": {"selfie": ["<photo id>"]}}}`:
`label` is the `show` values joined with " · "; `copied` holds the `copy` refs by part.

- **Logic** (owner, 2026-12-09): this form's rules and formulas read a copied answer like any answer.
  A display or required condition uses `start.previous_booking.copied.booking.customer_name`; a
  Calculation `{start.previous_booking.copied.booking.km}`. The builder lists them as "Previous
  booking · Customer name". Photos stay out of logic.

- The **server works `label` and `copied` out** from the entry when the answer is new or changed; an
  answer sent back unchanged keeps what it holds (copied at the pick, never changed after).
- The **server checks the rules** (not `once`) for this entry's person and time: a picked entry
  outside them is refused (`INVALID_OPTION`), so nobody copies another expert's customer. `once` is
  left to rockwell's day check: two offline check-ins may pick the same booking; rockwell writes the
  Problem note and Ops fix it with the usual Edit.
- Integrations, the read API, exports and the PDF see the whole answer; as text it is the `label`.

## Where the list comes from

- **Web** (builder preview, Ops editing): `GET /api/v1/fields/{id}/lookup?for=<inspection|booking|
  entry id>`, `[{"id", "label", "copied", "at"}]`, built for that entry's person and time.
- **Web, the expert filling in** (the web check-in, before the inspection exists; owner, 2026-12-11):
  `POST /api/v1/bookings/{id}/lookup` `{"part", "key", "answers"}` (POST, so answers never go in a
  URL), `[{"id", "label", "copied", "at"}]`. Built for the caller at the check-in time (the one
  sent, else their inspection's, else now), from their own entries only whatever the rules (as the
  phone). A Lookup hidden from them is 404; answers hidden from experts are left out of the words and
  the copies, even when hidden after the Lookup was published. The page asks again only when the
  check-in time or an answer a rule compares with changes (once typing stops).
- **Android**: always from the phone's own data (its jobs and entries), the same rules, offline.
- **Old apps** show an unknown type read-only; a check-in form with a Lookup needs the new app
  (forced update with the release).
