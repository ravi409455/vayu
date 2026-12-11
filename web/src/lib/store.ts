// Things that must survive a page refresh. Drafts are small (localStorage); pictures and videos
// waiting to upload are blobs (IndexedDB), so a refresh or a closed tab loses nothing.
const hasLS = () => {
  try {
    return typeof localStorage !== "undefined";
  } catch {
    return false;
  }
};

export function loadJSON<T>(key: string, fallback: T): T {
  if (!hasLS()) return fallback;
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}
export function saveJSON(key: string, value: unknown): void {
  if (hasLS())
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* storage full or blocked: the draft just is not kept */
    }
}
export function removeKey(key: string): void {
  if (hasLS())
    try {
      localStorage.removeItem(key);
    } catch {
      /* nothing to do */
    }
}

export type PendingUpload = {
  clientUuid: string;
  bookingId: string;
  fieldKey: string;
  kind: "photo" | "video" | "file" | "signature";
  contentType: string;
  name: string;
  sha256: string;
  assetId: string;
  source: "camera" | "gallery";
  blob: Blob;
};

const DB = "vayu-uploads";
function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore("jobs", { keyPath: "clientUuid" });
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}
async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  // done only when the transaction is: a write can still be undone after its request succeeded
  // (a full disk aborts it), and the file was then said to be kept when it was not (web review SE-A-2)
  return new Promise((resolve, reject) => {
    const t = db.transaction("jobs", mode);
    const req = fn(t.objectStore("jobs"));
    t.oncomplete = () => resolve(req.result);
    t.onerror = () => reject(t.error ?? req.error);
    t.onabort = () => reject(t.error ?? new Error("The browser did not keep it."));
  });
}
export const putJob = (j: PendingUpload) => tx("readwrite", (s) => s.put(j));
export const deleteJob = (id: string) => tx("readwrite", (s) => s.delete(id));
export const allJobs = () => tx<PendingUpload[]>("readonly", (s) => s.getAll());
const clearJobs = () => tx("readwrite", (s) => s.clear());

/** What this browser holds that the server does not have yet: inspection drafts and files not sent
 *  (or not checked) yet. Sign-out warns about these first (REQUIREMENTS §6). */
const WORK = ["vayu:draft:", "vayu:job:", "vayu:deletes"];
const workKeys = (): string[] => {
  if (!hasLS()) return [];
  try {
    return Object.keys(localStorage).filter((k) => WORK.some((p) => k.startsWith(p)));
  } catch {
    return [];
  }
};
export async function unsentWork(): Promise<{ drafts: number; files: number }> {
  const files = (await allJobs().catch(() => [])).length;
  return { drafts: workKeys().filter((k) => k.startsWith("vayu:draft:")).length, files };
}
/** Sign-out on a shared computer: nothing of the inspections stays behind (R-06). Settings such as the
 *  theme or a remembered filter stay; they hold no customer data. */
export async function wipeWork(): Promise<void> {
  for (const k of workKeys()) removeKey(k);
  await clearJobs().catch(() => {});
}
