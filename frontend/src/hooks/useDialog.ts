import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE = 'button:not([disabled]), input:not([disabled]), select, textarea, a[href], summary, [tabindex="0"]';

/** Focus moves in, stays in, and returns to where it came from. Escape closes. */
export function useDialog(ref: RefObject<HTMLElement | null>, close: () => void, first?: string) {
  const latest = useRef(close);
  latest.current = close;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null, box = ref.current;
    (box?.querySelector<HTMLElement>(first ?? FOCUSABLE) ?? box)?.focus({ preventScroll: true });
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); latest.current(); }
      if (e.key !== "Tab" || !box) return;
      const all = [...box.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
      if (!all.length) return;
      const edge = e.shiftKey ? all[0] : all[all.length - 1];
      if (document.activeElement === edge || !box.contains(document.activeElement)) { e.preventDefault(); (e.shiftKey ? all[all.length - 1] : all[0]).focus(); }
    };
    document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("keydown", key, true); if (before?.isConnected) before.focus({ preventScroll: true }); };
  }, [ref, first]);
}
