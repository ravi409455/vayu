/** Changes typed into an editor but not saved yet: ask before they are lost (owner, 2026-12-03). */
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { UNSAFE_DataRouterContext, useBlocker, useNavigate } from "react-router-dom";

/** Tells the page whether its open editor has changes not saved yet; a closed editor has none. */
export function useReportDirty(dirty: boolean, onDirty?: (dirty: boolean) => void) {
  useEffect(() => onDirty?.(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty?.(false), [onDirty]);
}

type Blocked = { proceed: () => void; reset: () => void };

/** Any way of leaving the page (the browser's Back, a search pick, a button that moves on) waits
 *  while [when] holds; a move within the page (same path) never does. Needs the app's data router. */
function LeaveBlocker({ when, onBlocked }: { when: () => boolean; onBlocked: (b: Blocked) => void }) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => when() && currentLocation.pathname !== nextLocation.pathname);
  useEffect(() => {
    if (blocker.state === "blocked") onBlocked(blocker);
  }, [blocker.state]); // eslint-disable-line react-hooks/exhaustive-deps -- once per blocked move
  return null;
}

/** [guard] runs an action at once, or, with unsaved changes, keeps it as [leaving] until the person
 *  chooses. Leaving the page (links, Back, moves made in code) and closing the tab are guarded too;
 *  the page renders [blocker] (nothing to see). */
export function useUnsaved() {
  const navigate = useNavigate();
  const dataRouter = useContext(UNSAFE_DataRouterContext) !== null;
  const dirty = useRef(false);
  const [leaving, setLeaving] = useState<null | (() => void)>(null);
  const blocked = useRef<Blocked | null>(null);
  // part of the editor's key: discarding starts it again from what is saved
  const [round, setRound] = useState(0);
  const onDirty = useCallback((d: boolean) => {
    dirty.current = d;
  }, []);
  const guard = useCallback((go: () => void) => {
    if (dirty.current) setLeaving(() => go);
    else go();
  }, []);
  const onBlocked = useCallback((b: Blocked) => {
    blocked.current = b;
    setLeaving(() => () => b.proceed());
  }, []);
  useEffect(() => {
    const unload = (e: BeforeUnloadEvent) => {
      if (dirty.current) e.preventDefault();
    };
    const link = (e: MouseEvent) => {
      const a = (e.target as Element).closest?.("a[href]");
      if (!dirty.current || !(a instanceof HTMLAnchorElement) || e.button || e.metaKey || e.ctrlKey || e.shiftKey) return;
      if (a.target === "_blank" || a.origin !== window.location.origin) return;
      if (a.pathname === window.location.pathname && a.hash) return; // a jump within this page (the skip link)
      e.preventDefault();
      e.stopPropagation();
      setLeaving(() => () => navigate(a.pathname + a.search + a.hash));
    };
    window.addEventListener("beforeunload", unload);
    document.addEventListener("click", link, true);
    return () => {
      window.removeEventListener("beforeunload", unload);
      document.removeEventListener("click", link, true);
    };
  }, [navigate]);
  return {
    onDirty,
    guard,
    round,
    leaving: leaving !== null,
    blocker: dataRouter ? <LeaveBlocker when={() => dirty.current} onBlocked={onBlocked} /> : null,
    stay: () => {
      blocked.current?.reset();
      blocked.current = null;
      setLeaving(null);
    },
    leave: () => {
      dirty.current = false;
      blocked.current = null;
      setLeaving(null);
      setRound((n) => n + 1);
      leaving?.();
    },
  };
}
