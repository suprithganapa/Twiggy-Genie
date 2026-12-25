import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { List, Orbit, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, cuisineColor, CUISINES, inr, nice } from "../lib/api";
import { ease, spring } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import type { Cart, Dish, Suggestion } from "../lib/types";
import { allergenLine, Favourite, Notice, Spice, VegMark } from "./bits";
import { DishPhoto, PhotoCredit } from "./DishPhoto";
import { ActionButton, GlideTabs } from "./motion/controls";
import { Rolling } from "./motion/surfaces";

interface Star extends Dish { score: number; relevance: number; score_breakdown: Record<string, number>; pareto: boolean }
interface Sky { nodes: Star[]; valid: number; considered: number; rejected: Record<string, number>; negotiation: Suggestion[] | null; weights: Record<string, number> }
interface Placed extends Star { x: number; y: number; r: number }

const W = 1000, H = 760, CX = W / 2, CY = H / 2, IN = 104, OUT = 326;

/** Angle = cuisine sector, radius = 1 - relevance, size = rating. A few relaxation passes stop dots overlapping. */
function place(nodes: Star[]): { stars: Placed[]; sectors: { cuisine: string; mid: number; from: number; to: number }[] } {
  const by = new Map<string, Star[]>();
  for (const c of CUISINES) { const own = nodes.filter((n) => n.cuisine === c); if (own.length) by.set(c, own); }
  const total = [...by.values()].reduce((s, g) => s + Math.sqrt(g.length) + 1, 0);
  let at = -Math.PI / 2;
  const stars: (Placed & { a0: number; a1: number; d: number; a: number })[] = [], sectors = [];
  for (const [cuisine, own] of by) {
    const span = ((Math.sqrt(own.length) + 1) / total) * Math.PI * 2, from = at, to = at + span;
    sectors.push({ cuisine, mid: from + span / 2, from, to });
    own.forEach((n, i) => {
      const a = from + span * (0.12 + 0.76 * (((i * 0.618) % 1))), d = IN + (1 - n.relevance) * (OUT - IN), r = 7 + Math.max(0, n.rating - 3) * 6;
      stars.push({ ...n, a, a0: from + span * 0.06, a1: to - span * 0.06, d, r, x: 0, y: 0 });
    });
    at = to;
  }
  const put = (s: (typeof stars)[0]) => { s.x = CX + Math.cos(s.a) * s.d * 1.25; s.y = CY + Math.sin(s.a) * s.d; };
  stars.forEach(put);
  for (let pass = 0; pass < 60; pass++) for (let i = 0; i < stars.length; i++) for (let j = i + 1; j < stars.length; j++) {
    const p = stars[i], q = stars[j], gap = p.r + q.r + 7 - Math.hypot(p.x - q.x, p.y - q.y);
    if (gap <= 0) continue;
    const dir = (q.a - p.a || (i % 2 ? 1 : -1) * 0.001) > 0 ? 1 : -1; // move along the arc only, so distance stays honest
    p.a = Math.min(p.a1, Math.max(p.a0, p.a - (dir * gap) / 2 / p.d)); q.a = Math.min(q.a1, Math.max(q.a0, q.a + (dir * gap) / 2 / q.d));
    put(p); put(q);
  }
  return { stars, sectors };
}

export default function Explore() {
  const { me, set, limits, ask, notice, cart, go, send } = useGenie();
  const [f, setF] = useState({ budget: limits.max_total ?? me?.budget_inr ?? 500, eta: limits.max_eta_minutes ?? 60, spice: "any" as "any" | "mild" | "hot", cuisine: null as string | null, query: "" }), [seek, setSeek] = useState(false);
  const [late, setLate] = useState(f), [picked, setPicked] = useState<string | null>(null), [hover, setHover] = useState<string | null>(null), [mode, setMode] = useState<"sky" | "list">("sky");
  const [error, setError] = useState<{ code: string; message: string } | null>(null), [added, setAdded] = useState("");
  const refs = useRef<Record<string, SVGGElement | null>>({});
  useEffect(() => { const t = setTimeout(() => setLate(f), 180); return () => clearTimeout(t); }, [f]);
  const sky = useQuery({ queryKey: ["sky", late, me?.diet, me?.allergens, me?.city], placeholderData: keepPreviousData, queryFn: () => api<Sky>("/constellation", "POST", {
    max_total: late.budget, max_eta_minutes: late.eta, cuisine: late.cuisine, query: late.query.trim() || null, min_spice: late.spice === "hot" ? 3 : null, max_spice: late.spice === "mild" ? 1 : null }) });
  const { stars, sectors } = useMemo(() => place(sky.data?.nodes ?? []), [sky.data]);
  const ranked = useMemo(() => [...stars].sort((a, b) => b.score - a.score), [stars]);
  const chosen = stars.find((s) => s.dish_id === picked) ?? null, tip = stars.find((s) => s.dish_id === hover);

  const add = async (replace: boolean) => {
    setError(null);
    try { set({ cart: await api<Cart>("/cart/items", "POST", { dish_id: chosen!.dish_id, quantity: 1, replace_cart: replace }), pending: null, notice: null }); setAdded(chosen!.name); return true; }
    catch (e) { setError({ code: e instanceof ApiError ? e.code : "", message: (e as Error).message }); return false; }
  };
  const pick = (id: string | null) => { setPicked(id); setError(null); setAdded(""); };
  const keys = (e: React.KeyboardEvent, i: number) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (step) { e.preventDefault(); refs.current[ranked[(i + step + ranked.length) % ranked.length].dish_id]?.focus(); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(ranked[i].dish_id); }
    else if (e.key === "Escape") pick(null);
  };
  const range = (label: string, value: string, v: number, min: number, max: number, step: number, on: (n: number) => void) => (
    <label className="text-sm text-soft flex-1 min-w-36">{label} <b className="num text-ink">{value}</b><input type="range" className="w-full mt-1.5 accent-(--ember)" min={min} max={max} step={step} value={v} onChange={(e) => on(+e.target.value)} /></label>);

  return (
    <div className="min-h-full flex flex-col p-4 sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-3"><div><h1 className="text-3xl font-medium">Craving constellation</h1>
        <p className="text-soft mt-1">{sky.data ? `${sky.data.valid} of ${sky.data.considered} dishes in ${me?.city} fit. Showing the ${stars.length} strongest; closer to the centre is a better match.` : "Reading the menus"}</p></div>
        <div className="flex items-center gap-2">
          <motion.div layout transition={spring("settle")} className="flex items-center border border-line h-10 overflow-hidden focus-within:border-ember" style={{ borderRadius: 6 }}>
            <button className="size-10 grid place-items-center text-soft hover:text-ink shrink-0" aria-label={seek ? "Close search" : "Search dishes"} aria-expanded={seek} onClick={() => { if (seek) setF({ ...f, query: "" }); setSeek(!seek); }}>{seek ? <X size={16} /> : <Search size={16} />}</button>
            <AnimatePresence initial={false}>{seek && <motion.input key="q" autoFocus initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={ease("micro")} aria-label="Dish name" placeholder="Dosa, paneer, kebab" maxLength={80} value={f.query} onChange={(e) => setF({ ...f, query: e.target.value })} className="bg-transparent outline-none w-44 pr-3 text-sm" />}</AnimatePresence></motion.div>
          <GlideTabs label="View" value={mode} onChange={setMode} options={[["sky", <><Orbit size={15} />Map</>], ["list", <><List size={15} />List</>]]} /></div></div>
      <div className="flex flex-wrap items-end gap-x-8 gap-y-4 mt-5 pb-4 border-b border-line">
        {range("Up to", inr(f.budget), f.budget, 60, 800, 10, (budget) => setF({ ...f, budget }))}{range("Within", `${f.eta} min`, f.eta, 10, 60, 1, (eta) => setF({ ...f, eta }))}
        <GlideTabs label="Spice" value={f.spice} onChange={(spice) => setF({ ...f, spice })} options={[["any", "Any spice"], ["mild", "Mild"], ["hot", "Hot"]]} />
      </div>
      <div className="flex-1 grid xl:grid-cols-[1fr_320px] gap-8 mt-2">
        <div className="relative min-w-0">
          {sky.isError && <Notice>{(sky.error as Error).message}</Notice>}
          {sky.isPending && <div className="skeleton h-[60vh] mt-4" aria-label="Loading dishes" />}
          {sky.data && !stars.length && <div className="py-16 max-w-md mx-auto text-center"><h2 className="text-2xl font-medium">Nothing fits all of that</h2>
            <p className="text-soft mt-2">{sky.data.negotiation?.length ? "These single changes would open the sky again:" : "Try a higher budget or a longer wait."}</p>
            <ul className="mt-4 space-y-2">{sky.data.negotiation?.map((s) => <li key={s.label} className="border-b border-line pb-2">{s.label}</li>)}</ul>
            <button className="btn btn-ember mt-5" onClick={() => setF({ budget: 800, eta: 60, spice: "any", cuisine: null, query: "" })}>Reset filters</button></div>}
          {mode === "sky" && stars.length > 0 && <div className="overflow-x-auto" ref={(el) => { if (el && !el.dataset.set) { el.dataset.set = "1"; el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2; } }}><svg viewBox={`0 0 ${W} ${H}`} className="w-full min-w-[620px] max-h-[74vh]" role="group" aria-label="Dishes as stars. Use arrow keys to move from best to weakest match, Enter to open.">
            <defs><radialGradient id="core"><stop offset="0" stopColor="var(--clay-hi)" /><stop offset=".35" stopColor="var(--ember)" /><stop offset="1" stopColor="var(--ember)" stopOpacity="0" /></radialGradient></defs>
            {[0, 0.5, 1].map((k) => <ellipse key={k} cx={CX} cy={CY} rx={(IN + k * (OUT - IN)) * 1.25} ry={IN + k * (OUT - IN)} fill="none" stroke="var(--line)" strokeDasharray={k === 1 ? "none" : "2 7"} />)}
            {sectors.length > 1 && sectors.map((s) => <line key={s.cuisine} x1={CX + Math.cos(s.from) * IN * 1.25} y1={CY + Math.sin(s.from) * IN} x2={CX + Math.cos(s.from) * OUT * 1.25} y2={CY + Math.sin(s.from) * OUT} stroke="var(--line)" />)}
            <circle cx={CX} cy={CY} r={44} fill="url(#core)" /><text x={CX} y={CY + 58} textAnchor="middle" fill="var(--soft)" fontSize="15">your craving</text>
            {chosen && <line x1={CX} y1={CY} x2={chosen.x} y2={chosen.y} stroke="var(--ember)" strokeWidth="1.5" />}
            {ranked.map((s, i) => <motion.g key={s.dish_id} data-dish={s.dish_id} ref={(el) => { refs.current[s.dish_id] = el; }} tabIndex={i === 0 ? 0 : -1} role="button" aria-label={`${s.name}, ${s.cuisine}, ${inr(s.price_inr)}, rated ${s.rating}, ${s.eta_minutes} minutes, match ${Math.round(s.relevance * 100)} percent`}
              initial={{ x: CX, y: CY, opacity: 0 }} animate={{ x: s.x, y: s.y, opacity: 1 }} transition={{ type: "spring", damping: 24, stiffness: 120, delay: i * 0.008 }} style={{ cursor: "pointer", outline: "none" }}
              onClick={() => pick(s.dish_id)} onKeyDown={(e) => keys(e, i)} onFocus={() => setHover(s.dish_id)} onBlur={() => setHover(null)} onMouseEnter={() => setHover(s.dish_id)} onMouseLeave={() => setHover(null)}>
              <circle r={Math.max(18, s.r + 5)} fill="transparent" />
              {s.pareto && <circle r={s.r + 4.5} fill="none" stroke="var(--ink)" strokeWidth="1.3" />}
              <circle r={s.r} fill={cuisineColor(s.cuisine)} stroke="var(--bg)" strokeWidth="2" />
              {(hover === s.dish_id || picked === s.dish_id) && <motion.circle fill="none" stroke="var(--ember)" strokeWidth="2.5" initial={{ r: s.r }} animate={{ r: s.r + 10 }} />}
            </motion.g>)}
            {sectors.map((s) => { const x = CX + Math.cos(s.mid) * (OUT + 22) * 1.25, y = CY + Math.sin(s.mid) * (OUT + 24); return <text key={s.cuisine} x={x} y={y + 5} textAnchor={Math.abs(Math.cos(s.mid)) < 0.3 ? "middle" : Math.cos(s.mid) > 0 ? "start" : "end"} fontSize="17" fontWeight="600" fill="var(--ink)" fontFamily="var(--font-display)">{s.cuisine}</text>; })}
            {tip && <g transform={`translate(${Math.min(W - 270, Math.max(10, tip.x - 130))},${tip.y > 130 ? tip.y - tip.r - 78 : tip.y + tip.r + 16})`} pointerEvents="none"><rect width="260" height="60" rx="6" fill="var(--raise2)" stroke="var(--line-strong)" /><text x="14" y="25" fontSize="16" fontWeight="600" fill="var(--ink)">{tip.name.length > 29 ? `${tip.name.slice(0, 28)}…` : tip.name}</text><text x="14" y="46" fontSize="14" fill="var(--soft)">{inr(tip.price_inr)}, {tip.eta_minutes} min, rated {tip.rating}</text></g>}
          </svg></div>}
          {mode === "sky" && stars.length > 0 && <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-soft">{sectors.map((s) => <button key={s.cuisine} onClick={() => setF({ ...f, cuisine: f.cuisine ? null : s.cuisine })} aria-pressed={f.cuisine === s.cuisine} className="flex items-center gap-1.5 min-h-9 hover:text-ink"><span className="size-2.5 rounded-full" style={{ background: cuisineColor(s.cuisine) }} />{s.cuisine}</button>)}
            {f.cuisine && <button className="text-emberink font-semibold min-h-9" onClick={() => setF({ ...f, cuisine: null })}>Show all cuisines</button>}<span>Bigger is better rated</span><span className="flex items-center gap-1.5"><span className="size-3 rounded-full border border-ink" />No other dish beats it on price, time and rating at once</span></div>}
          {mode === "list" && stars.length > 0 && <table className="w-full text-sm"><thead className="text-soft text-left"><tr>{["Dish", "Price", "Time", "Rating", "Match"].map((h, i) => <th key={h} className={`font-medium py-2 ${i ? "text-right" : ""}`}>{h}</th>)}</tr></thead><tbody>{ranked.map((s) => <tr key={s.dish_id} className={`border-t border-line ${picked === s.dish_id ? "bg-raise" : ""}`}>
            <td className="py-2 pr-3"><span className="flex items-center gap-3"><DishPhoto dish={s} className="size-12" /><span><button className="text-left font-semibold hover:text-emberink" onClick={() => pick(s.dish_id)}>{s.name}</button><span className="block text-soft">{s.restaurant_name}, {s.cuisine}</span></span></span></td><td className="num text-right">{inr(s.price_inr)}</td><td className="num text-right">{s.eta_minutes} min</td><td className="num text-right">{s.rating}</td><td className="num text-right">{Math.round(s.relevance * 100)}%</td></tr>)}</tbody></table>}
        </div>
        <aside aria-label="Selected dish" aria-live="polite" className={chosen ? "max-xl:fixed max-xl:bottom-14 lg:max-xl:bottom-0 max-xl:inset-x-0 max-xl:z-20 max-xl:bg-bg max-xl:border-t max-xl:border-strong max-xl:p-5 max-xl:max-h-[60dvh] max-xl:overflow-y-auto xl:pt-4" : "xl:pt-4"}>
          {!chosen ? <p className="text-soft max-xl:hidden">Pick a star to see why it is where it is.</p> : <div>
            <AnimatePresence mode="popLayout" initial={false}><motion.div key={chosen.dish_id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={ease("component")}><DishPhoto dish={chosen} wide className="h-32 xl:h-48 w-full mb-4" /></motion.div></AnimatePresence>
            <div className="flex justify-between gap-3"><h2 className="text-2xl font-medium flex gap-2"><span className="mt-1.5"><VegMark type={chosen.veg_type} /></span>{chosen.name}</h2><button aria-label="Close" className="text-soft size-8 grid place-items-center shrink-0" onClick={() => pick(null)}><X size={18} /></button></div>
            <p className="text-soft mt-1">{chosen.restaurant_name}, {chosen.cuisine}</p>
            <div className="flex justify-between items-center mt-3"><Rolling value={chosen.price_inr} className="text-3xl font-semibold" /><Favourite name={chosen.name} /></div>
            <p className="text-sm text-soft flex flex-wrap gap-x-4 mt-1 items-center"><span>{chosen.eta_minutes} min</span><span>Rated {chosen.rating}</span><Spice level={chosen.spice_level} /></p>
            <p className="text-sm mt-2">{allergenLine(chosen)}</p><PhotoCredit dish={chosen} className="mt-2" />
            <h3 className="text-sm font-semibold mt-5">Why it scores {chosen.score}</h3>
            <dl className="mt-2 text-sm">{Object.entries(chosen.score_breakdown).map(([k, v]) => <div key={k} className="grid grid-cols-[92px_1fr_40px] items-center gap-2 py-0.5"><dt className="text-soft">{nice(k)}</dt><dd className="h-1.5 bg-raise2 rounded-r-[3px]"><span className="block h-full rounded-r-[3px] bg-strong" style={{ width: `${Math.min(100, (v / Math.max(...Object.values(sky.data!.weights))) * 100)}%` }} /></dd><dd className="num text-right">{v}</dd></div>)}</dl>
            {error && <><Notice>{error.message}</Notice>{/RESTAURANT/.test(error.code) && <button className="btn btn-line w-full" onClick={() => void add(true)}>Start a new cart with this</button>}</>}
            {added && <p role="status" className="text-mint text-sm mt-3">{added} is in your cart.</p>}
            <div className="flex gap-2 mt-4"><ActionButton className="btn btn-ember flex-1" act={() => add(false)} busy="Checking" done="Added">Add to cart</ActionButton><button className="btn btn-line" onClick={() => ask(`Show me ${chosen.name}`)}>Ask Genie</button></div>
          </div>}{notice && <Notice>{notice}</Notice>}
          {!!cart?.items.length && <div data-cart className="rule mt-6 pt-4 flex items-center justify-between gap-3"><span className="text-sm">{cart.item_count} in your cart from {cart.restaurant_name}<b className="num block text-lg">{inr(cart.total_inr)}</b></span><button className="btn btn-line shrink-0" onClick={() => { go("genie"); void send("", { type: "checkout" }); }}>Review order</button></div>}
        </aside>
      </div>
    </div>
  );
}
