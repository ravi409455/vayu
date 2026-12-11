# API error codes

Every error response has the same shape (F-160):

```json
{"code": "STALE_BOOKING", "detail": "Someone changed this booking since you opened it.", "...": "extra keys some codes add"}
```

- `code` is stable; key your handling on it. `detail` is English for people.
- A field error (`INVALID`) also has `fields`: `{"field": ["what is wrong"]}` (the old top-level field keys stay for older clients).
- Refused answers (`INVALID_ANSWERS`) carry `errors` `{key: code}` and `messages` `{key: words}`.
- A stale edit (`STALE_BOOKING`, `STALE_INSPECTION`) carries `changed_by`, `changed_at`, `changed_keys`, `row_version`.

Alert codes on a booking (`alerts[].code`, not errors): `TYPE_CHANGE_REJECTED`, `CONFLICT_TWO_EXPERTS`,
`RELEASED_DRAFT_ARRIVED`, `LATE_WORK` (offline work on a form switched off, a form version replaced after
the start, or an app version too old since), `FORM_VERSION_REFUSED`.

This table is made from the code (`apps/platform/error_codes.py`); a test fails when it is out of date.
Regenerate: `uv run python -c "from apps.platform.error_codes import table; print(table())"`.

<!-- table -->
| Code | HTTP | Meaning |
|---|---|---|
| `ADMIN_ONLY` | 403 | Only an Admin can manage Admin users. |
| `ADMIN_ROLE_LOCKED` | 400 | The Admin role always has full access. |
| `ADMIN_USE_WEB` | 403 | The app is for Ops and experts. Admins use the web. |
| `ALREADY_ACCEPTED` | 409 | You accepted this lead. Call Ops if you can't go. |
| `ALREADY_LINKED` | 409 | This item is already linked to the library. |
| `ALREADY_STARTED` | 409 | The expert has started; force-release the booking first. |
| `ALREADY_SUBMITTED` | 409 | Ops took this inspection over. |
| `APP_TOO_OLD` | 426 | Update the app to start new leads. |
| `ARCHIVED` | 409 | This library item is archived. |
| `ASKED_AGAIN` | 409 | Ops gave you this lead again after your deny. Look at it and answer again. |
| `AUTHENTICATION_FAILED` | 401 | The token or key is not valid. |
| `BAD_FILTER` | 400 | Choose one of the question's answers. |
| `BAD_ORIGIN` | 403 | Sign in from the Vayu page itself. |
| `BOOKING_CLOSED` | 409 | A … … takes no new files. |
| `BOOKING_LOCKED` | 409 | Booking details can't be changed while the inspection is in progress. |
| `BUNDLE_TOO_NEW` | 400 | This bundle comes from a newer version of Vayu; upgrade this server first. |
| `CANNOT_REGENERATE` | 409 | … |
| `CONFIRM_REQUIRED` | 400 | Publishing cannot be undone: confirm it. |
| `CONFLICT_OPEN` | 409 | Choose which inspection to keep before the Review. |
| `DELETE_NOT_ALLOWED` | 403 | Only an Admin can delete a booking that has been assigned or worked on. Cancel it instead. |
| `DENY_REASON_REQUIRED` | 400 | Type a reason or record a voice note. |
| `DEVICE_HAS_UNSYNCED_DATA` | 409 | Your other phone still has work that hasn't been sent. Open the app there and let it sync, or ask an Admin to sign that phone out. |
| `DEVICE_REVOKED` | 401 | This device was signed out. |
| `DRAFT_EXISTS` | 409 | This form already has a draft; publish or discard it first. |
| `DUPLICATE_BOOKING_ID` | 400 | Booking ID '…' is already used. |
| `DUPLICATE_KEY` | 400 | A library … with key '…' already exists. |
| `ENTRY_ARCHIVED` | 409 | Restore this entry before changing it. |
| `ENTRY_FORM_NOT_PUBLISHED` | 409 | This form has no published version yet. |
| `ENTRY_FORM_OFF` | 409 | This form is switched off: its entries are read-only. |
| `ENTRY_NOT_ALLOWED` | 403 | You can't do this with this form's entries. |
| `ENTRY_NOT_ARCHIVABLE` | 409 | Only a submitted entry can be archived, and only an archived one restored. |
| `FIELD_ACCESS` | 403 | You cannot change these fields. |
| `FIELD_NOT_EDITABLE` | 400 | Only an Admin can change that. You can change your theme here. |
| `FILE_REMOVAL_NOT_ALLOWED` | 403 | Files cannot be removed. Replace them on the Media tab instead. |
| `FIRST_DRAFT` | 409 | This form has never been published: there is nothing to go back to. Publish it, or ask an Admin to deactivate the form. |
| `FORBIDDEN` | 403 | Choosing the expert needs the assign permission. |
| `FORM_VERSION_OLD` | 409 | This lead was filled on a form that had already been replaced. Ops have been told. |
| `IMAGE_TOO_LARGE` | 413 | The picture must be 5 MB or smaller. |
| `IMPORT_CONFLICTS` | 400 | This bundle conflicts with what is already here. |
| `INCOMPLETE_UPLOAD` | 400 | Some parts are missing or do not match. |
| `INVALID` | 400 | A field is invalid; `fields` says which. |
| `INVALID_ACCESS` | 400 | … |
| `INVALID_ANSWERS` | 400 | answers must be an object. |
| `INVALID_BODY` | 400 | The body is JSON. |
| `INVALID_BOOKING` | 400 | Pick a submitted booking inspected with this form. |
| `INVALID_BUNDLE` | 400 | A picture in the bundle is damaged. |
| `INVALID_CHECK` | 400 | A check needs a message. |
| `INVALID_COLUMN` | 400 | '…' is not a column you can add, or is twice. |
| `INVALID_COLUMNS` | 400 | Columns are up to … questions of this form, each once. |
| `INVALID_CONFIG` | 400 | Unknown field type '…'. |
| `INVALID_CONTENT_TYPE` | 400 | Send the photo as one of: …. |
| `INVALID_COUNTS` | 400 | drafts and files must be whole numbers, 0 or more. |
| `INVALID_CREDENTIALS` | 401 | Invalid username or password. |
| `INVALID_DEFINITION` | 400 | A field definition needs key, label and type, and only these properties: …. |
| `INVALID_ENTRY` | 400 | Pick a submitted entry of this form. |
| `INVALID_EVENT` | 400 | This form cannot use that event. |
| `INVALID_EXPERT` | 400 | Choose an active expert. |
| `INVALID_FIELDS` | 400 | fields must be a list of field keys. |
| `INVALID_FILTERS` | 400 | Filters are text values of: …. |
| `INVALID_FLAG` | 400 | Say which flag: late or quick. |
| `INVALID_FORM` | 400 | Choose the booking form, an inspection form, the Check-in form or a form filled on its own. |
| `INVALID_HEADERS` | 400 | Headers are a list of up to …. |
| `INVALID_IDS` | 400 | Send the ids to mark read, or all: true. |
| `INVALID_IMAGE` | 400 | Choose a picture to upload. |
| `INVALID_INPUT` | 400 | … |
| `INVALID_INSPECTION` | 400 | Choose one of this booking's submitted inspections. |
| `INVALID_KEY` | 400 | Field keys are 2-63 chars: a-z, 0-9, _, starting with a letter. |
| `INVALID_KEY_CHECKS` | 400 | … |
| `INVALID_MEDIA` | 400 | The request body is the photo itself. |
| `INVALID_METHOD` | 400 | Pick POST, PUT, PATCH, GET or DELETE. |
| `INVALID_NAME` | 400 | Give the integration a name (up to 100 characters). |
| `INVALID_OVERRIDES` | 400 | calc must be {key: number or null}. |
| `INVALID_PERMISSION` | 400 | Unknown permission '…'. |
| `INVALID_PERMISSIONS` | 400 | permissions must be an object. |
| `INVALID_PREFIX` | 400 | The entry ID prefix is 2 to 4 capital letters, e.g. SH. |
| `INVALID_QUERY` | 400 | have and drafts must be version ids, since a date-time. |
| `INVALID_RANGE` | 400 | Choose up to one year, ending on or after it starts. |
| `INVALID_RATING_CONFIG` | 400 | … |
| `INVALID_REASON` | 400 | Choose a reschedule reason from the list. |
| `INVALID_REORDER` | 400 | Send pages, sections and/or fields. |
| `INVALID_RULE` | 400 | … |
| `INVALID_SCHEDULE` | 400 | … |
| `INVALID_SCOPE` | 400 | '…' must be one of: …. |
| `INVALID_SETTINGS` | 400 | Send use_start and/or use_end as true/false. |
| `INVALID_SHARED` | 400 | A shared item needs a kind and a key (a-z, 0-9, _). |
| `INVALID_SORT` | 400 | Sort by up to two of the report's columns. |
| `INVALID_SOURCES` | 400 | sources must be {ref: [seen, new]}. |
| `INVALID_STAGE` | 409 | A … booking cannot be assigned. |
| `INVALID_TEMPLATE` | 400 | Send the template as an object. |
| `INVALID_TEMPLATE_FILE` | 400 | This is not a Vayu report template file. |
| `INVALID_TOGGLE` | 400 | … must be true or false. |
| `INVALID_TOKEN` | 400 | Send the phone's push token. |
| `INVALID_TYPE` | 400 | Choose an inspection type from the list. |
| `INVALID_URL` | 400 | This URL cannot be used (bad_url). |
| `INVALID_VALUE` | 400 | … must be text of up to … characters. |
| `INVALID_VERSION` | 400 | That form version is not one this lead can use. |
| `INVALID_VOICE` | 400 | Record the voice note again (up to 60 seconds). |
| `IN_USE` | 409 | This item is used by a form; archive it instead. |
| `KEY_IMMUTABLE` | 400 | A library field's key can never change. |
| `KEY_RESERVED` | 400 | Key '…' was used before as a … field; pick another key. |
| `KEY_REVOKED` | 409 | A revoked key cannot be changed. |
| `KEY_TAKEN` | 409 | A form with the key '…' already exists. |
| `LAST_ADMIN` | 400 | There must always be one active admin. |
| `LINKED_LOCKED` | 409 | This section is linked to the library; unlink it to change its structure. |
| `LINK_EXPIRED` | 404 | This download link is invalid or has expired. |
| `LIST_IN_USE` | 409 | This list is still used by: ……. Change those fields first. |
| `LOCKED_HEADER` | 400 | … is set by the system and cannot be changed. |
| `MEDIA_REMOVED` | 410 | This file was deleted after the storage time set in Settings (Photo and video storage). |
| `METHOD_NOT_ALLOWED` | 405 | This endpoint does not take that method. |
| `NAME_TAKEN` | 409 | Another report has this name. |
| `NOTHING_TO_COPY` | 409 | This form has no published version yet. |
| `NOT_ACCEPTED` | 409 | Accept the lead before you check in. |
| `NOT_ANSWERABLE` | 409 | This lead was cancelled. |
| `NOT_AN_ENTRY_FORM` | 400 | Only a form filled on its own has these settings. |
| `NOT_ASSIGNED` | 409 | This lead is no longer assigned to you. |
| `NOT_AUTHENTICATED` | 401 | Sign in first. |
| `NOT_A_DEVICE` | 400 | Only the app sends a heartbeat. |
| `NOT_A_DRAFT` | 409 | Only a draft can be discarded. |
| `NOT_CHECKED_IN` | 409 | Check in first, then start the inspection. |
| `NOT_COMPLETED` | 409 | The report is available once the booking is Completed. |
| `NOT_DUPLICABLE` | 400 | The booking, check-in and wrap-up forms are the only ones of their kind, so they can't be copied. |
| `NOT_FOR_EXPERTS` | 400 | '…' is never given to experts. |
| `NOT_FOUND` | 404 | No such object (or not one you may see). |
| `NOT_GRANTABLE` | 400 | '…' can only be held by Admin. |
| `NOT_IN_PROGRESS` | 409 | Only an inspection in progress can be taken over or completed. |
| `NOT_LINKED` | 400 | This item is not linked to the library. |
| `NOT_LIVE` | 409 | That notice has already ended. |
| `NOT_READY` | 409 | This file is not verified yet. |
| `NOT_STARTED` | 409 | Only a started booking can be force-released. |
| `NOT_SUBMITTED` | 409 | Ratings and Key Checks can be set once the expert submits. |
| `NOT_TAKEN_OVER` | 409 | Take the inspection over from the expert first. |
| `TAKEN_OVER` | 409 | Ops took this inspection over; the phone keeps the submit and sends it again if they give it back. |
| `NOT_UPLOADING` | 409 | Start the upload again. |
| `NO_ALERT` | 409 | This booking has no such alert. |
| `NO_APP` | 404 | No app build has been published yet. |
| `NO_BOOKING_FORM` | 409 | Publish the booking form first. |
| `NO_CONFLICT` | 409 | This booking has no conflict to resolve. |
| `NO_DRAFT` | 409 | There is no draft to discard. |
| `NO_INSPECTION` | 404 | This booking has no inspection yet. |
| `NO_INSPECTION_FORM` | 409 | No published inspection form for '…'. |
| `NO_MEDIA` | 404 | There is nothing to download. |
| `NO_REPORT` | 404 | The report is not ready yet. |
| `NO_REVIEW_FORM` | 409 | Publish the Review form first. |
| `NO_TEMPLATE` | 404 | This form has no PDF layout yet. |
| `OLD_BUNDLE` | 400 | … |
| `OPS_UPLOAD_BLOCKED` | 403 | Admin has blocked uploads by Ops on '…'. |
| `OPS_UPLOAD_NOT_ALLOWED` | 403 | Ops can add only photos, videos and files. |
| `OUT_OF_RANGE` | 400 | The start must be after the check-in and before the wrap-up was sent. |
| `OUT_OF_SCOPE` | 403 | … |
| `PARSE_ERROR` | 400 | The body is not valid JSON (or not a JSON object). |
| `PASSWORD_CHANGE_REQUIRED` | 403 | You must change your password first. |
| `PATH_VALUE_EMPTY` | 400 | … is empty for this booking, so the URL cannot be built. |
| `PERMISSION_DENIED` | 403 | Your role may not do this. |
| `PICTURE_IN_USE` | 409 | A template or shared theme still uses this picture. |
| `PREFIX_LOCKED` | 409 | The prefix can't change once there are entries. |
| `PUBLISH_BLOCKED` | 400 | Fix these problems before publishing. |
| `PUSH_BLOCKED` | 409 | Fix these problems first; nothing was changed. |
| `REASON_REQUIRED` | 400 | Say why the start time is being corrected. |
| `REPORT_FAILED` | 502 | The report could not be made; Vayu tries again by itself within 30 minutes. |
| `REQUEST_FAILED` | 400 | The request cannot be built: …. |
| `REVIEW_NOT_OPEN` | 409 | The Review opens once the expert has checked in. |
| `REVISION_REQUIRED` | 400 | Send the revision you started from. |
| `RULE_NOT_SELF_CONTAINED` | 400 | A rule uses '…', which is not part of this library item. Put that field in the same library section, or keep this item out of the library. |
| `SHARED_BLOCKED` | 400 | Some templates using this would show fields their form does not have. |
| `SHARED_IN_USE` | 409 | Still used by …. Remove it from those reports first. |
| `SOURCE_NEEDS_MORE` | 400 | Also needed: …. |
| `SOURCE_NOT_ASKED` | 409 | Not saved: its own form doesn't ask this now (another answer there hides it). |
| `STALE_ANSWER` | 409 | Someone changed this answer since you opened it. Reload to see it. |
| `STALE_BOOKING` | 409 | Someone changed this booking since you opened it. |
| `STALE_DRAFT` | 409 | The draft changed since you opened it; reload. |
| `STALE_ENTRY` | 409 | Someone changed this entry since you opened it. |
| `STALE_INSPECTION` | 409 | Someone changed this inspection since you opened it. |
| `STALE_LIBRARY_ITEM` | 409 | Someone saved this item after you opened it; reload to see their changes. |
| `STALE_REVIEW` | 409 | Someone changed this Review since you opened it. |
| `STALE_TEMPLATE` | 409 | Someone changed this report since you opened it. |
| `SYSTEM_FIELD` | 400 | System fields cannot go to the library. |
| `SYSTEM_FORM` | 400 | The booking, start and end forms cannot be switched off. |
| `SYSTEM_LIST` | 409 | The app itself uses this list, so it cannot be deleted. |
| `TEMPLATE_EXISTS` | 409 | This form already has a PDF template. |
| `THROTTLED` | 429 | Too many requests; wait and try again. |
| `TIME_CHANGED` | 409 | The lead's time changed. Look at the new time and answer again. |
| `TOO_LARGE` | 400 | A photo may be at most … MB. |
| `TOO_MANY` | 409 | … entries match: narrow the filters to at most …. |
| `TYPE_IMMUTABLE` | 400 | A library field's type can never change. |
| `TYPE_LOCKED` | 409 | The inspection type is locked once the booking has started. |
| `UNKNOWN_ACTION` | 404 | Use assign, cancel, reschedule or change-type. |
| `UNKNOWN_FIELD` | 400 | '…' is not a field of this inspection. |
| `UNKNOWN_MEDIA` | 400 | Add only files you uploaded to this field. |
| `UNKNOWN_VALUE` | 400 | … uses …, which this form and event do not offer. |
| `UPLOAD_NOT_FINISHED` | 409 | The file is still uploading. |
| `USE_ACTION` | 400 | … change through their own actions. |
| `UUID_CONFLICT` | 409 | That request ID belongs to another request. |
| `VALIDATION_ERROR` | 400 | Pick a reason from the list. |
| `VERSION_PUBLISHED` | 409 | Published versions cannot be changed. |
| `VIA_SECTION` | 400 | This field is part of a linked section; unlink the section. |
| `VOICE_FAILED` | 410 | This voice note arrived damaged. Call the expert to hear why. |
| `VOICE_NOT_READY` | 409 | The voice note is still arriving. Try again in a minute. |
| `VOICE_REMOVED` | 410 | This voice note was deleted after 90 days. |
| `WRONG_KIND` | 400 | Expected a … item. |
| `WRONG_VERSION` | 400 | Section belongs to another form version. |
