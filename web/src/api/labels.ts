import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import { fetchAll } from "./hooks";
import type { MasterListItem } from "./types";
import { keys } from "./keys";

export type InspectionType = { key: string; label: string; available: boolean };

/** The custom forms by name: what Ops pick when they book. `available` = switched on and published. */
export function useInspectionTypes(): InspectionType[] {
  const q = useQuery({
    queryKey: keys.inspectionTypes(),
    staleTime: 60_000,
    queryFn: ({ signal }) => api<InspectionType[]>("inspection-types", { signal }),
  });
  return q.data ?? [];
}

/** key -> the custom form's name (what used to be the inspection type's label). */
export function useTypeLabels(): (key: unknown) => string {
  const map = new Map(useInspectionTypes().map((t) => [t.key, t.label]));
  return (key) => (key === undefined || key === null || key === "" ? "" : (map.get(String(key)) ?? String(key)));
}

/** A master list's items (archived ones included: callers hide them where new picks are made).
 *  The one fetch every screen shares; an empty [list] fetches nothing. */
export function useListItems(list: string, enabled = true) {
  return useQuery({
    queryKey: keys.listItems(list),
    enabled: enabled && !!list,
    staleTime: 300_000,
    queryFn: ({ signal }) => fetchAll<MasterListItem>(`master-lists/${list}/items`, undefined, signal),
  });
}

/** key -> label for a master list (cities, car models, inspection types...). */
export function useLabels(list: string): (key: unknown) => string {
  const q = useListItems(list);
  const map = new Map((q.data ?? []).map((i) => [i.key, i.label]));
  return (key) => (key === undefined || key === null || key === "" ? "" : (map.get(String(key)) ?? String(key)));
}

export const STAGE_LABEL: Record<string, string> = {
  draft: "Unassigned",
  assigned: "Assigned",
  checked_in: "Checked in", // shown, not stored: in progress, "Start inspection" not tapped yet
  in_progress: "In progress",
  submitted: "Uploading",
  completed: "Completed",
  cancelled: "Cancelled",
};
/** The stage a booking shows: "checked_in" when the expert checked in but has not tapped
 *  "Start inspection" yet (the server keeps it in_progress), else its own stage. */
export function shownStage(b: { stage: string; began_at?: string | null }): string {
  return b.stage === "in_progress" && b.began_at === null ? "checked_in" : b.stage;
}
export const STAGE_TONE: Record<string, "ok" | "warn" | "bad" | "info" | undefined> = {
  draft: "warn",
  assigned: undefined,
  checked_in: "ok",
  in_progress: "info",
  submitted: "info",
  completed: "ok",
  cancelled: "bad",
};
