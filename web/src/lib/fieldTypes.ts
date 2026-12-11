import {
  AlignLeft,
  Calculator,
  Eye,
  Calendar,
  Image as ImageIcon,
  CalendarClock,
  CheckSquare,
  CircleDot,
  Clock,
  Camera,
  FileUp,
  Hash,
  Link2,
  IndianRupee,
  ListChecks,
  List,
  MapPin,
  Phone,
  PenLine,
  Sparkles,
  ToggleLeft,
  Type,
  UserRound,
  Video,
  type LucideIcon,
} from "lucide-react";

/** Everything about one field type in one place (F-049): its name, where the builder offers it, its
 *  icon, the config a new field starts with, and the detail its summary adds. The form renderer's
 *  inputs (ui/FormRenderer) and the answer sheet's readers (ui/AnswerSheet) are keyed by the same
 *  ids, and a test checks every type here has both. */
export type TypeDef = {
  label: string;
  /** one line in the Add field picker: what the question is for */
  about?: string;
  group: string;
  icon: LucideIcon;
  config?: () => Record<string, unknown>;
  detail?: (c: Record<string, unknown>) => string | undefined;
  /** Made by the system, never offered when adding a field. */
  system?: true;
};

const choices = (c: Record<string, unknown>) => {
  const n = Array.isArray(c.options) ? c.options.length : 0;
  return n ? `${n} choice${n === 1 ? "" : "s"}` : undefined;
};
const auto = (c: Record<string, unknown>) => (c.auto === true ? "automatic" : undefined);
const cameraOnly = (c: Record<string, unknown>) => (c.capture === "camera" ? "camera only" : undefined);
const media = () => ({ max_count: 1 });

export const TYPES: Record<string, TypeDef> = {
  short_text: { about: "One line of text, like a name or a number plate.", label: "Short text", group: "Text", icon: Type },
  long_text: { about: "Several lines: notes, remarks, a description.", label: "Long text", group: "Text", icon: AlignLeft },
  number: {
    about: "A number, with an optional unit and limits.",
    label: "Number",
    group: "Text",
    icon: Hash,
    detail: (c) => (c.unit ? String(c.unit) : undefined),
  },
  currency: { about: "An amount in rupees, never below 0.", label: "Money (₹)", group: "Text", icon: IndianRupee },
  phone: { about: "A 10-digit mobile number.", label: "Phone", group: "Text", icon: Phone },
  date: { about: "A day; can fill itself with today.", label: "Date", group: "Text", icon: Calendar, detail: auto },
  time: { about: "A time of day; can fill itself with now.", label: "Time", group: "Text", icon: Clock, detail: auto },
  datetime: {
    about: "A day and time; can fill itself with now.",
    label: "Date and time",
    group: "Text",
    icon: CalendarClock,
    detail: auto,
  },
  single_choice: {
    about: "Pick one of your options (OK / Not OK).",
    label: "Choose one",
    group: "Choices",
    icon: CircleDot,
    detail: choices,
    config: () => ({
      options: [
        { key: "ok", label: "OK" },
        { key: "not_ok", label: "Not OK", is_defect: true, severity: "minor" },
      ],
    }),
  },
  multi_choice: {
    about: "Pick any of your options.",
    label: "Choose several",
    group: "Choices",
    icon: ListChecks,
    detail: choices,
    config: () => ({
      options: [
        { key: "ok", label: "OK" },
        { key: "not_ok", label: "Not OK", is_defect: true, severity: "minor" },
      ],
    }),
  },
  yes_no: { about: "A Yes or No answer.", label: "Yes / No", group: "Choices", icon: ToggleLeft },
  master_list: {
    about: "Pick from a shared list: cities, car models…",
    label: "From a master list",
    group: "Choices",
    icon: List,
    config: () => ({ list: "" }),
  },
  user_picker: {
    about: "Pick a person: an expert, Ops or Admin.",
    label: "Pick a user",
    group: "Choices",
    icon: UserRound,
    config: () => ({ role: "expert" }),
  },
  lookup: {
    about: "Pick an entry already submitted (e.g. an earlier booking) and copy its answers.",
    label: "Lookup",
    group: "Choices",
    icon: Link2,
    config: () => ({ source: "", show: [], copy: [], rules: [{ op: "same_person" }], once: false, order: "newest" }),
    detail: (c) => (c.source ? `from ${String(c.source)}` : undefined),
  },
  photo: { about: "Photos from the camera or gallery.", label: "Photos", group: "Media", icon: Camera, config: media, detail: cameraOnly },
  video: { about: "Short video clips.", label: "Videos", group: "Media", icon: Video, config: media, detail: cameraOnly },
  file: { about: "PDFs or images uploaded as files.", label: "Files", group: "Media", icon: FileUp, config: media },
  signature: { about: "A signature drawn on the screen.", label: "Signature", group: "Media", icon: PenLine },
  gps: {
    about: "The phone's location; can fill itself.",
    label: "GPS location",
    group: "Media",
    icon: MapPin,
    detail: (c) => (c.auto !== false ? "automatic" : undefined),
  },
  image: {
    about: "A picture you upload, shown to the expert (e.g. a QR code). Takes no answer.",
    label: "Picture",
    group: "Display",
    icon: ImageIcon,
  },
  derived: {
    about: "Old: a Yes/No worked out by a rule.",
    label: "Key Check (old, Yes/No)",
    group: "Old",
    icon: Sparkles,
    config: () => ({ rule: { "!!": [{ var: "booking.booking_id" }] }, true_label: "Yes", false_label: "No" }),
  },
  show_answer: {
    about: "Shows another form's answer here, read-only.",
    label: "Show answer",
    group: "Display",
    icon: Eye,
    config: () => ({ source: "" }),
  },
  calc: {
    about: "Worked out by a formula from other answers.",
    label: "Calculation",
    group: "Automatic",
    icon: Calculator,
    config: () => ({ formula: "0", decimals: 0, money: false, overwrite: false }),
  },
  form_choice: {
    about: "Pick of a custom form.",
    label: "Pick of a custom form",
    group: "System",
    icon: CheckSquare,
    detail: choices,
    system: true,
  },
};

/** The types the builder offers when adding a field, in order. */
export const FIELD_TYPES: { id: string; label: string; group: string; about: string }[] = Object.entries(TYPES)
  .filter(([, t]) => !t.system)
  .map(([id, t]) => ({ id, label: t.label, group: t.group, about: t.about ?? "" }));
export const typeLabel = (type: string): string => TYPES[type]?.label ?? type;
export const iconFor = (type: string): LucideIcon => TYPES[type]?.icon ?? CheckSquare;

export const CHOICE_TYPES = ["single_choice", "multi_choice"];
/** Answers that are files (their value is a list of file ids). */
export const MEDIA_TYPES = ["photo", "video", "file", "signature"];
/** Media the person adds (or Ops adds for them) with a "most files" limit; a signature is drawn. */
export const UPLOAD_TYPES = ["photo", "video", "file"];
/** Fields with no text value to show or pick: the file answers and the builder's own pictures. */
export const NO_TEXT_TYPES = [...MEDIA_TYPES, "image"];
/** Questions that may have a default formula (the server's config key "default"). */
export const DEFAULT_TYPES = [
  "yes_no",
  "number",
  "currency",
  "short_text",
  "long_text",
  "phone",
  "single_choice",
  "multi_choice",
  "date",
  "time",
  "datetime",
  "master_list",
  "user_picker",
  "form_choice",
];
/** Worked out from a formula, never typed in, never sent: the server works it out again (calc). */
export const WORKED_OUT_TYPES = ["calc"];
/** Fields nobody types into: the system works them out (derived) or only shows them (image). */
export const NOT_ASKED_TYPES = ["derived", "image", "show_answer"];

/** What a new photo shows: the nearest check above it in its section (not a remark or another photo). */
export function photoOfDefault(fields: { key: string; type: string }[]): string | undefined {
  return [...fields].reverse().find((f) => ![...NO_TEXT_TYPES, "short_text", "long_text"].includes(f.type))?.key;
}

/** How many files a media field takes. Without its own maximum: 1, the same on the server, the phone
 *  and every web screen (agreed 2026-11-25, F-010). A signature is always one. */
export function maxFiles(f: { type: string; config: Record<string, unknown> }): number {
  return f.type === "signature" ? 1 : Number(f.config.max_count ?? 1);
}

/** A sensible starting config for a new field of this type. */
export function defaultConfig(type: string): Record<string, unknown> {
  return TYPES[type]?.config?.() ?? {};
}

/** "a-z, 0-9, _" key from a name, starting with a letter: "Car C.I.D." -> car_c_i_d. */
export function slugKey(label: string, prefix = "f_", max = 63): string {
  const k = label
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  return /^[a-z]/.test(k) ? k.slice(0, max) : `${prefix}${k}`.slice(0, max);
}

/** The type of a field in words, with the detail that matters ("Choose one · 4 choices", "Number · km"). */
export function typeSummary(f: { type: string; config: Record<string, unknown> }): string {
  const name = typeLabel(f.type);
  const detail = TYPES[f.type]?.detail?.(f.config ?? {});
  return detail ? `${name} · ${detail}` : name;
}

/** The colour of a chosen answer wherever it shows (form buttons, the builder, the PDF): the one
 *  Admin set; else amber for a minor problem, red for a worse one; else none, the plain button
 *  colour. Green only when Admin marks it (owner, 2026-12-08: Door "OK" green, Fuel "Petrol" plain).
 *  The server's apps.forms.fieldtypes.option_tone is the same rule. */
export function optionTone(o: {
  tone?: string | null;
  is_defect?: boolean;
  severity?: string | null;
}): "ok" | "warn" | "bad" | "muted" | null {
  if (o.tone === "ok" || o.tone === "warn" || o.tone === "bad" || o.tone === "muted") return o.tone;
  if (!o.is_defect) return null;
  return (o.severity ?? "minor") === "minor" ? "warn" : "bad";
}
