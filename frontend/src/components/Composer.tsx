import { AnimatePresence, motion } from "framer-motion";
import { ArrowUp, Mic } from "lucide-react";
import { useId, useState } from "react";
import { ease } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import { Magnetic } from "./motion/surfaces";

const REFINE = ["Make it two", "Less spicy", "Something cheaper", "Within 25 minutes"];

/** The craving composer. Large on the landing; in a conversation it opens up when focused. */
export function Composer({ large, autoFocus, hint, onText }: { large?: boolean; autoFocus?: boolean; hint?: string; onText?: (text: string) => void }) {
  const { ask, busy, set, me, cart, typed } = useGenie(), id = useId();
  const [text, setText] = useState(""), [open, setOpen] = useState(false);
  const write = (t: string) => { setText(t); onText?.(t); };
  const submit = () => { if (text.trim() && !busy) { ask(text.trim()); if (me) write(""); } };
  return (
    <div onFocus={() => setOpen(true)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
      <AnimatePresence initial={false}>{!large && open && !text && !!cart?.items.length && !busy && <motion.div className="flex gap-2 pb-2 overflow-x-auto [scrollbar-width:none]" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }} transition={ease("micro")}>
        {REFINE.map((r) => <button key={r} type="button" className="btn btn-line min-h-9 px-3 font-medium shrink-0" onClick={() => ask(r)}>{r}</button>)}</motion.div>}</AnimatePresence>
      <form onSubmit={(e) => { e.preventDefault(); submit(); }} className={`flex items-center gap-2 border-b-2 border-strong focus-within:border-ember transition-colors ${large ? "py-2 sm:py-3" : "py-2"}`}>
        <label htmlFor={id} className="sr-only">Tell Genie what you want</label>
        <input id={id} value={text} onChange={(e) => { write(e.target.value); typed(); }} maxLength={600} autoFocus={autoFocus} autoComplete="off" enterKeyHint="send"
          placeholder={hint ?? (innerWidth < 640 ? "Make it two" : "Make it two, swap something, ask anything")} className={`flex-1 min-w-0 min-h-12 bg-transparent outline-none placeholder:text-faint ${large ? "text-lg sm:text-[1.4rem]" : "text-base"}`} />
        {me && <button type="button" className="grid place-items-center size-11 text-soft hover:text-emberink" aria-label="Speak your order" onClick={() => set({ voice: true })}><Mic size={20} /></button>}
        <Magnetic><button className="grid place-items-center size-11 rounded-full bg-action text-onaction shrink-0" disabled={busy || !text.trim()} aria-label="Send"><ArrowUp size={20} /></button></Magnetic>
      </form>
    </div>
  );
}
