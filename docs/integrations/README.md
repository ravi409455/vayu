# Integration guide

How another system works with Vayu. Two ways, often used together:

| | Who starts it | Use it to |
|---|---|---|
| [Webhooks](webhooks.md) | Vayu calls your URL when something happens | hear about new bookings, stage changes, finished inspections, the PDF |
| [REST API](rest-api.md) | your system calls Vayu with an API key | create and change bookings, read answers, assign, cancel, reschedule |

## A first integration, end to end

1. **Get a key.** An Admin opens Admin → API keys → New key, names it ("CRM"), adds a permission:
   Booking with Create, Read and Update, and copies the key shown once.
2. **Create a booking** from your system:
   `POST /api/v1/ext/bookings` with `{"answers": {...}}` ([details](rest-api.md#create-a-booking)).
   Keep the `id` it returns.
3. **Hear what happens.** The Admin opens Admin → Integrations → New, picks the booking form and
   the `booking.updated` event, enters your URL, adds a header `Authorization: Bearer <a token you
   choose>`, and presses **Test**. Your server receives a `test.ping` ([what arrives](webhooks.md#what-arrives-at-your-server)).
4. When Ops assign the booking or the expert finishes, your server receives `booking.updated`
   with `changed_keys` (for example `["stage", "assigned_expert"]`). Fetch the details with
   `GET /api/v1/ext/bookings/<id>`.
5. Answer every webhook with a 2xx within 10 seconds, and ignore an `X-Vayu-Delivery` you have
   already handled (retries carry the same one).

## Errors

The REST API answers every refusal with `{"code", "detail", ...}`; the codes are listed in
[error-codes.md](../error-codes.md). Webhook failures are shown to the Admin in the delivery log with
a reason code (`http_500`, `timeout`, `connection_error`, `missing_path_value`, `blocked_address`,
`retries_exhausted`, …).

## Versioning and changes

- Everything is under `/api/v1`. There is one version today.
- Fields can be **added** to answers and webhook bodies at any time: ignore keys you do not know.
- A change that removes or renames something, or changes a type, is caught in CI by comparing the
  OpenAPI file with the previous one (`oasdiff`); it can only land when marked as deliberate, and
  it is then listed in the changelog below. There is no fixed notice period yet: before launch
  there are no outside consumers; agree one with each integrator before going live.

## Changelog

| Date | Change |
|---|---|
| 2026-12-10 | New `DELETE ext/entries/{ref}` (needs Delete on the entry's form): removes an entry of a form filled on its own for good, its files too, like the web's Delete (`204`; switched-off form `409 ENTRY_FORM_OFF`). Delete can now be given on those forms. |
| 2026-12-10 | Choice answers may be sent as the option's word in any letter case (`"Audi"` for `audi`); Vayu saves the key, any other word is refused as before. New `GET ext/forms/{id}`: the form's questions in the key's scope with their type and options (key and word). |
| 2026-12-10 | API keys hold permissions per form (and for the user list): Create, Read, Update, Delete; any write includes Read. Field lists, `allow_delete` and `allowed_actions` are gone: a key reads and writes every field of its forms, booking actions need Update on Booking, `DELETE` needs Delete. A missing permission is `403 OUT_OF_SCOPE`; API keys no longer answer `ACTION_NOT_ALLOWED`, `INVALID_ACTIONS` or `INVALID_TOGGLE` (`DELETE_NOT_ALLOWED` stays, for a booking that may not be deleted at all). Each form offers only the permissions it has an API for (Delete: Booking only; Users: Read only). A bulk call without Update is refused as a whole (`403`). `POST ext/forms/{id}/entries` on a form that is not filled on its own: `404 NOT_FOUND`. Scope shape: `{"forms": {"booking": ["read", "update"]}, "users": ["read"]}`. |
| 2026-12-10 | `POST ext/bookings/{ref}/report` now waits for the PDF (up to 60 s) and answers `200 {"status": "ready", "revision", "pdf_url"}`, or `202 {"status": "making"}` to ask again; a current PDF is not made again; new `502 REPORT_FAILED`. New webhook value `result.text`: the whole inspection as the report reads it (sections, question: answer; only what Ops may see and the rules show; no files), for an AI summary. |
| 2026-12-09 | New `PUT ext/bookings/{ref}/inspection/files/{key}` (a photo straight into a photo question of the submitted inspection; the body is the image) and `POST ext/bookings/{ref}/report` (make the report again). |
| 2026-12-09 | `{{value \| label}}` sends an answer as people read it (choice label, list item or person name, dd-mm-yyyy; `result.defects` as question labels). New job values: `job.late_minutes`, `job.late`, `job.duration_minutes`, `job.min_minutes`, `job.too_quick` (as Ops see them on the booking) and `job.link` (the booking page). |
| 2026-12-09 | New question type **Lookup** (docs/plan-lookup-field.md): its answer is `{"id", "label", "copied"}` (the picked entry: a booking's id for booking, check-in, inspection and wrap-up sources); `{{x \| label}}` sends the label. The seeded check-in asks "Coming from" and, for a previous booking, "Previous booking". |
| 2026-12-09 | New `GET` / `PATCH ext/bookings/{ref}/review` (read and write Ops' Review questions in scope). The photo put refuses a file that is not a picture (`400 INVALID_MEDIA`) instead of answering `status: failed`; `CANNOT_REGENERATE` carries the booking's `stage`. |
| 2026-11-29 | New read-only `GET ext/forms`, `ext/forms/{id}/submissions` (by date, ≤ 31 days; check-in rows carry `checked_in_at`, `day`, `last_of_day`) and `ext/users` (needs `"users": true` in the key's scope). A key's scope may now hold the Check-in and Wrap-up forms. |
| 2026-11-26 | `GET ext/bookings/{ref}/inspection` reads the same inspection `PATCH` writes (the counted one; before any submission the running draft; nothing during a conflict). **Keys made before 2026-11-25 have no booking actions** (`allowed_actions` is empty): an Admin ticks assign / cancel / reschedule / change type on the key, or a PATCH that moves the date or the expert is refused with `ACTION_NOT_ALLOWED`. |
| 2026-11-25 | OpenAPI: list operations renamed `*_list` (`api_keys_list`, `integrations_list`, `ext_bookings_list`, `pdf_shared_list`), `ext_bookings_action`, `verify_media_retrieve`; field types filled in where they showed as `string` (for example `locked` is a boolean). No request or response changes. |
| 2026-11-25 | One error body for every refusal (`code`, `detail`); one pagination (`page_size` up to 200); stage and status fields documented as enums; API-key action flags (`allowed_actions`). |
| 2026-11-24 | Webhooks: one event per integration and a request designer (method, URL, query, headers, Standard or Custom body). The signature header `X-Vayu-Signature` and per-integration secrets were removed: use a token header. |
