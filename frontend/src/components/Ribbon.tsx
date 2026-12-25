import { AnimatePresence, motion } from "framer-motion";
import { Lock } from "lucide-react";
import { useState } from "react";
import { DIETS, GOAL, inr, nice, OCCASION } from "../lib/api";
import { ease, spring } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import { Popover } from "./motion/surfaces";

/** Locked rules on the left (profile, enforced by the server); this order's own limits on the right, each editable. */
export function Ribbon() {
  const { me, limits, craving, send, go, busy, view } = useGenie();
  if (!me) return null;
  const { min_spice: lo, max_spice: hi } = craving, want = craving.cuisine ?? craving.query;
  const spice = hi != null && lo == null ? `Spice up to ${hi}` : lo ? `Spice ${lo} or more` : null;
  const extra = (limits.exclude_allergens ?? []).filter((a) => !me.allergens.includes(a)), own = limits.diet && limits.diet !== me.diet;
  const locked: [string, string][] = [[own ? "home-diet" : "diet", DIETS[me.diet]], ...me.allergens.map((a) => [`no-${a}`, `No ${nice(a)}`] as [string, string])];
  const plain: [string, string][] = [...(own ? [["diet", `${DIETS[limits.diet!]} this time`] as [string, string]] : []), ...extra.map((a) => [`no-${a}`, `No ${nice(a)} this time`] as [string, string]), ...(want ? [["want", want] as [string, string]] : []), ...(spice ? [["spice", spice] as [string, string]] : []),
    ...(craving.occasion ? [["occasion", OCCASION[craving.occasion]] as [string, string]] : []), ...(craving.goals ?? []).map((g: string) => [`goal-${g}`, GOAL[g]] as [string, string]), ...(craving.exclude_cuisines ?? []).map((c: string) => [`not-${c}`, `No ${c}`] as [string, string])];
  const tell = (text: string) => { if (view !== "genie") go("genie"); void send(text); };
  const pill = "inline-flex items-center gap-1.5 px-3 min-h-8 text-sm rounded-md whitespace-nowrap", edit = `${pill} border border-line hover:border-ember aria-expanded:border-ember`;
  const chip = (k: string, label: string, body: React.ReactNode) => <motion.span layout key={`${k}-${label}`} data-chip={k} className="shrink-0" initial={{ opacity: 0, scale: 0.7 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.7 }} transition={{ ...spring("snappy"), opacity: ease("micro") }}>{body}</motion.span>;
  const budget = limits.max_total ? `Under ${inr(limits.max_total)}` : me.budget_inr ? `Usual ${inr(me.budget_inr)}` : "Any budget", time = limits.max_eta_minutes ? `Within ${limits.max_eta_minutes} min` : "Any time";
  return (
    <motion.div layoutScroll initial={{ opacity: 0, y: -12 }} animate={{ opacity: 1, y: 0 }} transition={ease("shared")} className="relative border-b border-line px-4 sm:px-6 py-2 flex items-center gap-2 overflow-x-auto shrink-0 [scrollbar-width:none]" role="group" aria-label="Rules for this order">
      <button className="text-sm text-soft shrink-0 pr-1 min-h-9 hover:text-ink" onClick={() => go("profile")} title="Change your city in your profile">{me.city}</button>
      {locked.map(([k, l]) => <span key={k} data-chip={k} className={`${pill} shrink-0 text-mint`} style={{ background: "color-mix(in srgb, var(--mint) 12%, transparent)" }} title="From your profile. Can't be changed in chat."><Lock size={12} aria-label="Locked" />{l}</span>)}
      <span className="w-px h-5 bg-line shrink-0 mx-1" />
      <AnimatePresence mode="popLayout" initial={false}>
        {chip("budget", budget, <Popover label="Budget for this order" className={edit} trigger={budget}>{(close) => <Limit word="Budget" unit="₹" presets={[200, 300, 500]} now={limits.max_total} busy={busy} pick={(n) => { close(); tell(`keep it under ${n}`); }} />}</Popover>)}
        {chip("time", time, <Popover label="Delivery time for this order" className={edit} trigger={time}>{(close) => <Limit word="Minutes" unit="min" presets={[20, 30, 45]} now={limits.max_eta_minutes} busy={busy} pick={(n) => { close(); tell(`within ${n} minutes`); }} />}</Popover>)}
        {plain.map(([k, label]) => chip(k, label, <span className={`${pill} border border-line`}>{label}</span>))}
      </AnimatePresence>
    </motion.div>
  );
}

function Limit({ word, unit, presets, now, busy, pick }: { word: string; unit: string; presets: number[]; now?: number; busy: boolean; pick: (n: number) => void }) {
  const [v, setV] = useState("");
  return <form onSubmit={(e) => { e.preventDefault(); if (+v > 0) pick(+v); }}>
    <div className="flex gap-2">{presets.map((n) => <button type="button" key={n} disabled={busy} aria-pressed={n === now} className={`btn flex-1 px-0 num ${n === now ? "bg-selected text-ink border border-(--brand)" : "btn-line"}`} onClick={() => pick(n)}>{unit === "₹" ? inr(n) : `${n} min`}</button>)}</div>
    <div className="flex gap-2 mt-3"><input className="field num min-h-10" type="number" min={1} aria-label={word} placeholder={`Other (${unit})`} value={v} onChange={(e) => setV(e.target.value)} /><button className="btn btn-ember" disabled={busy || !(+v > 0)}>Set</button></div></form>;
}
