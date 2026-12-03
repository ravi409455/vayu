/** Changes typed into an editor but not saved yet: ask before they are lost (owner, 2026-12-03). */
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

/** Tells the page whether its open editor has changes not saved yet; a closed editor has none. */
export function useReportDirty(dirty: boolean, onDirty?: (dirty: boolean) => void) {
  useEffect(() => onDirty?.(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty?.(false), [onDirty]);
}

/** [guard] runs an action at once, or, with unsaved changes, keeps it as [leaving] until the person
 *  chooses. Links out of the page and closing the tab are guarded too. */
export function useUnsaved() {
  const navigate = useNavigate();
  const dirty = useRef(false);
  const [leaving, setLeaving] = useState<null | (() => void)>(null);
  // part of the editor's key: discarding starts it again from what is saved
  const [round, setRound] = useState(0);
  const onDirty = useCallback((d: boolean) => {
    dirty.current = d;
  }, []);
  const guard = useCallback((go: () => void) => {
    if (dirty.current) setLeaving(() => go);
    else go();
  }, []);
  useEffect(() => {
    const unload = (e: BeforeUnloadEvent) => {
      if (dirty.current) e.preventDefault();
    };
    const link = (e: MouseEvent) => {
      const a = (e.target as Element).closest?.("a[href]");
      if (!dirty.current || !(a instanceof HTMLAnchorElement) || e.button || e.metaKey || e.ctrlKey || e.shiftKey) return;
      if (a.target === "_blank" || a.origin !== window.location.origin) return;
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
    stay: () => setLeaving(null),
    leave: () => {
      dirty.current = false;
      setLeaving(null);
      setRound((n) => n + 1);
      leaving?.();
    },
  };
}
