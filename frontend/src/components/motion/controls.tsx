import { animate, AnimatePresence, motion, useMotionValue, useTransform, type AnimationPlaybackControls } from "framer-motion";
import { Minus, Plus, TriangleAlert } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useReducedMotion } from "../../hooks/useReducedMotion";
import { ease, HOLD_SECONDS, spring } from "../../lib/motion/tokens";

/** Toggle Squash: the thumb stretches along its travel and settles. */
export function Switch({ on, onChange, label, disabled }: { on: boolean; onChange: (on: boolean) => void; label: string; disabled?: boolean }) {
  const squash = useMotionValue(1), calm = useReducedMotion(), first = useRef(true);
  useEffect(() => { if (first.current) { first.current = false; return; } if (!calm) animate(squash, [1, 1.35, 1], ease("component")); }, [on, calm, squash]);
  return (
    <button type="button" role="switch" aria-checked={on} disabled={disabled} onClick={() => onChange(!on)} className="inline-flex items-center gap-3 min-h-10 text-sm text-soft hover:text-ink">
      <span className="relative w-11 h-6 rounded-full border border-strong transition-colors shrink-0" style={{ background: on ? "var(--action)" : "var(--raise2)" }}>
        <motion.span className="absolute top-[3px] left-[3px] size-4 rounded-full" initial={false} animate={{ x: on ? 20 : 0 }} transition={spring("snappy")} style={{ scaleX: squash, background: on ? "var(--on-action)" : "var(--ink)" }} /></span>{label}</button>
  );
}

/** Tap Pill Glide: one indicator that travels between options. Arrow keys move it, like any radio group. */
export function GlideTabs<T extends string>({ options, value, onChange, label }: { options: [T, ReactNode][]; value: T; onChange: (v: T) => void; label: string }) {
  const id = useId(), box = useRef<HTMLDivElement>(null);
  const move = (step: number) => { const i = (options.findIndex(([v]) => v === value) + step + options.length) % options.length; onChange(options[i][0]); box.current?.querySelectorAll("button")[i].focus(); };
  return (
    <div ref={box} role="radiogroup" aria-label={label} className="inline-flex border border-line rounded-md p-0.5" onKeyDown={(e) => { const s = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (s) { e.preventDefault(); move(s); } }}>
      {options.map(([v, text]) => <button type="button" key={v} role="radio" aria-checked={v === value} tabIndex={v === value ? 0 : -1} onClick={() => onChange(v)} className={`relative min-h-9 px-3 text-sm font-medium transition-colors ${v === value ? "text-ink" : "text-soft hover:text-ink"}`}>
        {v === value && <motion.span layoutId={id} className="absolute inset-0 bg-selected" style={{ borderRadius: 5 }} transition={spring("settle")} />}<span className="relative inline-flex items-center gap-2">{text}</span></button>)}
    </div>
  );
}

export function Spinner() {
  return <svg width="18" height="18" viewBox="0 0 18 18" className="animate-spin motion-reduce:animate-none" aria-hidden><circle cx="9" cy="9" r="7" fill="none" stroke="currentColor" strokeOpacity=".3" strokeWidth="2" /><path d="M9 2a7 7 0 0 1 7 7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>;
}
export function DrawnCheck({ size = 20, delay = 0 }: { size?: number; delay?: number }) {
  return <svg width={size} height={size} viewBox="0 0 20 20" aria-hidden><motion.path d="M4 10.5l4 4 8-9" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={ease("component", delay)} /></svg>;
}

export type Phase = "idle" | "pending" | "done" | "failed";
const Swap = ({ id, children }: { id: string; children: ReactNode }) => <AnimatePresence mode="popLayout" initial={false}><motion.span key={id} className="inline-flex items-center justify-center gap-2" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={ease("micro")}>{children}</motion.span></AnimatePresence>;

/** Button to Progress: shows the state of the promise it started, and nothing else. No percentages. */
export function ActionButton({ act, children, busy = "Working", done, className = "btn btn-ember", disabled, submit }: { act?: () => Promise<unknown>; children: ReactNode; busy?: string; done?: string; className?: string; disabled?: boolean; submit?: Phase }) {
  const [own, setOwn] = useState<Phase>("idle"), alive = useRef(true), phase = submit ?? own;
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { if (own !== "done" && own !== "failed") return; const t = setTimeout(() => setOwn("idle"), 1500); return () => clearTimeout(t); }, [own]);
  const run = async () => { if (!act || phase === "pending") return; setOwn("pending"); let ok: unknown; try { ok = await act(); } catch { ok = false; } if (alive.current) setOwn(ok === false ? "failed" : done ? "done" : "idle"); };
  return <button type={act ? "button" : "submit"} className={`${className} overflow-hidden`} disabled={disabled || phase === "pending"} aria-busy={phase === "pending"} onClick={act && (() => void run())}>
    <Swap id={phase}>{phase === "pending" ? <><Spinner />{busy}</> : phase === "done" ? <><DrawnCheck />{done}</> : phase === "failed" ? <><TriangleAlert size={16} />Try again</> : children}</Swap></button>;
}

/** Hold to Confirm. A pointer must stay down for the full time; the keyboard, screen readers and anyone who prefers it use two separate presses. */
export function HoldButton({ label, again, pending, done, phase, disabled, onConfirm }: { label: string; again: string; pending: string; done: string; phase: Phase; disabled?: boolean; onConfirm: () => void }) {
  const fill = useMotionValue(0), run = useRef<AnimationPlaybackControls | null>(null), [armed, setArmed] = useState(0), [hint, setHint] = useState(false);
  const clip = useTransform(fill, (p) => `inset(0 ${100 - p * 100}% 0 0)`), idle = phase === "idle" || phase === "failed", off = disabled || !idle;
  useEffect(() => { if (!armed) return; const t = setTimeout(() => setArmed(0), 6000); return () => clearTimeout(t); }, [armed]);
  useEffect(() => { if (off) { run.current?.stop(); run.current = null; } if (phase === "idle") fill.set(0); }, [off, phase, fill]);
  useEffect(() => () => run.current?.stop(), []);
  const fire = () => { run.current = null; setArmed(0); setHint(false); navigator.vibrate?.(18); onConfirm(); };
  const down = (e: React.PointerEvent) => { if (off || armed || e.button !== 0) return; navigator.vibrate?.(6); run.current?.stop(); run.current = animate(fill, 1, { duration: HOLD_SECONDS * (1 - fill.get()), ease: "linear", onComplete: fire }); };
  const up = () => { if (!run.current) return; run.current.stop(); run.current = null; setHint(true); animate(fill, 0, ease("component")); };
  const click = (e: React.MouseEvent) => {
    if (off) return;
    if (armed) { if (Date.now() - armed > 350) fire(); } else if (e.detail === 0) setArmed(Date.now()); // detail 0 = keyboard or assistive technology
  };
  const text = phase === "pending" ? <><Spinner />{pending}</> : phase === "done" ? <><DrawnCheck />{done}</> : armed ? again : label;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <button type="button" disabled={off} onPointerDown={down} onPointerUp={up} onPointerLeave={up} onPointerCancel={up} onContextMenu={(e) => e.preventDefault()} onClick={click} onKeyDown={(e) => { if (e.repeat) e.preventDefault(); }} aria-busy={phase === "pending"}
        className="relative overflow-hidden rounded-md min-h-13 min-w-60 px-6 font-semibold text-base select-none touch-manipulation border disabled:opacity-100 transition-colors" style={{ borderColor: phase === "done" ? "var(--mint)" : disabled ? "var(--line-strong)" : "var(--ember)", color: phase === "done" ? "var(--mint)" : disabled ? "var(--faint)" : "var(--ink)", background: phase === "done" || disabled ? "transparent" : "color-mix(in srgb, var(--ember) 22%, transparent)", WebkitTouchCallout: "none" }}>
        <Swap id={`${phase}${!!armed}`}>{text}</Swap>
        {idle && !disabled && <motion.span aria-hidden className="absolute inset-0 grid place-items-center bg-action text-onaction" style={{ clipPath: clip }}>{armed ? again : label}</motion.span>}
      </button>
      {idle && !disabled && !armed && <button type="button" className="text-sm text-soft underline underline-offset-4 decoration-(--line-strong) hover:text-ink min-h-10" onClick={() => setArmed(Date.now())}>{hint ? "Keep holding, or use two clicks" : "Use two clicks instead"}</button>}
      <span className="sr-only" role="status">{armed ? again : ""}</span>
    </div>
  );
}

/** Elastic stepper: the number rolls in the direction it changed. `busy` blocks repeats until the server has answered. */
export function Stepper({ value, onChange, label, disabled, busy }: { value: number; onChange: (n: number) => void; label: string; disabled?: boolean; busy?: boolean }) {
  const was = useRef(value), up = value >= was.current;
  useEffect(() => { was.current = value; }, [value]);
  const b = "grid place-items-center size-9 text-soft hover:text-ink hover:bg-raise2 disabled:opacity-40", go = (n: number) => { if (!busy && n >= 0 && n <= 50) onChange(n); };
  return (
    <span className="inline-flex items-center rounded-md border border-strong overflow-hidden" aria-busy={busy}>
      <motion.button type="button" whileTap={{ scale: 0.8 }} transition={spring("snappy")} className={b} disabled={disabled} aria-label={`One less ${label}`} onClick={() => go(value - 1)}><Minus size={14} /></motion.button>
      <span className="num relative w-7 h-6 overflow-hidden text-center text-sm leading-6" aria-live="polite"><AnimatePresence initial={false} mode="popLayout"><motion.span key={value} className="block w-7" initial={{ y: up ? 20 : -20 }} animate={{ y: 0 }} exit={{ y: up ? -20 : 20 }} transition={spring("snappy")}>{value}</motion.span></AnimatePresence></span>
      <motion.button type="button" whileTap={{ scale: 0.8 }} transition={spring("snappy")} className={b} disabled={disabled || value >= 50} aria-label={`One more ${label}`} onClick={() => go(value + 1)}><Plus size={14} /></motion.button>
    </span>
  );
}

const HEART = "M10 17S2.5 12.6 2.5 7.4A4 4 0 0 1 10 5.4a4 4 0 0 1 7.5 2C17.5 12.6 10 17 10 17z";
/** Liquid Heart: fills from below. The parent owns the state, so a failed save simply drains it again. */
export function LiquidHeart({ on, onToggle, label, disabled }: { on: boolean; onToggle: () => void; label: string; disabled?: boolean }) {
  const id = useId(), calm = useReducedMotion(), [burst, setBurst] = useState(0), was = useRef(on);
  useEffect(() => { if (on && !was.current && !calm) setBurst((n) => n + 1); was.current = on; }, [on, calm]);
  return (
    <motion.button type="button" whileTap={{ scale: 0.82 }} transition={spring("snappy")} aria-pressed={on} aria-label={label} title={label} disabled={disabled} onClick={onToggle} className="relative size-10 grid place-items-center shrink-0">
      <svg width="22" height="22" viewBox="0 0 20 20" aria-hidden><clipPath id={id}><motion.rect x="0" width="20" height="20" initial={false} animate={{ y: on ? 0 : 19 }} transition={spring("travel")} /></clipPath><path d={HEART} fill="none" stroke={on ? "var(--ember)" : "var(--soft)"} strokeWidth="1.5" /><path d={HEART} fill="var(--ember)" clipPath={`url(#${id})`} /></svg>
      {burst > 0 && <span key={burst} aria-hidden className="absolute inset-1/2">{[0, 1, 2, 3, 4, 5].map((i) => <motion.span key={i} className="absolute size-1 -m-0.5 rounded-full bg-ember" initial={{ x: 0, y: 0, opacity: 1 }} animate={{ x: Math.cos(i * 1.047) * 17, y: Math.sin(i * 1.047) * 17, opacity: 0 }} transition={ease("shared")} />)}</span>}
    </motion.button>
  );
}
