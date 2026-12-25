import { useState, type ReactNode } from "react";
import { Bell } from "lucide-react";
import { inr } from "../lib/api";
import { useTuning } from "../lib/motion/tokens";
import type { OrbState } from "../lib/store";
import type { Dish, Passport } from "../lib/types";
import { DishCard, TrustScan } from "./Generative";
import { ActionButton, GlideTabs, HoldButton, LiquidHeart, Stepper, Switch, type Phase } from "./motion/controls";
import { Handoff, Magnetic, Popover, Rolling, Sheet } from "./motion/surfaces";
import { Orb } from "./Orb";

const ORBS: OrbState[] = ["idle", "typing", "listening", "speech", "processing", "search", "optimize", "tools", "validate", "confirm", "speaking", "success", "unmet", "error"];
const DISH: Dish = { dish_id: "sample", name: "Sample dish", restaurant_id: "", restaurant_name: "Not a real restaurant", cuisine: "South Indian", price_inr: 100, veg_type: "veg", jain_friendly: true, spice_level: 3, allergens: [], rating: 4, restaurant_rating: 4, prep_minutes: 10, eta_minutes: 20, compatible: true, blocked_reasons: [] };
const SCAN = { checks: (["pass", "pass", "unknown", "fail"] as const).map((status, i) => ({ check: `c${i}`, label: `Sample check ${i + 1}`, status, code: "SAMPLE", detail: "Sample data" })), cart_version: 0, cart_hash: "", passport_hash: "sample", total_inr: 0, eta_minutes: 0, validated_at: new Date().toISOString(), disclaimer: "Sample data." } satisfies Passport;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

function Piece({ name, children }: { name: string; children: ReactNode }) { return <section className="border-t border-line py-5"><h2 className="text-base font-medium mb-4">{name}</h2>{children}</section>; }

/** Developer page. Everything here runs on sample data and touches neither the cart nor the server. */
export default function Lab() {
  const { speed, spring, calm, set } = useTuning();
  const [on, setOn] = useState(false), [tab, setTab] = useState("one"), [n, setN] = useState(1), [heart, setHeart] = useState(false), [ready, setReady] = useState(false), [sheet, setSheet] = useState(false), [hold, setHold] = useState<Phase>("idle"), [scan, setScan] = useState(0), [orb, setOrb] = useState<OrbState>("idle");
  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-8 py-8"><h1 className="text-3xl font-medium">Motion Lab</h1><p className="text-soft mt-1">The real components on sample data. Nothing here reaches your cart.</p>
      <div className="flex flex-wrap items-end gap-8 my-6">
        <label className="text-sm text-soft w-52">Speed <b className="num text-ink">{speed}×</b><input type="range" min={0.2} max={2} step={0.1} value={speed} onChange={(e) => set({ speed: +e.target.value })} className="w-full mt-1 accent-(--ember)" /></label>
        <label className="text-sm text-soft w-52">Spring intensity <b className="num text-ink">{spring}×</b><input type="range" min={0} max={4} step={0.25} value={spring} onChange={(e) => set({ spring: +e.target.value })} className="w-full mt-1 accent-(--ember)" /></label>
        <Switch label="Reduced motion" on={calm} onChange={(v) => set({ calm: v })} /><button className="btn btn-quiet" onClick={() => set({ speed: 1, spring: 1, calm: false })}>Reset</button></div>
      <Piece name="Genie orb states"><div className="flex flex-wrap items-center gap-8"><Orb state={orb} size={260} level={orb === "speech" ? 0.6 : 0} /><div className="flex flex-wrap gap-2 flex-1 min-w-64">{ORBS.map((o) => <button key={o} aria-pressed={o === orb} className={`btn ${o === orb ? "bg-selected text-ink border border-(--brand)" : "btn-line"}`} onClick={() => setOrb(o)}>{o}</button>)}</div></div></Piece>
      <div className="grid md:grid-cols-2 gap-x-12">
        <Piece name="Toggle Squash"><Switch label="Sample setting" on={on} onChange={setOn} /></Piece>
        <Piece name="Tap Pill Glide"><GlideTabs label="Sample" value={tab} onChange={setTab} options={[["one", "First"], ["two", "Second option"], ["three", "Third"]]} /></Piece>
        <Piece name="Hold to Confirm"><HoldButton phase={hold} label="Hold for 1.2 seconds" again="Press again to confirm" pending="Working" done="Done" onConfirm={() => { setHold("pending"); void wait(900).then(() => { setHold("done"); return wait(1500); }).then(() => setHold("idle")); }} /></Piece>
        <Piece name="Button to Progress"><div className="flex gap-3"><ActionButton act={() => wait(900)} busy="Working" done="Done">Succeeds</ActionButton><ActionButton className="btn btn-line" act={() => wait(900).then(() => false)} busy="Working">Fails</ActionButton></div></Piece>
        <Piece name="Magnetic Button"><Magnetic className="w-fit"><button className="btn btn-ember">Move near me</button></Magnetic></Piece>
        <Piece name="Origin-Aware Menu"><Popover label="Sample menu" className="btn btn-line" trigger={<><Bell size={15} />Open</>}>{(close) => <><p className="text-sm">It grows out of its button and folds back into it.</p><button className="btn btn-line mt-3" onClick={close}>Close</button></>}</Popover></Piece>
        <Piece name="Elastic Stepper and Rolling Price"><div className="flex items-center gap-6"><Stepper value={n} onChange={setN} label="sample" /><Rolling value={n * 137} format={inr} className="text-3xl font-semibold" /></div></Piece>
        <Piece name="Liquid Heart"><LiquidHeart on={heart} onToggle={() => setHeart(!heart)} label="Sample favourite" /></Piece>
        <Piece name="Skeleton Handoff"><button className="btn btn-line mb-3" onClick={() => setReady(!ready)}>{ready ? "Unload" : "Load"}</button><Handoff ready={ready} skeleton={<div className="skeleton h-16" />}><div className="h-16 grid content-center"><b>Same size as its skeleton</b><span className="text-sm text-soft">So nothing jumps.</span></div></Handoff></Piece>
        <Piece name="Spring Bottom Sheet"><button className="btn btn-line" onClick={() => setSheet(true)}>Open sheet</button><Sheet open={sheet} close={() => setSheet(false)} label="Sample sheet"><p className="p-6">Drag the handle down to dismiss.</p></Sheet></Piece>
        <Piece name="Card Morph, Tilt and Spotlight"><DishCard dish={DISH} active={false} /></Piece>
        <Piece name="Trust Scan"><button className="btn btn-line" onClick={() => setScan(scan + 1)}>Scan again</button><TrustScan key={scan} passport={SCAN} /></Piece>
      </div></div>
  );
}
