import { AnimatePresence, motion, useDragControls, useMotionTemplate, useMotionValue, useSpring } from "framer-motion";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useDialog } from "../../hooks/useDialog";
import { useFinePointer, useReducedMotion } from "../../hooks/useReducedMotion";
import { inr } from "../../lib/api";
import { ease, spring } from "../../lib/motion/tokens";

/** Leans up to 6px toward the pointer. Never used on anything that confirms an order. */
export function Magnetic({ children, className }: { children: ReactNode; className?: string }) {
  const fine = useFinePointer(), still = useReducedMotion(), live = fine && !still, x = useSpring(0, { stiffness: 220, damping: 18 }), y = useSpring(0, { stiffness: 220, damping: 18 });
  const move = (e: React.PointerEvent) => { if (!live) return; const r = e.currentTarget.getBoundingClientRect(), k = (v: number, half: number) => Math.max(-6, Math.min(6, (v / half) * 6)); x.set(k(e.clientX - r.x - r.width / 2, r.width / 2)); y.set(k(e.clientY - r.y - r.height / 2, r.height / 2)); };
  return <motion.div className={className} style={{ x, y }} onPointerMove={move} onPointerLeave={() => { x.set(0); y.set(0); }}>{children}</motion.div>;
}

/** Velocity Tilt plus Spotlight. Only the card under the pointer reacts, by at most 3 degrees. */
export function TiltCard({ children, className = "" }: { children: ReactNode; className?: string }) {
  const fine = useFinePointer(), still = useReducedMotion(), live = fine && !still, rotateX = useSpring(0, { stiffness: 260, damping: 26 }), rotateY = useSpring(0, { stiffness: 260, damping: 26 });
  const mx = useMotionValue(-300), my = useMotionValue(-300), light = useMotionTemplate`radial-gradient(220px circle at ${mx}px ${my}px, color-mix(in srgb, var(--ember) 13%, transparent), transparent)`;
  const move = (e: React.PointerEvent) => { if (!live) return; const r = e.currentTarget.getBoundingClientRect(), px = (e.clientX - r.x) / r.width, py = (e.clientY - r.y) / r.height; mx.set(e.clientX - r.x); my.set(e.clientY - r.y); rotateY.set((px - 0.5) * 6); rotateX.set((0.5 - py) * 6); };
  return <motion.div className={`relative ${className}`} style={{ rotateX, rotateY, transformPerspective: 900 }} onPointerMove={move} onPointerLeave={() => { rotateX.set(0); rotateY.set(0); mx.set(-300); my.set(-300); }}>{live && <motion.span aria-hidden className="absolute inset-0 pointer-events-none" style={{ background: light }} />}{children}</motion.div>;
}

/** Rolling Price Counter. Rolls to the amount the server sent; screen readers get the plain text. */
export function Rolling({ value, format = inr, className = "" }: { value: number; format?: (n: number) => string; className?: string }) {
  const text = format(value), chars = [...text];
  return <span className={`num relative inline-flex ${className}`}><span className="sr-only">{text}</span><span aria-hidden className="inline-flex items-start overflow-hidden h-[1.2em] leading-[1.2em] select-none">{chars.map((c, i) => /\d/.test(c)
    ? <motion.span key={chars.length - i} className="flex flex-col" initial={{ y: "0%" }} animate={{ y: `${-c * 10}%` }} transition={spring("travel")}>{[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((d) => <span key={d}>{d}</span>)}</motion.span>
    : <span key={`${chars.length - i}${c}`} className="whitespace-pre">{c}</span>)}</span></span>;
}

/** Skeleton Handoff: both occupy one grid cell, so the content fades in where its outline already stood. */
export function Handoff({ ready, skeleton, children }: { ready: boolean; skeleton: ReactNode; children: ReactNode }) {
  return <div className="grid [&>*]:[grid-area:1/1] [&>*]:min-w-0"><AnimatePresence initial={false}>{ready ? <motion.div key="content" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={ease("component")}>{children}</motion.div>
    : <motion.div key="skeleton" aria-label="Loading" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={ease("micro")}>{skeleton}</motion.div>}</AnimatePresence></div>;
}

/** Draws a line around its parent once. The caller decides when that is deserved. */
export function BorderTrace({ color = "var(--mint)", delay = 0 }: { color?: string; delay?: number }) {
  return <svg aria-hidden className="absolute inset-0 size-full pointer-events-none overflow-visible"><motion.rect width="100%" height="100%" rx="6" fill="none" stroke={color} strokeWidth="1.5" initial={{ pathLength: 0, opacity: 0 }} animate={{ pathLength: 1, opacity: 1 }} transition={{ ...ease("signature", delay), opacity: { duration: 0.01, delay } }} /></svg>;
}

/** Origin-Aware Menu: grows out of its trigger and folds back into it. */
export function Popover({ trigger, label, children, className }: { trigger: ReactNode; label: string; children: (close: () => void) => ReactNode; className?: string }) {
  const [at, setAt] = useState<DOMRect | null>(null), button = useRef<HTMLButtonElement>(null);
  return <><button ref={button} type="button" aria-haspopup="dialog" aria-expanded={!!at} className={className} onClick={() => setAt(at ? null : button.current!.getBoundingClientRect())}>{trigger}</button>
    {createPortal(<AnimatePresence>{at && <PopBody key="pop" at={at} label={label} close={() => setAt(null)}>{children(() => setAt(null))}</PopBody>}</AnimatePresence>, document.body)}</>;
}
function PopBody({ at, label, close, children }: { at: DOMRect; label: string; close: () => void; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null), W = 264, left = Math.max(12, Math.min(innerWidth - W - 12, at.x)), below = at.bottom + 260 < innerHeight;
  useDialog(box, close);
  return <><div className="fixed inset-0 z-60" onPointerDown={close} /><motion.div ref={box} role="dialog" aria-label={label} tabIndex={-1} className="fixed z-60 bg-raise border border-strong p-4 shadow-2xl shadow-black/40"
    style={{ left, width: W, borderRadius: 8, ...(below ? { top: at.bottom + 8 } : { bottom: innerHeight - at.top + 8 }), transformOrigin: `${at.x + at.width / 2 - left}px ${below ? "-8px" : "calc(100% + 8px)"}` }} initial={{ opacity: 0, scale: 0.4 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.4 }} transition={{ ...spring("snappy"), opacity: ease("tap") }}>{children}</motion.div></>;
}

/** Spring Bottom Sheet: drag the handle down, press Escape, or tap outside. */
export function Sheet({ open, close, label, children, only = "" }: { open: boolean; close: () => void; label: string; children: ReactNode; only?: string }) {
  return createPortal(<AnimatePresence>{open && <SheetBody key="sheet" close={close} label={label} only={only}>{children}</SheetBody>}</AnimatePresence>, document.body);
}
function SheetBody({ close, label, children, only }: { close: () => void; label: string; children: ReactNode; only: string }) {
  const box = useRef<HTMLDivElement>(null), drag = useDragControls();
  useDialog(box, close);
  useEffect(() => { const m = matchMedia("(min-width: 1024px)"), f = () => m.matches && only && close(); m.addEventListener("change", f); return () => m.removeEventListener("change", f); }, [close, only]);
  return <motion.div className={`${only} fixed inset-0 z-40`} exit={{ opacity: 1 }}><motion.div className="absolute inset-0 bg-black/60" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={close} />
    <motion.div ref={box} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1} className="absolute bottom-0 inset-x-0 mx-auto max-w-xl bg-bg border-t border-x border-line max-h-[86dvh] flex flex-col pb-[env(safe-area-inset-bottom)]" style={{ borderTopLeftRadius: 14, borderTopRightRadius: 14 }} initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }} transition={spring("settle")}
      drag="y" dragListener={false} dragControls={drag} dragConstraints={{ top: 0, bottom: 0 }} dragElastic={{ top: 0, bottom: 0.9 }} onDragEnd={(_, i) => { if (i.offset.y > 110 || i.velocity.y > 500) close(); }}>
      <div className="flex items-center justify-between px-5 pt-3 pb-1 touch-none cursor-grab" onPointerDown={(e) => { if (!(e.target as Element).closest("button")) drag.start(e); }}><span className="w-14" /><span aria-hidden className="h-1 w-10 rounded-full bg-strong" /><button type="button" className="w-14 min-h-10 text-sm text-soft text-right" onClick={close}>Close</button></div>
      <div className="overflow-y-auto overscroll-contain">{children}</div></motion.div></motion.div>;
}
