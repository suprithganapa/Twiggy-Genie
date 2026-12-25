import { flushSync } from "react-dom";
import { useTuning } from "./motion/tokens";

export type Theme = "dark" | "light";
const KEY = "tg-theme", system = matchMedia("(prefers-color-scheme: dark)");

export const currentTheme = (): Theme => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");
const paint = (theme: Theme) => {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
};
const saved = () => { try { return localStorage.getItem(KEY); } catch { return null; } };

/** Follows the system until the person picks a theme themselves. */
export function followSystem(apply: (t: Theme) => void) {
  paint(currentTheme());
  system.addEventListener("change", (e) => { if (!saved()) reveal(e.matches ? "dark" : "light", apply); });
}
export function choose(theme: Theme, apply: (t: Theme) => void, from?: Element | null) {
  try { localStorage.setItem(KEY, theme); } catch { /* the choice lasts for this visit */ }
  reveal(theme, apply, from);
}

/** Opens the new theme as a circle centred on the control that asked for it. */
function reveal(theme: Theme, apply: (t: Theme) => void, from?: Element | null) {
  const root = document.documentElement, swap = () => { paint(theme); flushSync(() => apply(theme)); };
  const { calm, speed } = useTuning.getState();
  if (calm || matchMedia("(prefers-reduced-motion: reduce)").matches || document.hidden) return swap();
  if (!("startViewTransition" in document)) {
    root.dataset.fading = ""; swap(); setTimeout(() => delete root.dataset.fading, 380);
    return;
  }
  const r = from?.getBoundingClientRect(), x = r ? r.x + r.width / 2 : innerWidth / 2, y = r ? r.y + r.height / 2 : 0;
  const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  const change = document.startViewTransition(swap);
  change.ready.then(() => root.animate({ clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
    { duration: 620 / speed, easing: "cubic-bezier(.4,0,.2,1)", fill: "both", pseudoElement: "::view-transition-new(root)" })).catch(() => undefined); // skipped by a second click: the theme is already applied
}
