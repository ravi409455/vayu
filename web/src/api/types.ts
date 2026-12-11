export type Role = "admin" | "ops" | "expert";
export type Me = {
  id: number;
  username: string;
  name: string;
  email?: string;
  phone?: string;
  role: Role;
  is_active?: boolean;
  must_change_password?: boolean;
  permissions: Record<string, "all" | "own">;
  theme?: "light" | "dark" | "system";
  avatar_url?: string | null;
};
export type User = {
  id: number;
  username: string;
  name: string;
  email: string;
  phone?: string;
  role: Role;
  is_active: boolean;
  must_change_password: boolean;
  avatar_url?: string | null;
  last_login?: string | null;
  /** the cities they work in (City list keys), set by an Admin: city notices reach them */
  cities?: string[];
  /** experts only, and only for someone with users.travel (else absent): decimals as text */
  home_lat?: string | null;
  home_lng?: string | null;
  travel_rate?: string | null;
};
export type Access = Record<string, Record<string, "hidden" | "view" | "edit">>;
/** tone: the colour of this answer in the PDF report (green, amber, red, grey); unset = from the meaning. */
export type Option = {
  key: string;
  label: string;
  is_defect?: boolean;
  severity?: string | null;
  tone?: "ok" | "warn" | "bad" | "muted";
  alone?: true;
};
export type FormField = {
  id: number;
  section: number;
  key: string;
  label: string;
  helper_text: string;
  type: string;
  config: Record<string, unknown>;
  required: boolean;
  required_if: unknown;
  show_if: unknown;
  visible: boolean;
  order: number;
  is_system: boolean;
  access: Access;
  locked: boolean;
  library: { item: number; revision: number | null; update_available: boolean } | null;
  level?: "view" | "edit";
};
export type FormSection = {
  id: number;
  page: number;
  key?: string;
  title: string;
  order: number;
  visible: boolean;
  show_if: unknown;
  access: Access;
  fields: FormField[];
  locked: boolean;
  library: { item: number; revision: number | null; update_available: boolean } | null;
};
export type FormPage = {
  id: number;
  title: string;
  order: number;
  visible: boolean;
  gate: boolean;
  show_if: unknown;
  access: Access;
  sections: FormSection[];
};
export type Check = { id: number; rule: unknown; message: string; fields: string[]; order: number };
export type FormVersion = {
  id: number;
  form: number;
  number: number;
  status: "draft" | "published";
  published_at: string | null;
  row_version: number;
  pages: FormPage[];
  checks: Check[];
  rating_config?: RatingConfig;
  key_checks?: KeyCheck[];
  use_start?: boolean;
  use_end?: boolean;
};
export type KeyCheckType = "text" | "number" | "date" | "linked" | "rule";
/** A fact Ops review on each booking (see backend apps/scoring/keychecks.py). */
export type KeyCheck = {
  key: string;
  label: string;
  type: KeyCheckType;
  default?: string;
  in_report?: boolean;
  fields?: string[];
  combine?: "join" | "template";
  separator?: string;
  template?: string;
  rule?: Record<string, unknown>;
  true_label?: string;
  false_label?: string;
};
export type KeyCheckValue = { auto: string; value: string; edited: boolean };
export type RatingConfig = {
  categories?: { key: string; label: string; sections: string[]; cap?: number | null }[];
  deductions?: { minor: number; major: number; critical: number };
  thresholds?: Record<string, number>;
};
/** booking, start and end always exist once (Admins name them); custom forms are what Admins build. */
export type FormType = "booking" | "start" | "end" | "review" | "custom" | "entry";
export type FormSummary = {
  id: number;
  key: string;
  type: FormType;
  name: string;
  is_active: boolean;
  inspection_type: string;
  submission_roles?: string[];
  draft_version: { id: number; number: number; use_start?: boolean; use_end?: boolean } | null;
  published_version: { id: number; number: number; use_start?: boolean; use_end?: boolean } | null;
  /** a form filled on its own (type "entry"): entry IDs, list columns, what Ops may do */
  entry_prefix?: string;
  entry_access?: { ops?: EntryAction[] };
  ops_see?: "all" | "own";
  /** booking and entry forms: a Clone button opens a new one filled with an existing one's answers */
  allow_clone?: boolean;
};
export type EntryAction = "fill" | "see" | "edit" | "archive" | "delete";
export type MasterList = {
  id: number;
  key: string;
  name: string;
  allow_typed?: boolean;
  /** the app itself reads this list by key; `used_for` says what for */
  system?: boolean;
  used_for?: string;
  /** why typed answers can never be turned on here ("" when they can) */
  typed_locked?: string;
  items?: MasterListItem[];
};
export type MasterListItem = { id: number; key: string; label: string; order: number; archived: boolean };
export type LeadAnswer = { state: "needed"; since: string; why: "new" | "time_changed" } | { state: "accepted"; at: string };
export type LastDeny = {
  by: { id: number; name: string };
  at: string;
  reason: string;
  voice: { id: string; seconds: number } | null;
};
export type Booking = {
  id: string;
  booking_id: string;
  stage: string;
  ops_status: string;
  inspection_type: string;
  assigned_expert: number | null;
  answers: Record<string, unknown>;
  row_version: number;
  started_at: string | null;
  /** when the expert checked in; null before */
  arrived_at?: string | null;
  /** when the expert tapped "Start inspection"; null while only checked in */
  began_at?: string | null;
  finished_at?: string | null;
  cancel_reason: string;
  last_edited_by: string | null;
  last_edited_at: string | null;
  created_at: string;
  conflict?: string;
  alerts?: { code: string; detail: string; at: string }[];
  /** a time on it was stamped by a phone whose clock was not checked with the server that day (F-222) */
  unverified_time?: boolean;
  /** The expert's Accept / Deny (docs/plan-booking-acknowledgement.md): null when nobody is
   *  asked (no expert, or given before answers existed). */
  answer?: LeadAnswer | null;
  /** Ops / Admin: the deny that sent it back to Unassigned, until the next assign. */
  last_deny?: LastDeny | null;
  /** One booking only (detail): each expert who denied it, with their latest deny. */
  denials?: { expert: number; at: string }[];
  /** Admin / Ops only: arrived late (check-in), finished too quickly (Start inspection -> wrap-up). */
  timing?: {
    late_minutes: number | null;
    duration_minutes: number | null;
    /** check-in -> Start inspection: shown, never flagged */
    wait_minutes?: number | null;
    ended_at?: string | null;
    late: boolean;
    quick: boolean;
    min_minutes: number;
    grace_minutes: number;
    late_reviewed_by: string | null;
    late_reviewed_at: string | null;
    quick_reviewed_by: string | null;
    quick_reviewed_at: string | null;
  };
};
export type Inspection = {
  id: string;
  booking: string;
  expert: number;
  status: string;
  unverified_time?: boolean;
  /** when the expert's phone last sent its answers before submit (beta #19); null otherwise */
  progress_at?: string | null;
  /** how late the phone saw the check-in, in minutes (its late question reads it, beta #13) */
  checkin_late_minutes?: number | null;
  /** Ops took the half-done inspection over (beta #19): only then may they change or complete it */
  taken_over_by?: number | null;
  taken_over_at?: string | null;
  /** Settings values its forms' rules read (settings.<key>) */
  settings?: Record<string, number>;
  answers: { inspection?: Record<string, unknown>; start?: Record<string, unknown>; end?: Record<string, unknown> };
  scores?: Scores;
  overrides?: Record<string, unknown>;
  row_version: number;
  form_version: number;
  start_version?: number | null;
  end_version?: number | null;
  submitted_at: string | null;
  last_edited_by?: string | null;
  last_edited_at?: string | null;
};
export type Scores = {
  derived?: Record<string, unknown>;
  defects?: string[];
  ratings?: Record<string, { suggested: number; value: number; overridden: boolean }>;
  overall?: { average: number; word: string; suggested_word: string; overridden: boolean };
  fields?: Record<string, number>;
  key_checks?: Record<string, KeyCheckValue>;
};
export type Delivery = {
  id: string;
  event: string;
  booking_id: string;
  status: string;
  attempts: number;
  response_status: number | null;
  error: string;
  next_retry_at: string | null;
  created_at: string;
};
export type Integration = {
  id: string;
  form: number;
  form_key: string;
  name: string;
  event: string;
  method: string;
  url: string;
  query: { key: string; value: string }[];
  headers: { key: string; value: string }[];
  body_mode: "standard" | "custom";
  body: unknown;
  include_data: boolean;
  include_pdf: boolean;
  include_image_zip: boolean;
  include_video_zip: boolean;
  fields: string[];
  is_active: boolean;
  broken_refs: string[];
};
/** What a key may do with a form or with the user list. */
export type KeyOp = "create" | "read" | "update" | "delete";
export type ApiKeyRow = {
  id: string;
  name: string;
  prefix: string;
  /** per form, and for the user list: what the key may do (any write includes read) */
  scope: { forms: Record<string, KeyOp[]>; users?: KeyOp[] };
  revoked_at: string | null;
  last_used_at: string | null;
  key?: string;
};
export type PermissionRow = { key: string; group: string; label: string; scoped: boolean; grantable: boolean };

/** A form filled on its own, as Work → Forms lists it (GET entry-forms). */
export type EntryForm = {
  id: number;
  key: string;
  name: string;
  is_active: boolean;
  entry_prefix: string;
  can: Record<EntryAction, boolean>;
  entries: number;
  my_drafts: number;
  last_at: string | null;
  /** the live version: what a new entry is filled on (null: not published yet) */
  version: number | null;
  /** a published PDF layout exists: entries show Download PDF */
  has_pdf: boolean;
  /** submitted entries show Clone to whoever may fill the form */
  allow_clone: boolean;
};
/** One entry (GET entries/{id}). */
export type Entry = {
  id: string;
  form: number;
  version: number;
  version_number: number;
  entry_id: string;
  status: "draft" | "submitted" | "archived";
  answers: Record<string, unknown>;
  row_version: number;
  created_by: { id: number; name: string };
  created_at: string;
  submitted_at: string | null;
  last_change: { by?: string; at?: string; keys?: string[] };
  can: Record<EntryAction, boolean>;
};
export type EntryLogRow = { kind: string; changes: Record<string, [unknown, unknown]>; at: string; by: string };
