import { animate } from "framer-motion";
import { ease } from "./tokens";

/** Sends a short-lived copy of something from one place on screen to another. Decorative, hidden from assistive tech. */
export async function fly(from: DOMRect, to: DOMRect, look: { text?: string; color: string }): Promise<void> {
  const el = document.createElement("div");
  el.setAttribute("aria-hidden", "true");
  Object.assign(el.style, { position: "fixed", left: "0", top: "0", zIndex: "80", pointerEvents: "none", whiteSpace: "nowrap", willChange: "transform",
    ...(look.text ? { font: "600 14px var(--font-sans)", color: look.color, padding: "2px 4px" } : { width: "26px", height: "26px", borderRadius: "50%", background: look.color, boxShadow: `0 0 0 3px var(--bg)` }) });
  if (look.text) el.textContent = look.text;
  document.body.append(el);
  const w = el.offsetWidth / 2, h = el.offsetHeight / 2, mid = (r: DOMRect) => [r.x + r.width / 2 - w, r.y + r.height / 2 - h];
  const [x0, y0] = mid(from), [x1, y1] = mid(to), t = ease("shared");
  try {
    await animate(el, { x: [x0, x1], y: [y0, y1], scale: look.text ? [1.1, 0.9] : [1, 0.45], opacity: [1, 1, 0] },
      { x: { duration: t.duration, ease: "easeIn" }, y: { duration: t.duration, ease: "easeOut" }, scale: t, opacity: { duration: t.duration, times: [0, 0.8, 1] } });
  } finally { el.remove(); }
}

export const visible = (el: Element | null | undefined): el is Element => {
  if (!el) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
};
