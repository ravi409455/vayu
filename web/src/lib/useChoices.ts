import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { useList } from "../api/hooks";
import type { FormSummary, FormVersion } from "../api/types";
import { keys } from "../api/keys";

/** [options]: the answers of a "choose one" question */
export type RefChoice = { value: string; label: string; type: string; options?: { key: string; label: string }[] };
type Want = { ns: string; id: number };
type Tree = { ns: string; v: FormVersion };

/** The name a form's answers go by in rules: the custom form is "inspection". */
export const nsOf = (type: string) =>
  (type === "custom" ? "inspection" : type) as "booking" | "start" | "end" | "inspection" | "review" | "entry";

/** A custom form offers start / end only while it begins / ends with them (otherwise a rule on them
 *  cannot be published). */
const offers = (type: string, own: { use_start?: boolean; use_end?: boolean } | null | undefined) =>
  !(type === "start" && own?.use_start === false) && !(type === "end" && own?.use_end === false);

/** The given form versions, fetched together. */
function useVersions(want: Want[]): Tree[] | undefined {
  const ids = want.map((x) => `${x.ns}:${x.id}`).join(",");
  return useQuery({
    queryKey: keys.formVersions("set", ids),
    enabled: want.length > 0,
    queryFn: async ({ signal }) =>
      Promise.all(want.map(async (x) => ({ ns: x.ns, v: await api<FormVersion>(`form-versions/${x.id}`, { signal }) }))),
  }).data;
}

/** Every field of these versions, named like rules and PDF templates name them: "booking.city"; a
 *  Lookup's copied answers too ("start.previous_booking.copied.booking.km"), for rules and formulas. */
function fieldsOf(trees: Tree[]): RefChoice[] {
  const plain = fieldsOnly(trees);
  const words = (ref: string) => {
    const k = ref.split(".").pop() ?? ref;
    return k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, " ");
  };
  const copied = trees.flatMap((t) =>
    t.v.pages.flatMap((p) =>
      p.sections.flatMap((s) =>
        s.fields
          .filter((f) => f.type === "lookup" && Array.isArray(f.config?.copy))
          .flatMap((f) =>
            (f.config.copy as string[]).map((ref) => {
              const source = plain.find((c) => c.value === ref);
              const [part, key] = ref.split(".") as [string, string];
              return {
                value: `${t.ns}.${f.key}.copied.${part}.${key}`,
                label: `${t.ns}: ${f.label || f.key} · ${source ? source.label.replace(/^[a-z]+: /, "") : words(ref)}`,
                type: source?.type ?? "short_text",
                options: source?.options,
              };
            }),
          ),
      ),
    ),
  );
  return [...plain, ...copied];
}

function fieldsOnly(trees: Tree[]): RefChoice[] {
  return trees.flatMap((t) =>
    t.v.pages.flatMap((p) =>
      p.sections.flatMap((s) =>
        s.fields.map((f) => ({
          value: `${t.ns}.${f.key}`,
          label: `${t.ns}: ${f.label || f.key}`,
          type: f.type,
          options: Array.isArray(f.config?.options) ? (f.config.options as { key: string; label: string }[]) : undefined,
        })),
      ),
    ),
  );
}

/** For a PDF template: every field of the booking, start, end and the given custom form (drafts
 *  first), plus the Key Checks the report may show and the categories of its Ratings tab. */
export function useRefChoices(customFormId?: number): RefChoice[] {
  const forms = useList<FormSummary>(keys.forms(), "forms").data ?? [];
  const own = forms.find((f) => f.id === customFormId);
  const ownV = own?.draft_version ?? own?.published_version;
  const want = forms
    // a form filled on its own reads only itself; no other form reads one
    .filter((f) =>
      own?.type === "entry"
        ? f.id === customFormId
        : f.type === "custom"
          ? f.id === customFormId
          : f.type !== "entry" && offers(f.type, ownV),
    )
    .map((f) => ({ ns: nsOf(f.type), id: (f.draft_version?.id ?? f.published_version?.id)! }))
    .filter((x) => x.id);
  const trees = useVersions(want);
  return useMemo(
    () => [
      ...fieldsOf(trees ?? []),
      ...(trees ?? []).flatMap((t) =>
        (t.ns === "inspection" ? (t.v.key_checks ?? []) : [])
          .filter((k) => k.in_report !== false)
          .map((k) => ({ value: `check.${k.key}`, label: `Key Check: ${k.label}`, type: "text" })),
      ),
      ...(trees ?? []).flatMap((t) =>
        (t.ns === "inspection" ? (t.v.rating_config?.categories ?? []) : []).map((c) => ({
          value: `rating.${c.key}`,
          label: `Rating: ${c.label}`,
          type: "text",
        })),
      ),
    ],
    [trees],
  );
}

/** What Vayu knows about a booking's timing (the server's TIMING_FACTS): only the Review reads it. */
const TIMING: RefChoice[] = [
  { value: "timing.late", label: "timing: Arrived late", type: "yes_no" },
  { value: "timing.late_minutes", label: "timing: Minutes late", type: "number" },
  { value: "timing.quick", label: "timing: Too quick", type: "yes_no" },
  { value: "timing.duration_minutes", label: "timing: Inspection minutes", type: "number" },
];

/** The booking's assigned expert, from their profile (the server's EXPERT_FACTS): only the Review reads it. */
const EXPERT: RefChoice[] = [{ value: "expert.travel_rate", label: "expert: ₹ per km", type: "number" }];

/** What a check-in knows of its timing (the server's CHECKIN_FACTS): how late the phone saw it. */
const CHECKIN_TIMING: RefChoice[] = [{ value: "timing.late_minutes", label: "timing: Minutes late", type: "number" }];

/** Settings values every form's rules may read (the server's SETTINGS_FACTS, owner 2026-12-07). */
const SETTINGS: RefChoice[] = [
  { value: "settings.late_grace_minutes", label: "Settings: Late after (minutes)", type: "number" },
  { value: "settings.min_minutes_default", label: "Settings: Minimum inspection minutes", type: "number" },
];

/** For the form builder: fields a condition can point at: the version being edited plus the other
 *  forms' published ones (booking, start, end; never another custom form). */
export function useFieldChoices(f: FormSummary | undefined, v: FormVersion | undefined): RefChoice[] {
  const forms = useList<FormSummary>(keys.forms(), "forms").data ?? [];
  const want = forms
    // the Review reads every part, custom forms included (as "inspection"); nothing reads the Review
    .filter((x) =>
      f?.type === "entry" || x.type === "entry"
        ? false // a form filled on its own: only its own questions, the version being edited
        : f?.type === "review"
          ? x.type !== "review" && !!x.published_version
          : x.type !== "custom" &&
            x.type !== "review" &&
            x.type !== f?.type &&
            !!x.published_version &&
            (f?.type !== "custom" || offers(x.type, v)),
    )
    .map((x) => ({ ns: nsOf(x.type), id: x.published_version!.id }));
  const trees = useVersions(want);
  const nsList = want.map((x) => x.ns).join(",");
  return useMemo(
    () =>
      [
        ...(v ? fieldsOf([{ ns: f ? nsOf(f.type) : "inspection", v }]) : []),
        ...fieldsOf((trees ?? []).filter((t) => nsList.split(",").includes(t.ns))),
        ...(f?.type === "review" ? [...TIMING, ...EXPERT] : f?.type === "start" ? CHECKIN_TIMING : []),
        ...(f && ["start", "end", "custom"].includes(f.type) ? SETTINGS : []), // where the server gives them
      ].filter((c, i, all) => all.findIndex((x) => x.value === c.value) === i), // one per question: forms can share keys

    [f, v, trees, nsList],
  );
}
