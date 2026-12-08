import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";

/** Open/close for a small pop-over under its button: a click outside or Escape closes it. */
export function usePopover(): [boolean, (open: boolean) => void, RefObject<HTMLSpanElement>] {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // Escape closes only this list, never the dialog it sits in (and what was typed there)
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
      box.current?.querySelector("button")?.focus(); // back to the box that opened it
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc, true);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc, true);
    };
  }, [open]);
  return [open, setOpen, box];
}

export type PickOption = { value: string; label: string };

/** "Delhi", "Delhi +2", or the "All …" words when nothing is picked. */
export function pickedText(options: PickOption[], value: string[], all: string): string {
  if (value.length === 0) return all;
  const first = options.find((o) => o.value === value[0])?.label ?? value[0]!;
  return value.length === 1 ? first : `${first} +${value.length - 1}`;
}

/** A filter that takes several values: a box ("All cities", "Delhi", "Delhi +2") whose pop-over
 *  lists ticks. "All …" sits apart at the top and clears the picks; a long list gets a search box. */
export function MultiPick({
  label,
  all,
  options,
  value,
  onChange,
  children,
  fixed,
}: {
  label: string; // "City": names the box for screen readers and tests
  all: string; // "All cities"
  options: PickOption[];
  value: string[];
  onChange: (value: string[]) => void;
  children?: ReactNode; // a note at the bottom of the pop-over
  /** a button that always reads this (e.g. "Columns"): it opens settings, it is not a filter */
  fixed?: string;
}) {
  const [open, setOpen, box] = usePopover();
  const [find, setFind] = useState("");
  useEffect(() => {
    if (!open) setFind(""); // each opening starts with the whole list
  }, [open]);
  const shown = find ? options.filter((o) => o.label.toLowerCase().includes(find.toLowerCase())) : options;
  const flip = (v: string) => onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
  return (
    <span className="multi-pick" ref={box}>
      <button
        type="button"
        className={`pick-box${value.length && !fixed ? " set" : ""}`}
        aria-label={`${label}: ${pickedText(options, value, all)}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <span className="pick-text">{fixed ?? pickedText(options, value, all)}</span>
        <ChevronDown size={14} aria-hidden />
      </button>
      {open && (
        <div className="filter-pop pick-pop" role="dialog" aria-label={label}>
          {options.length > 8 && (
            <input
              autoFocus
              aria-label={`Find ${label.toLowerCase()}`}
              placeholder="Find…"
              value={find}
              onChange={(e) => setFind(e.target.value)}
            />
          )}
          <label className={`pick-all${value.length ? "" : " on"}`}>
            <input type="checkbox" checked={value.length === 0} onChange={() => onChange([])} />
            {all}
          </label>
          <div className="pick-list">
            {shown.map((o) => (
              <label key={o.value}>
                <input type="checkbox" checked={value.includes(o.value)} onChange={() => flip(o.value)} />
                {o.label}
              </label>
            ))}
            {shown.length === 0 && <p className="muted small">Nothing matches.</p>}
          </div>
          {children}
        </div>
      )}
    </span>
  );
}
