import { motion } from "framer-motion";
import { useId, useRef } from "react";
import { spring } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";

/** Sun and moon are one shape: the disc grows while a second disc slides in and bites the crescent out of it. */
export function ThemeToggle({ label }: { label?: boolean }) {
  const { theme, setTheme } = useGenie(), icon = useRef<SVGSVGElement>(null), id = useId(), dark = theme === "dark", go = spring("travel");
  return (
    <button type="button" role="switch" aria-checked={dark} aria-label="Dark theme" onClick={() => setTheme(dark ? "light" : "dark", icon.current)} className="inline-flex items-center gap-3 min-h-11 min-w-11 justify-center text-sm text-soft hover:text-ink">
      <motion.svg ref={icon} width="20" height="20" viewBox="0 0 24 24" aria-hidden initial={false} animate={{ rotate: dark ? -30 : 0 }} transition={go}>
        <mask id={id}><rect width="24" height="24" fill="white" /><motion.circle r="8" initial={false} animate={{ cx: dark ? 17 : 30, cy: dark ? 7.5 : -4 }} transition={go} fill="black" /></mask>
        <motion.circle cx="12" cy="12" initial={false} animate={{ r: dark ? 9 : 4.6 }} transition={go} fill="currentColor" mask={`url(#${id})`} />
        <motion.g initial={false} animate={{ rotate: dark ? 60 : 0, scale: dark ? 0.4 : 1, opacity: dark ? 0 : 1 }} transition={go}>
          {Array.from({ length: 8 }, (_, i) => <line key={i} x1="12" y1="1.6" x2="12" y2="4.2" transform={`rotate(${i * 45} 12 12)`} stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" />)}</motion.g>
      </motion.svg>{label && <span>{dark ? "Dark theme" : "Light theme"}</span>}</button>
  );
}
