# REST API for other systems

Part of the [integration guide](README.md). Code: `backend/apps/integrations/ext_views.py`.

## Authentication

An Admin makes a key in Admin → API keys. The full key (`vk_<8 hex>_<secret>`) is shown **once**;
Vayu keeps only its hash and the 8-character prefix. Send it on every call, either way:

```bash
curl -H "Authorization: Api-Key vk_1a2b3c4d_xxxxxxxx" https://vayu.example.com/api/v1/ext/bookings
curl -H "X-API-Key: vk_1a2b3c4d_xxxxxxxx" https://vayu.example.com/api/v1/ext/bookings
```

A wrong or revoked key answers `401`. Revoking is immediate. Keys work only on `/api/v1/ext/*`; a
signed-in web session does not.

## What a key may do

Each key holds **permissions**, chosen by the Admin: one per form, and one for the user list.
Each permission is any of **Create**, **Read**, **Update** and **Delete**; Create, Update and
Delete include Read. Within a form a key reads and writes every field. In the API:
`{"forms": {"booking": ["read", "update"], "pdi": ["read"]}, "users": ["read"]}`.

- **Read**: list and open the form's records (`GET`).
- **Create**: add new ones (`POST`), choosing the expert of a new booking too.
- **Update**: change them (`PATCH`, bulk, a photo `PUT`, the report call), and on the booking
  form the booking actions: `assign`, `cancel`, `reschedule`, `change-type`.
- **Delete**: remove them (`DELETE`; audited).

Each form offers only what it has an API for (an Admin cannot give more):

| Form | Permissions |
|---|---|
| Booking | Create, Read, Update, Delete |
| A form filled on its own (entries) | Create, Read, Update, Delete (`DELETE ext/entries/{ref}`: gone for good, files too; audited) |
| An inspection form (PDI, Used Car, EV…), the Review | Read, Update |
| Check-in (`start`), Wrap-up (`end`) | Read |
| Users | Read (the user list, experts' home location and travel rate included) |

Anything else answers `403 OUT_OF_SCOPE`: "This key may not update the Booking form; an Admin can
give it Update on it." A form the key has no permission on at all is not named ("This key may not
use that form."). A form switched off stays on a key that has it, but cannot be given anew.

Writes made with a key follow the same rules as the web app (validation, stages, audit log) and fire
the same webhooks.

### Choice answers: the option's key or its word

A choice question (single choice, multiple choice, list such as city or car) stores the option's
**key** (`audi`, `ok`, `delhi`). A write may send the key or the option's **word** as people read
it, in any letter case (`"Audi"`, `"AUDI"`): Vayu saves the key. A word that is no option is
refused with `400` (`INVALID_OPTION`), unless the question allows typed answers, where it is kept
as typed. A person question takes the user's `id` (`GET ext/users`). `GET ext/forms/<id>` lists
each question's options (key and word).

## Finding a booking

Every `<ref>` below is the booking's internal id (a UUID, preferred) or its Booking ID
(`SA37926`, any letter case).

## Calls

### List bookings

`GET /api/v1/ext/bookings?stage=&type=&city=&search=&page=&page_size=`

`stage`, `type` (inspection type) and `city` match exactly; `search` matches part of the Booking ID.

```json
{"count": 132, "next": "https://vayu.example.com/api/v1/ext/bookings?page=2", "previous": null,
 "results": [
  {"id": "9c0e6a52-3f0b-4c1d-8f53-1e2a7b9d4c10", "booking_id": "SA37926", "stage": "assigned",
   "inspection_type": "pdi", "assigned_expert": 14, "row_version": 3,
   "created_at": "2026-11-24T09:12:44.120000+05:30",
   "data": {"booking_id": "SA37926", "city": "delhi", "inspection_date": "2026-11-27",
            "inspection_time": "15:30", "customer_name": "Asha", "...": "..."}}]}
```

`data` holds every booking field.

### Create a booking

`POST /api/v1/ext/bookings` with `{"answers": {...}}` (booking form field keys):

```bash
curl -X POST https://vayu.example.com/api/v1/ext/bookings \
  -H "Authorization: Api-Key $KEY" -H "Content-Type: application/json" \
  -d '{"answers": {"booking_id": "SA37926", "customer_name": "Asha", "customer_phone": "9876543210",
       "address": "12 MG Road", "city": "delhi", "inspection_date": "2026-11-27",
       "inspection_time": "15:30", "inspection_type": "pdi", "car_make_model": "maruti_victoris"}}'
```

Answers `201` with the booking (the same shape as a list row). Invalid answers:
`400 INVALID_ANSWERS` with `errors` (`{field: code}`) and `messages` (`{field: words}`).

### Read, change, delete one booking

- `GET /api/v1/ext/bookings/<ref>`: the booking.
- `PATCH /api/v1/ext/bookings/<ref>` with `{"answers": {...}, "row_version": 3}`. Send the
  `row_version` you read to be told if someone changed it since (`409 STALE_BOOKING`, with
  `changed_by`, `changed_at`, `changed_keys` and the current `row_version`). Without
  `row_version` the last write wins.
- `DELETE /api/v1/ext/bookings/<ref>`: `204`; needs Delete on Booking; audited.

### Actions

`POST /api/v1/ext/bookings/<ref>/<action>`; each needs Update on Booking:

| Action | Body |
|---|---|
| `assign` | `{"expert": 14}` (an active expert's user id; also reassigns) |
| `cancel` | `{"reason": "on_arrival"}` (a key of the cancel reasons list) |
| `reschedule` | `{"date": "2026-11-28", "time": "11:00", "reason": "customer_request"}` |
| `change-type` | `{"inspection_type": "ev"}` (only before the expert starts) |

Answers the booking. An unknown action: `404 UNKNOWN_ACTION`.

### Many changes at once

`POST /api/v1/ext/bookings/bulk` with 1 to 100 items. Each item is a PATCH on its own: one that
fails does not stop the others, and nothing of a failed item is saved.

```json
{"items": [{"ref": "SA37926", "answers": {"city": "gurgaon"}},
           {"ref": "SA00000", "answers": {"city": "gurgaon"}}]}
```

```json
{"results": [{"ref": "SA37926", "ok": true, "booking": {"id": "9c0e…", "...": "..."}},
             {"ref": "SA00000", "ok": false,
              "error": {"code": "NOT_FOUND", "detail": "Booking not found."}}],
 "failed": 1}
```

Each changed booking fires its own webhook.

### The inspection

- `GET /api/v1/ext/bookings/<ref>/inspection`: the latest inspection,
  `{"id", "status", "row_version", "data"}` (Read on the inspection form). No inspection yet: `404 NO_INSPECTION`.
- `PATCH /api/v1/ext/bookings/<ref>/inspection` with `{"answers": {...}, "row_version"?}` changes
  the submitted inspection (an Ops-style edit; Update on the form). Not submitted yet: `409 NOT_SUBMITTED`; a stale
  `row_version`: `409 STALE_INSPECTION`.
- `PUT /api/v1/ext/bookings/<ref>/inspection/files/<field key>` with the photo itself as the body
  (`Content-Type: image/jpeg`, `image/png`, `image/webp` or `image/heic`, at most 25 MB) puts it
  into a photo question of the submitted inspection, as Ops' upload does: checked and given
  previews like any upload, the report goes out of date. A full question has its last photo
  replaced (kept as history). The file is checked before it goes in:
  `201 {"id", "field_key", "replaced", "status": "verified"}`; a file that is not a picture Vayu
  can read: `400 INVALID_MEDIA`, and nothing changes. Not submitted yet:
  `409 NOT_SUBMITTED`; not a photo question: `400 WRONG_KIND`; another type: `400 INVALID_CONTENT_TYPE`; too big:
  `400 TOO_LARGE`.

- `POST /api/v1/ext/bookings/<ref>/report` gives the report with today's answers and its link,
  making it again first when it is out of date (as Ops' Regenerate does: one new PDF, one
  `pdf.ready`). Needs Update on the booking's inspection form; the link opens the whole PDF, so
  give a key this only when the receiver may read whole reports. The call waits for
  the PDF up to 60 s:
  - `200 {"status": "ready", "revision", "pdf_url"}`: the PDF is current. A current PDF is
    returned as it is, and a render already asked for is waited for, never asked twice.
  - `202 {"status": "making"}`: not ready yet (or two callers are already waiting); ask again a
    little later (rockwell: every 20 s).
  - `409 CANNOT_REGENERATE` with the booking's `stage`: not completed yet (a booking completes
    when its last file arrives; ask again later), a conflict, or photos removed by retention.
  - `502 REPORT_FAILED`: the PDF it asked for failed; Vayu tries again by itself (Ops get the
    alert), so do not ask in a loop.

### The Review

Ops' Review of a booking (Read on the Review form; Update to write it).
- `GET /api/v1/ext/bookings/<ref>/review`: `{"open", "row_version", "data"}`, `data` is every
  Review answer (Approved? among them). `open` is false until the
  expert checks in.
- `PATCH /api/v1/ext/bookings/<ref>/review` with `{"answers": {...}, "row_version"?}` writes
  those questions as the Review tab saves them: checked, Calculations worked out again, logged in
  the booking's activity. Before the check-in:
  `409 REVIEW_NOT_OPEN`; during a conflict: `409 CONFLICT_OPEN`; a stale `row_version`:
  `409 STALE_REVIEW`; a wrong answer: `400 INVALID_ANSWERS`.

### Forms and their submissions (read only)

- `GET /api/v1/ext/forms`: the forms the key may read, `[{"id", "key", "name", "type",
  "inspection_type", "is_active"}]`. Use it to find, say, the Check-in form's `id`.
- `GET /api/v1/ext/forms/<id>`: that form's questions (Read on it), as its latest
  published version has them: `{"id", "key", "name", "type", "version", "questions": [{"key",
  "label", "type", "section", "required", "options"?}]}`. `options` (`[{"key", "label"}]`) is
  there for choice questions: the question's own options, a list's live items, or the inspection
  types for an inspection-type question.
- `GET /api/v1/ext/forms/<id>/submissions?from=YYYY-MM-DD&to=YYYY-MM-DD[&expert=<user id>]`:
  the form's submissions on those days (India time, both days included, **at most 31 days**),
  oldest first, in pages. Bad or missing dates: `400 INVALID_RANGE`.

  | Form type | One row is | Its day |
  |---|---|---|
  | `booking` | a booking | when it was created |
  | `start` (Check-in) | a check-in, whatever happened after it (`draft`, `submitted`, `released`) | the check-in time |
  | `custom` (an inspection form) | a submitted inspection | when it was submitted |
  | `end` (Wrap-up) | a submitted inspection's wrap-up | when it was submitted |
  | `review` (Ops' Review, expert pay) | a booking's Review | the booking's inspection date |

  Each row has `booking` (`id`, `booking_id`, `stage`, `inspection_type`), `expert`
  (`id`, `name`), `data` (the answers) and `files` (each photo, video, file or signature
  field: links that work for 7 days). Inspection rows add
  `inspection` (`id`, `status`), `submitted_at` and `unverified_time` (the phone's clock was not
  trusted). Review rows add `inspection_date`, `last_edited_at` and `form_version`; their
  `expert` is the booking's expert. Check-in rows add:

  ```json
  {"checked_in_at": "2026-11-20T04:00:00Z", "day": "2026-11-20", "last_of_day": true,
   "client_time": "2026-11-20T09:30:00+05:30", "server_time": "2026-11-20T04:00:02Z",
   "data": {"selfie": ["…"], "checkin_gps": {"lat": 12.97, "lng": 77.59, "accuracy": 8}, "checkin_time": "…"},
   "files": {"selfie": ["https://…"]}}
  ```

  - `checked_in_at` is when the expert checked in: the phone's time, never later than when it
    reached Vayu, and Vayu's time when the phone's clock is not trusted. `day` is its India date.
  - `last_of_day`: after **9 PM** India time, `true` on the expert's latest check-in of that day
    and `false` on the others; `null` before 9 PM (not known yet: more leads can come).
  - **Past days can change.** A late job or a phone that was offline can add a check-in after
    9 PM, even days later, and `last_of_day` moves to it. Read the whole period again just
    before you pay.

### Users (read only, needs Read on Users)

`GET /api/v1/ext/users[?role=expert]`: every user, deactivated ones too (old check-ins still name
them): `{"id", "name", "role", "phone", "is_active"}`; experts also `"home": {"lat", "lng"} | null`
and `"travel_rate"` (₹ per km) `| null`. These are the **current** values: save the rate you paid
with on your side, because a later change applies when older days are read again.

## Pagination

Lists are pages: `{count, next, previous, results}`, 50 rows by default, `page_size` up to 200.
Follow `next` until it is `null`. A page past the end answers `404 NOT_FOUND`.

## Errors

Every error has the same body:

```json
{"code": "OUT_OF_SCOPE", "detail": "This key may not update the Booking form."}
```

Key your handling on `code`; `detail` is English for people. A field problem in the request shape
is `400 INVALID` with `fields`. Every code, its HTTP status and meaning is in
[error-codes.md](../error-codes.md), made from the code by a test, so it is always complete.

## Limits

There is **no rate limit per API key** (decided; see `docs/plan-quality.md`). A key that misbehaves
or leaks is revoked by an Admin, which takes effect on the next request.

## Machine-readable description

The OpenAPI file is `backend/openapi.yaml` in the repository; a signed-in Admin can also open it at
`/api/v1/schema` and browse it at `/api/v1/docs` (Swagger UI). Every operation tagged `ext` is part
of this API.
