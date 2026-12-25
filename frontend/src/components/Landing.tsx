import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { Clock, Dices, Flame, IndianRupee, Leaf, RotateCcw, Salad, ShieldBan, Timer, Users, Utensils, type LucideIcon } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { api, inr } from "../lib/api";
import { ease, spring, stagger } from "../lib/motion/tokens";
import { baseName, HERO, photoOf } from "../lib/photos";
import { fitting, tokens, useReading, type Shown, type Token } from "../lib/reading";
import { useGenie } from "../lib/store";
import { VegMark } from "./bits";
import { Composer } from "./Composer";
import { DishPhoto } from "./DishPhoto";
import { Magnetic } from "./motion/surfaces";
import { Orb } from "./Orb";
import { ThemeToggle } from "./ThemeToggle";
import { Wordmark } from "./Wordmark";

const STARTERS: [string, LucideIcon][] = [["Something spicy", Flame], ["Under ₹200", IndianRupee], ["Something quick", Timer], ["Surprise me", Dices]];
const EXAMPLE = { wide: "Something spicy and vegetarian under ₹300, no peanuts", narrow: "Spicy veg under ₹300, no nuts", tight: "Spicy veg under ₹300" };
const ICON: Record<Token["kind"], LucideIcon> = { diet: Leaf, allergen: ShieldBan, budget: IndianRupee, spice: Flame, time: Timer, food: Utensils, goal: Salad };

/** Types an example once into the empty input. Anyone who starts writing, or prefers less motion, gets it whole. */
function useTypewriter(text: string, off: boolean) {
  const calm = useReducedMotion(), [n, setN] = useState(0), done = calm || off || n >= text.length;
  useEffect(() => { if (done) return; const t = setTimeout(() => setN(n + 1), n ? 34 : 900); return () => clearTimeout(t); }, [n, done]);
  return done ? text.length : n;
}

const NOTHING: Record<string, any> = {};

export function Landing() {
  const { me, ask, go, orb, notice } = useGenie(), [text, setText] = useState("");
  // Sized from the room the landing really has (an open cart takes some), with the same break as the two-column layout.
  const page = useRef<HTMLDivElement>(null), [size, setSize] = useState(150);
  useLayoutEffect(() => {
    const fit = () => { const w = page.current!.clientWidth; setSize(Math.round(w < 896 ? Math.min(150, innerHeight * 0.18) : Math.min(330, innerHeight * 0.4, w * 0.26))); };
    fit(); const seen = new ResizeObserver(fit); seen.observe(page.current!);
    return () => seen.disconnect();
  }, []);
  const example = innerWidth < 640 && me ? EXAMPLE.tight : me || innerWidth < 640 ? EXAMPLE.narrow : EXAMPLE.wide, own = !!text.trim(), typed = useTypewriter(example, own);
  const reading = useReading(own ? text : example), read = reading.data?.constraints ?? NOTHING, words = own ? text : example;
  const found = useMemo(() => tokens(words, read), [words, read]), shown = own ? found : found.filter((t) => t.at <= typed);
  const city = me?.city ?? "Bengaluru", want = own ? read : NOTHING, time = !!want.max_eta_minutes;
  const dishes = useQuery({ queryKey: ["showcase", city], staleTime: 300_000, queryFn: () => api<Shown[]>(`/showcase?city=${encodeURIComponent(city)}`) });
  const picks = useMemo(() => pick(fitting(dishes.data ?? [], want, me)), [dishes.data, want, me]);
  const caption = !dishes.data ? "" : !picks.length ? "None of the top dishes fit that. Genie will search every menu." : own ? `Fits what you've typed${time ? ". Delivery time is checked when you ask" : ""}` : `Rated highest in ${city} right now`;
  const context = useQuery({ queryKey: ["context", me?.city], enabled: !!me, queryFn: () => api<{ daypart: string; weather: { raining: boolean; temperature_c: number } | null; suggestions: { label: string; message: string; why: string }[] }>("/context") });
  const chips = [...(context.data?.suggestions ?? []).map((s) => ({ ...s, Icon: Clock as LucideIcon })), ...STARTERS.map(([s, Icon]) => ({ label: s, message: s, why: "", Icon }))].slice(0, me ? 6 : 4);
  return (<div ref={page} className="@container flex-1 flex flex-col">
    {!me && <header className="flex justify-between items-center px-5 sm:px-10 py-3 sm:py-5 relative z-10"><Wordmark /><span className="flex items-center gap-2"><ThemeToggle /><button className="btn btn-quiet" onClick={() => useGenie.setState({ onboarding: "" })}>Sign in</button></span></header>}
    <div className="flex-1 flex flex-col @4xl:grid @4xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] @4xl:items-center gap-x-[4cqi] pb-10">
      <Table size={size} orb={orb} picks={picks} caption={caption} />
      <div className="min-w-0 px-5 sm:px-10 @4xl:pr-0 @4xl:order-1 @4xl:pl-[max(2.5rem,calc((100cqi-1400px)/2))] mt-6 @4xl:mt-0">
        <h1 className="text-[clamp(2.6rem,8.4cqi,6.4rem)] font-normal leading-[0.96]! max-w-[9ch]">What are you craving?</h1>
        <p className="text-soft text-base sm:text-lg mt-4 sm:mt-6 max-w-[34rem] text-pretty">Say it in your own words. Genie finds the dish, keeps to your diet, allergies and budget, and orders only when you approve.</p>
        <motion.div layoutId="composer" transition={spring("travel")} className="w-full max-w-2xl mt-5 sm:mt-8"><Composer large autoFocus={!me && innerWidth >= 900} hint={example.slice(0, typed)} onText={setText} /></motion.div>
        <Reading own={own} shown={shown} unsure={own && !!reading.data?.unsure} failed={own && reading.isError} use={() => ask(example)} ready={typed >= example.length} />
        {notice && <p role="alert" className="text-red mt-3">{notice}</p>}
        <div className="flex flex-wrap gap-2 mt-5 sm:mt-7 max-w-2xl">
          {chips.map((c, i) => <motion.button key={c.label} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={ease("component", stagger(i))} className="group btn btn-line font-medium min-h-11 sm:min-h-10" title={c.why || undefined} onClick={() => ask(c.message)}><c.Icon size={15} aria-hidden className="text-emberink transition-transform group-hover:-rotate-12" />{c.label}</motion.button>)}
          {me && <><button className="btn btn-line font-medium min-h-11 sm:min-h-10" onClick={() => ask("Order my usual")}><RotateCcw size={15} aria-hidden className="text-emberink" />Order my usual</button><button className="btn btn-line font-medium min-h-11 sm:min-h-10" onClick={() => go("together")}><Users size={15} aria-hidden className="text-emberink" />Group feast</button></>}
        </div>
        {!!caption && <div className="@4xl:hidden mt-7"><p className="text-sm text-soft">{caption}</p><ul className="mt-2 divide-y divide-line border-y border-line">{picks.map((d) => <li key={d.dish_id}><DishButton dish={d} className="w-full py-2" /></li>)}</ul></div>}
        {context.data && <p className="text-sm text-soft mt-4">Suggestions for {context.data.daypart} in {me!.city}{context.data.weather && `, ${Math.round(context.data.weather.temperature_c)}°C${context.data.weather.raining ? " and raining" : ""}`}.</p>}
      </div>
    </div></div>);
}

/** What Genie has understood so far, one limit at a time, in the order the words were written. */
function Reading({ own, shown, unsure, failed, use, ready }: { own: boolean; shown: Token[]; unsure: boolean; failed: boolean; use: () => void; ready: boolean }) {
  return <div className="mt-3 min-h-[4.25rem] sm:min-h-9 flex flex-wrap items-center gap-x-4 gap-y-1.5 max-w-2xl text-sm" role="group" aria-label={own ? "What Genie understands so far" : "What Genie understands from the example"}>
    <span className="text-soft">{own ? (shown.length ? "Genie reads" : failed ? "Genie reads this when you send it" : "Keep going") : "It reads"}</span>
    <AnimatePresence mode="popLayout" initial={false}>{shown.map((t) => { const Icon = ICON[t.kind]; return <motion.span key={t.key} layout initial={{ opacity: 0, y: -12, scale: 0.9 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, scale: 0.9 }} transition={{ ...spring("snappy"), opacity: ease("micro") }}
      className={`inline-flex items-center gap-1.5 font-semibold ${t.kind === "diet" || t.kind === "allergen" ? "text-mint" : "text-emberink"}`}><Icon size={14} aria-hidden />{t.label}</motion.span>; })}</AnimatePresence>
    {unsure && <span className="text-soft">and will look closer at the rest</span>}
    {!own && ready && <motion.button initial={{ opacity: 0 }} animate={{ opacity: 1 }} type="button" className="text-ink font-semibold underline underline-offset-4 decoration-strong hover:decoration-ember min-h-8" onClick={use}>Try this one</motion.button>}
  </div>;
}

/** The picture side: one photograph, the Genie resting on its edge, and real dishes that keep to what has been typed. */
function Table({ size, orb, picks, caption }: { size: number; orb: Parameters<typeof Orb>[0]["state"]; picks: Shown[]; caption: string }) {
  const theme = useGenie((s) => s.theme);
  return <div className="relative @4xl:order-2 @4xl:self-stretch @4xl:min-h-[34rem] flex flex-col">
    <div className="relative h-[23vh] min-h-36 @4xl:h-auto @4xl:flex-1 ml-[22%] @4xl:ml-[13%]">
      {(["light", "dark"] as const).map((t) => <img key={t} data-shot={t} src={HERO[t].src} alt={`Illustration: ${HERO[t].shows}`} width={1280} height={1200} fetchPriority={t === theme ? "high" : "low"} decoding="async" className="absolute inset-0 size-full object-cover rounded-l-lg" />)}
      <div className="absolute left-0 bottom-0 -translate-x-1/2 translate-y-[18%] @4xl:translate-y-[12%] z-10"><Magnetic><motion.div layoutId="orb" transition={spring("travel")}><Orb state={orb} size={size} /></motion.div></Magnetic></div>
    </div>
    <div className="mt-3 @4xl:mt-4 pr-5 sm:pr-10 ml-[calc(22%+5rem)] @4xl:ml-[calc(13%+min(11rem,14cqi))] min-h-5 text-xs text-soft flex flex-wrap justify-between gap-x-4"><span className="hidden @4xl:inline" role="status">{caption}</span>
      <span>{(["light", "dark"] as const).map((t) => <span key={t} data-shot={t}>Photos are illustrations. This one:  <a className="underline underline-offset-2" href={HERO[t].href} target="_blank" rel="noreferrer">{HERO[t].by}</a></span>)}</span></div>
    <ul className="floats hidden @4xl:block" aria-label="Dishes you can ask for">
      <AnimatePresence>{picks.map((d, i) => <Float key={d.dish_id} dish={d} slot={i} />)}</AnimatePresence></ul>
  </div>;
}

/** Three dishes with three different pictures, none repeating the large one. */
function pick(dishes: Shown[]): Shown[] {
  const seen = new Set([photoOf({ name: "Idli Sambar" })?.large]), out: Shown[] = [];
  for (const d of dishes) { const p = photoOf(d)?.large; if (p && !seen.has(p) && !out.some((o) => o.cuisine === d.cuisine)) { seen.add(p); out.push(d); } if (out.length === 3) break; }
  for (const d of dishes) { if (out.length === 3) break; const p = photoOf(d)?.large ?? d.name; if (!seen.has(p) && !out.includes(d)) { const k = photoOf(d)?.large; if (!k || !out.some((o) => photoOf(o)?.large === k)) out.push(d); } }
  return out;
}

const SLOTS = ["top-[7%] -left-[4%]", "top-[17%] right-[4%]", "bottom-[20%] right-[12%]"];
function Float({ dish, slot }: { dish: Shown; slot: number }) {
  const calm = useReducedMotion();
  return <motion.li className={`absolute z-20 ${SLOTS[slot]}`} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={ease("shared", 0.08 * slot)}>
  <DishButton dish={dish} className={`${calm ? "" : "drift"} bg-bg rounded-lg p-2 pr-4 shadow-soft hover:bg-raise`} delay={slot * -2.3} /></motion.li>;
}

function DishButton({ dish, className, delay }: { dish: Shown; className: string; delay?: number }) {
  const ask = useGenie((s) => s.ask);
  return <button className={`flex items-center gap-3 text-left transition-colors ${className}`} style={delay === undefined ? undefined : { animationDelay: `${delay}s` }} onClick={() => ask(`I want ${baseName(dish.name)}`)}>
    <DishPhoto dish={dish} className="size-14" /><span className="block"><span className="flex items-center gap-1.5 font-semibold text-sm leading-tight"><VegMark type={dish.veg_type} />{baseName(dish.name)}</span><span className="block num text-xs text-soft mt-1">{inr(dish.price_inr)}, rated {dish.rating}</span></span></button>;
}
