import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUp, Mic } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { api } from "../lib/api";
import { evidence } from "../lib/evidence";
import { fly, visible } from "../lib/motion/flight";
import { ease, spring, stagger } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import type { Message } from "../lib/types";
import { Generative } from "./Generative";
import { GlassBox, ToolBeam } from "./GlassBox";
import { Handoff, Magnetic } from "./motion/surfaces";
import { Orb } from "./Orb";
import { ThemeToggle } from "./ThemeToggle";

const REFINE = ["Make it two", "Less spicy", "Something cheaper", "Within 25 minutes"];

/** The craving composer. Large on the landing; in a conversation it opens up when focused. */
export function Composer({ large, autoFocus }: { large?: boolean; autoFocus?: boolean }) {
  const { ask, busy, set, me, cart } = useGenie(), id = useId();
  const [text, setText] = useState(""), [open, setOpen] = useState(false);
  const submit = () => { if (text.trim() && !busy) { ask(text.trim()); setText(""); } };
  return (
    <div onFocus={() => setOpen(true)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
      <AnimatePresence initial={false}>{!large && open && !text && !!cart?.items.length && !busy && <motion.div className="flex gap-2 pb-2 overflow-x-auto [scrollbar-width:none]" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }} transition={ease("micro")}>
        {REFINE.map((r) => <button key={r} type="button" className="btn btn-line min-h-9 px-3 font-medium shrink-0" onClick={() => ask(r)}>{r}</button>)}</motion.div>}</AnimatePresence>
      <form onSubmit={(e) => { e.preventDefault(); submit(); }} className={`flex items-center gap-2 border-b-2 border-strong focus-within:border-ember transition-colors ${large ? "py-3" : "py-2"}`}>
        <label htmlFor={id} className="sr-only">Tell Genie what you want</label>
        <input id={id} value={text} onChange={(e) => setText(e.target.value)} maxLength={600} autoFocus={autoFocus} autoComplete="off"
          placeholder={large ? (innerWidth < 640 ? "Spicy veg under ₹300" : "Spicy, vegetarian, under ₹300, no peanuts") : innerWidth < 640 ? "Make it two" : "Make it two, swap something, ask anything"} className={`flex-1 min-w-0 min-h-12 bg-transparent outline-none placeholder:text-faint ${large ? "text-lg sm:text-xl" : "text-base"}`} />
        {me && <button type="button" className="grid place-items-center size-11 text-soft hover:text-emberink" aria-label="Speak your order" onClick={() => set({ voice: true })}><Mic size={20} /></button>}
        <Magnetic><button className="grid place-items-center size-11 rounded-full bg-action text-onaction shrink-0" disabled={busy || !text.trim()} aria-label="Send"><ArrowUp size={20} /></button></Magnetic>
      </form>
    </div>
  );
}

const STARTERS = ["Something spicy", "Under ₹200", "Something quick", "Surprise me"];

/** Landing and conversation are one stage. The orb and composer share layout ids, so they travel instead of being replaced. */
export function Stage() {
  const { me, messages } = useGenie(), fresh = messages.length === 0;
  return <AnimatePresence mode="popLayout" initial={false}>{fresh
    ? <motion.div key="landing" className={`${me ? "min-h-full" : "min-h-dvh"} flex flex-col w-full`} exit={{ opacity: 0 }} transition={ease("component")}><Landing /></motion.div>
    : <motion.div key="talk" className="min-h-full flex flex-col w-full" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={ease("component")}><Conversation /></motion.div>}</AnimatePresence>;
}

function Landing() {
  const { me, ask, go, orb, notice } = useGenie();
  const fit = () => Math.round(Math.max(170, innerWidth < 900 ? Math.min(240, innerHeight * 0.3) : Math.min(420, innerHeight * 0.5, innerWidth * 0.3))), [size, setSize] = useState(fit);
  useEffect(() => { const f = () => setSize(fit()); addEventListener("resize", f); return () => removeEventListener("resize", f); }, []);
  const context = useQuery({ queryKey: ["context", me?.city], enabled: !!me, queryFn: () => api<{ daypart: string; weather: { raining: boolean; temperature_c: number } | null; suggestions: { label: string; message: string; why: string }[] }>("/context") });
  const chips = [...(context.data?.suggestions ?? []), ...STARTERS.map((s) => ({ label: s, message: s, why: "" }))].slice(0, 7);
  return (<>
    {!me && <header className="flex justify-between items-center px-5 sm:px-10 py-5"><span className="font-display font-medium text-2xl">Twiggy Genie</span><span className="flex items-center gap-2"><ThemeToggle /><button className="btn btn-quiet" onClick={() => useGenie.setState({ onboarding: "" })}>Sign in</button></span></header>}
    <div className="@container flex-1 flex flex-col justify-center px-5 sm:px-10 pb-12 pt-4"><div className="w-full max-w-6xl mx-auto grid @4xl:grid-cols-[1.35fr_1fr] gap-x-10 items-center">
      <div className="@4xl:order-2 justify-self-center @4xl:justify-self-end @4xl:-mt-16"><Magnetic><motion.div layoutId="orb" transition={spring("travel")}><Orb state={orb} size={size} /></motion.div></Magnetic></div>
      <div className="min-w-0">
        <h1 className="text-[clamp(2.75rem,11cqi,5.75rem)] font-normal leading-[0.98]! max-w-[9ch]">What are you craving?</h1>
        <motion.div layoutId="composer" transition={spring("travel")} className="w-full max-w-2xl mt-8 sm:mt-10"><Composer large autoFocus={!me} /></motion.div>
        {notice && <p role="alert" className="text-red mt-3">{notice}</p>}
        <div className="flex flex-wrap gap-2 mt-5 max-w-2xl">
          {chips.map((c, i) => <motion.button key={c.label} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={ease("component", stagger(i))} className="btn btn-line font-medium" title={c.why} onClick={() => ask(c.message)}>{c.label}</motion.button>)}
          {me && <><button className="btn btn-line font-medium" onClick={() => ask("Order my usual")}>Order my usual</button><button className="btn btn-line font-medium" onClick={() => go("together")}>Group feast</button></>}
        </div>
        <p className="text-soft mt-8 max-w-md">{context.data ? `Suggestions for ${context.data.daypart} in ${me!.city}${context.data.weather ? `, ${Math.round(context.data.weather.temperature_c)}°C${context.data.weather.raining ? " and raining" : ""}` : ""}. ` : ""}Genie finds the dish and builds the order. Nothing is placed until you approve it.</p>
      </div></div>
    </div></>);
}

const constraintsOf = (m?: Message) => (m?.trace.find((t) => t.step === "Understand")?.data.constraints ?? null) as Record<string, any> | null;

/** Craving Materialization: when the intent event arrives, the words it came from light up and travel to their chips. */
function Said({ text, reply, live }: { text: string; reply?: Message; live: boolean }) {
  const found = constraintsOf(reply), parts = useMemo(() => (found ? evidence(text, found) : []), [text, found]);
  const box = useRef<HTMLParagraphElement>(null), flown = useRef(!live), calm = useReducedMotion();
  useEffect(() => {
    if (flown.current || !parts.length) return;
    flown.current = true;
    if (calm) return;
    const t = requestAnimationFrame(() => parts.forEach((p) => {
      const word = box.current?.querySelector(`[data-word="${p.key}"]`), chip = document.querySelector(`[data-chip="${p.key}"]`);
      if (visible(word) && visible(chip)) void fly(word.getBoundingClientRect(), chip.getBoundingClientRect(), { text: text.slice(p.from, p.to), color: "var(--ember-ink)" });
    }));
    return () => cancelAnimationFrame(t);
  }, [parts, text, calm]);
  let at = 0;
  const out = parts.flatMap((p) => { const before = text.slice(at, p.from); at = p.to; return [before, <mark key={p.key} data-word={p.key} className="bg-transparent text-emberink">{text.slice(p.from, p.to)}</mark>]; });
  return <p ref={box} className="font-display text-xl sm:text-2xl font-medium text-balance pt-2">{out}{text.slice(at)}</p>;
}

const Outline = () => <div className="border-y border-line -mx-4 sm:mx-0"><div className="grid grid-cols-2 gap-px h-14"><div className="skeleton" /><div className="skeleton" /></div><div className="h-56 p-5 space-y-3 bg-raise"><div className="skeleton h-6 w-1/2 rounded-sm" /><div className="skeleton h-4 w-1/3 rounded-sm" /><div className="skeleton h-10 w-2/3 rounded-sm" /></div></div>;

function Conversation() {
  const { messages, busy, orb } = useGenie(), last = messages.at(-1);
  useEffect(() => { const go = () => { const box = document.getElementById("scroll"); box?.scrollTo({ top: box.scrollHeight, behavior: "smooth" }); }; go(); const t = setTimeout(go, 350); return () => clearTimeout(t); }, [busy, messages.length, last?.text.length, last?.components.length]);
  const universe = messages.findLast((m) => m.components.some((c) => c.name === "FoodUniverse"))?.id;
  return (
    <div className="flex-1 flex flex-col max-w-3xl mx-auto w-full px-4 sm:px-6">
      <div className="flex-1 py-6 space-y-8" role="log" aria-live="polite" aria-busy={busy}>
        {messages.map((m, i) => {
          if (m.role === "user") return <Said key={m.id} text={m.text[0]} reply={messages[i + 1]} live={!m.id.startsWith("h-") && busy} />;
          const live = busy && m === last, food = m.components.filter((c) => c.name === "FoodUniverse"), searching = live && !food.length && m.tools.some((t) => t.name === "optimize_meal" && t.status === "running");
          return <article key={m.id} className="space-y-4">
            <ToolBeam m={m} live={live} /><GlassBox m={m} live={live} />
            {(food.length > 0 || searching) && <Handoff ready={food.length > 0} skeleton={<Outline />}>{food.map((c, n) => <Generative key={n} component={c} active={m.id === universe && !busy} />)}</Handoff>}
            {m.text.length > 0 && <motion.p initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={ease("component")} className="text-base max-w-[62ch]">{m.text.join(" ")}</motion.p>}
            {m.components.filter((c) => c.name !== "FoodUniverse").map((c, n) => <motion.div key={n} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={ease("component", stagger(n))}><Generative component={c} active={m === last && !busy} /></motion.div>)}
          </article>;
        })}
      </div>
      <div className="sticky bottom-0 bg-bg pt-2 pb-4 flex items-end gap-3 z-10"><motion.div layoutId="orb" transition={spring("travel")} className="mb-1.5"><Orb state={orb} size={44} /></motion.div><motion.div layoutId="composer" transition={spring("travel")} className="flex-1 min-w-0"><Composer autoFocus /></motion.div></div>
    </div>
  );
}

/** One restrained ring from the orb when the first craving is sent. */
export function Wave() {
  const wave = useGenie((s) => s.wave), calm = useReducedMotion();
  if (!wave || calm) return null;
  return <motion.span key={wave.id} aria-hidden className="fixed z-30 pointer-events-none rounded-full border-2 border-ember size-40 -ml-20 -mt-20" style={{ left: wave.x, top: wave.y }} initial={{ scale: 0.8, opacity: 0.7 }} animate={{ scale: 9, opacity: 0 }} transition={ease("signature")} />;
}
