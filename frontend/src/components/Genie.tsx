import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useMemo, useRef } from "react";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { evidence } from "../lib/evidence";
import { fly, visible } from "../lib/motion/flight";
import { ease, spring, stagger } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import type { Message } from "../lib/types";
import { Composer } from "./Composer";
import { Generative } from "./Generative";
import { GlassBox } from "./GlassBox";
import { Landing } from "./Landing";
import { Handoff } from "./motion/surfaces";
import { Orb } from "./Orb";

/** Landing and conversation are one stage. The orb and composer share layout ids, so they travel instead of being replaced. */
export function Stage() {
  const { me, messages } = useGenie(), fresh = messages.length === 0;
  return <AnimatePresence mode="popLayout" initial={false}>{fresh
    ? <motion.div key="landing" className={`${me ? "min-h-full" : "min-h-dvh"} flex flex-col w-full`} exit={{ opacity: 0 }} transition={ease("component")}><Landing /></motion.div>
    : <motion.div key="talk" className="min-h-full flex flex-col w-full" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={ease("component")}><Conversation /></motion.div>}</AnimatePresence>;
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

const Outline = () => <div className="border-y border-line -mx-4 sm:mx-0"><div className="grid grid-cols-2 gap-px h-14"><div className="skeleton" /><div className="skeleton" /></div><div className="skeleton h-44 sm:h-60" /><div className="h-56 p-5 space-y-3 bg-raise"><div className="skeleton h-6 w-1/2 rounded-sm" /><div className="skeleton h-4 w-1/3 rounded-sm" /><div className="skeleton h-10 w-2/3 rounded-sm" /></div></div>;

function Conversation() {
  const { messages, busy, orb } = useGenie(), last = messages.at(-1);
  useEffect(() => { const go = () => {
    // Follow the latest turn to its end, but never past its question: a long reply is read from the top.
    const box = document.getElementById("scroll"), said = box?.querySelector("[role=log]")?.children[messages.findLastIndex((m) => m.role === "user")];
    if (!box) return;
    const top = said ? box.scrollTop + said.getBoundingClientRect().top - box.getBoundingClientRect().top - 16 : Infinity;
    box.scrollTo({ top: Math.min(top, box.scrollHeight), behavior: "smooth" });
  }; go(); const t = setTimeout(go, 350); return () => clearTimeout(t); }, [busy, messages.length, last?.text.length, last?.components.length]);
  const universe = messages.findLast((m) => m.components.some((c) => c.name === "FoodUniverse"))?.id;
  return (
    <div className="flex-1 flex flex-col max-w-3xl mx-auto w-full px-4 sm:px-6">
      <div className="flex-1 py-6 space-y-8" role="log" aria-live="polite" aria-busy={busy}>
        {messages.map((m, i) => {
          if (m.role === "user") return <Said key={m.id} text={m.text[0]} reply={messages[i + 1]} live={!m.id.startsWith("h-") && busy} />;
          const live = busy && m === last, food = m.components.filter((c) => c.name === "FoodUniverse"), searching = live && !food.length && m.tools.some((t) => t.name === "optimize_meal" && t.status === "running");
          return <article key={m.id} className="space-y-4">
            <GlassBox m={m} live={live} />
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
