import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Bike, ChevronDown, CookingPot, House, Lock, MapPin, ReceiptText, ThumbsUp, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type ComponentType } from "react";
import { createPortal } from "react-dom";
import { useDialog } from "../hooks/useDialog";
import { inr } from "../lib/api";
import { ease, spring, stagger } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import type { Cart, Confirmation, Dish, Meal, Order, Passport, Status, Suggestion, UiComponent } from "../lib/types";
import { allergenLine, Favourite, Notice, Spice, STATUS, StatusRow, VegMark } from "./bits";
import { DishPhoto, PhotoCredit } from "./DishPhoto";
import { ActionButton, HoldButton, type Phase } from "./motion/controls";
import { BorderTrace, TiltCard } from "./motion/surfaces";
import { FoodUniverse } from "./Universe";

/** Shared Element Card Morph: the card's own picture, name and price travel into the detail view and back. */
export function DishCard({ dish, active, onAdd }: { dish: Dish; active: boolean; onAdd?: () => void }) {
  const { send, busy } = useGenie(), id = useId(), [open, setOpen] = useState(false);
  const choose = () => { setOpen(false); (onAdd ?? (() => void send("", { type: "add", dish_id: dish.dish_id, replace: true })))(); };
  return (
    <TiltCard><article className="flex gap-4 py-3" data-dish={dish.dish_id}>
      <DishPhoto dish={dish} share={`${id}photo`} className="size-[4.5rem] sm:size-20 self-center" />
      <button className="flex-1 min-w-0 text-left" onClick={() => setOpen(true)} aria-label={`Details of ${dish.name}`}>
        <motion.h3 layoutId={`${id}name`} transition={spring("settle")} className="font-semibold flex items-center gap-2 w-fit"><VegMark type={dish.veg_type} />{dish.name}</motion.h3>
        <span className="block text-sm text-soft">{dish.restaurant_name}, {dish.cuisine}</span>
        <span className="text-sm text-soft flex flex-wrap items-center gap-x-3 mt-1"><Spice level={dish.spice_level} /><span>Rated {dish.rating}</span>{dish.eta_minutes && <span>{dish.eta_minutes} min</span>}<span>{allergenLine(dish)}</span></span>
      </button>
      <div className="text-right shrink-0"><motion.p layoutId={`${id}price`} transition={spring("settle")} className="num text-lg font-semibold">{inr(dish.price_inr)}</motion.p>
        <button className="btn btn-line mt-1" disabled={!active || busy} onClick={choose}>Choose</button></div>
      {createPortal(<AnimatePresence>{open && <DishDetail key="d" id={id} dish={dish} close={() => setOpen(false)} choose={active && !busy ? choose : undefined} />}</AnimatePresence>, document.body)}
    </article></TiltCard>
  );
}
function DishDetail({ id, dish, close, choose }: { id: string; dish: Dish; close: () => void; choose?: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  useDialog(box, close);
  const facts: [string, string][] = [["Restaurant", `${dish.restaurant_name}, rated ${dish.restaurant_rating}`], ["Cuisine", dish.cuisine], ["Dish rating", String(dish.rating)], ["Arrives", dish.eta_minutes ? `${dish.eta_minutes} min, ${dish.prep_minutes} of them cooking` : "Unknown"], ["Allergens", allergenLine(dish)]];
  return <motion.div layoutRoot className="fixed inset-0 z-50 grid place-items-center p-4"><motion.div className="absolute inset-0 bg-black/65" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={ease("component")} onClick={close} />
    <motion.div ref={box} role="dialog" aria-modal="true" aria-label={dish.name} className="relative w-full max-w-md max-h-[92dvh] overflow-y-auto bg-bg rounded-lg shadow-soft" initial={{ opacity: 0, scale: 0.94 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.94 }} transition={ease("component")}>
      <DishPhoto dish={dish} wide share={`${id}photo`} className="h-52 sm:h-60 w-full" />
      <button aria-label="Close" className="absolute top-3 right-3 size-11 grid place-items-center rounded-full bg-bg text-ink" onClick={close}><X size={18} /></button>
      <div className="p-6 pt-4"><PhotoCredit dish={dish} className="mb-3" /><motion.h3 layoutId={`${id}name`} transition={spring("settle")} className="text-2xl font-semibold flex items-center gap-2 w-fit"><VegMark type={dish.veg_type} />{dish.name}</motion.h3>
      <div className="flex items-center justify-between mt-3"><motion.p layoutId={`${id}price`} transition={spring("settle")} className="num text-3xl font-semibold w-fit">{inr(dish.price_inr)}</motion.p><span className="flex items-center gap-3"><Spice level={dish.spice_level} /><Favourite name={dish.name} /></span></div>
      <dl className="mt-4 text-sm">{facts.map(([k, v]) => <div key={k} className="grid grid-cols-[96px_1fr] border-t border-line py-2"><dt className="text-soft">{k}</dt><dd>{v}</dd></div>)}</dl>
      {choose && <button className="btn btn-ember w-full mt-4 min-h-12" onClick={choose}>Choose this dish</button>}</div></motion.div></motion.div>;
}

function MealComparison({ meals, active }: { meals: Meal[]; active: boolean }) {
  const { send } = useGenie();
  return <div className="divide-y divide-line border-y border-line">{meals.map((m, i) =>
    <motion.div key={m.items[0].dish_id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={ease("component", stagger(i))}><DishCard dish={m.items[0]} active={active} onAdd={() => void send("", { type: "choose", index: i })} /></motion.div>)}</div>;
}

function RestaurantCard({ restaurant }: { restaurant: { name: string; cuisine: string; rating: number; distance_km: number } }) {
  return <p className="border-y border-line py-3"><b>{restaurant.name}</b> <span className="text-soft">{restaurant.cuisine}, rated {restaurant.rating}, {restaurant.distance_km} km away</span></p>;
}

function Negotiation({ suggestions, protected: kept, active }: { suggestions: Suggestion[]; protected: string[]; active: boolean }) {
  const { send, busy } = useGenie();
  return (
    <section aria-label="Changes that would work">
      <ul>{suggestions.map((s, i) => (
        <li key={s.label + i} className="flex">
          <svg width="44" className="shrink-0 self-stretch overflow-visible" preserveAspectRatio="none" viewBox="0 0 44 100" aria-hidden>
            <motion.path d={i === suggestions.length - 1 ? "M6 0V42Q6 50 14 50H40" : "M6 0V100M6 42Q6 50 14 50H40"} fill="none" stroke="var(--amber)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={ease("shared", i * 0.09)} /></svg>
          <motion.button initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} transition={ease("component", 0.12 + i * 0.09)} disabled={!active || busy} onClick={() => void send("", { type: "accept", index: i })} className="group flex-1 text-left py-3 flex items-center gap-4 border-b border-line">
            {s.example && <DishPhoto dish={s.example.items[0]} className="size-14" />}<span className="flex-1"><span className="font-semibold group-enabled:group-hover:text-emberink">{s.label}</span>
              {s.example && <span className="block text-sm text-soft">{s.example.items.map((x) => (x.quantity > 1 ? `${x.quantity} × ` : "") + x.name).join(", ")}, {inr(s.example.total_inr)}, {s.example.eta_minutes} min, rated {s.example.rating}</span>}</span>
            <ArrowRight size={18} className="text-soft group-enabled:group-hover:text-emberink group-hover:translate-x-1 transition" /></motion.button>
        </li>))}</ul>
      <p className="text-sm text-soft flex gap-2 items-center pt-3"><Lock size={14} className="text-mint shrink-0" />{kept.length ? "Diet and allergens stay locked, so blocked dishes are not offered." : "Diet and allergens stay locked."}</p>
    </section>
  );
}

/** Trust Scan: reveals the policy results that came with this preview. The border is traced only if every check passed. */
export function TrustScan({ passport }: { passport: Passport }) {
  const [open, setOpen] = useState(false), n = passport.checks.length, passed = passport.checks.filter((c) => c.status === "pass").length, step = 0.09;
  return <div className="relative rounded-md border border-line p-3 mt-5">{passed === n && <BorderTrace delay={n * step} />}
    <div className="relative overflow-hidden"><motion.span aria-hidden className="absolute inset-x-0 h-px bg-ember" initial={{ top: "0%", opacity: 1 }} animate={{ top: "100%", opacity: [1, 1, 0] }} transition={{ duration: n * step, ease: "linear" }} />
      <ul className="grid sm:grid-cols-2 gap-x-4 gap-y-1.5 text-sm">{passport.checks.map((c, i) => { const s = STATUS[c.status], Icon = s.icon; return <motion.li key={c.check} className="flex items-center gap-2" title={c.detail} initial={{ opacity: 0.25 }} animate={{ opacity: 1 }} transition={ease("micro", i * step)}>
        <motion.span initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ ...spring("snappy"), delay: i * step }} style={{ color: s.color }}><Icon size={15} aria-hidden /></motion.span>{c.label}{c.status !== "pass" && <span className="text-xs" style={{ color: s.color }}>{s.word}</span>}</motion.li>; })}</ul></div>
    <button className="flex items-center gap-2 text-sm font-semibold mt-2 min-h-9" style={{ color: passed === n ? "var(--mint)" : "var(--amber)" }} aria-expanded={open} onClick={() => setOpen(!open)}>Trust Passport: {passed} of {n} checks passed<ChevronDown size={16} className={`transition ${open ? "rotate-180" : ""}`} /></button>
    <AnimatePresence initial={false}>{open && <motion.div className="overflow-hidden" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={ease("component")}><TrustPassport passport={passport} /></motion.div>}</AnimatePresence></div>;
}

export function TrustPassport({ passport }: { passport: Passport }) {
  const [verified, setVerified] = useState<boolean | null>(null);
  // Recomputes the server's canonical hash in the browser: same key order, same separators.
  const verify = async () => {
    const { passport_hash, ...body } = passport;
    const canon = (v: unknown): string => Array.isArray(v) ? `[${v.map(canon).join(",")}]` : v && typeof v === "object"
      ? `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canon((v as Record<string, unknown>)[k])}`).join(",")}}` : JSON.stringify(v);
    const sum = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(canon(body)));
    setVerified([...new Uint8Array(sum)].map((b) => b.toString(16).padStart(2, "0")).join("") === passport_hash);
  };
  return (
    <div>
      <ul className="divide-y divide-line">{passport.checks.map((c) => <StatusRow key={c.check} check={c} />)}</ul>
      <div className="perf mt-2 pt-3 text-sm text-soft">
        <p className="mono break-all">{passport.passport_hash}</p>
        <p className="mt-1">Cart version {passport.cart_version}, checked {new Date(passport.validated_at).toLocaleTimeString()}.</p>
        <button className="btn btn-line mt-2" onClick={() => void verify()}>Verify seal</button>
        {verified !== null && <p role="status" className="mt-2" style={{ color: verified ? "var(--mint)" : "var(--red)" }}>{verified ? "Seal matches. This preview has not been altered." : "Seal does not match. Ask for a new preview."}</p>}
        <p className="mt-2">{passport.disclaimer}</p>
      </div>
    </div>
  );
}

export function ConfirmationPanel({ active, ...p }: Confirmation & { active: boolean }) {
  const { send, busy, pending, cart, reconcile } = useGenie(), [phase, setPhase] = useState<Phase>("idle"), [fate, setFate] = useState("");
  const [left, setLeft] = useState(() => Math.round((Date.parse(p.expires_at) - Date.now()) / 1000));
  useEffect(() => { const t = setInterval(() => setLeft(Math.round((Date.parse(p.expires_at) - Date.now()) / 1000)), 1000); return () => clearInterval(t); }, [p.expires_at]);
  const usable = active && pending === "approval" && left > 0, stale = active && !usable && phase !== "done" && !!cart?.items.length;
  // Order Ignition: "done" is shown only when the reply contains the order the server created.
  const approve = async () => {
    setPhase("pending");
    await send("", { type: "approve", passport_hash: p.passport?.passport_hash });
    const got = useGenie.getState().messages.at(-1)?.components ?? [];
    if (got.some((c) => c.name === "OrderTimeline")) return setPhase("done");
    if (got.some((c) => c.name === "ConfirmationPanel")) return setPhase("idle");
    const now = await reconcile();
    setFate(now === "placed" ? "The connection dropped, but your order went through." : now === "not_placed" ? "That order was not placed. Your cart is unchanged." : "The connection dropped before a reply came back. Check Orders before trying again.");
    setPhase(now === "placed" ? "done" : "failed");
  };
  return (
    <motion.section initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} aria-label="Order awaiting your approval" className="ticket max-w-lg px-6 py-6 transition-opacity" style={{ opacity: active || phase !== "idle" ? 1 : 0.62 }}>
      {p.items.length > 0 && <>
        <div className="flex justify-between items-baseline gap-4"><h3 className="text-lg font-semibold">{p.restaurant_name}</h3><span className="text-sm text-soft num">{p.eta_minutes} min</span></div>
        <ul className="mt-3 space-y-1">{p.items.map((i) => <li key={i.dish_id} className="flex justify-between gap-4"><span><span className="num text-soft">{i.quantity} ×</span> {i.name}</span><span className="num">{inr(i.line_total_inr)}</span></li>)}</ul>
        {p.delivery_address && <p className="text-sm text-soft flex gap-2 items-center mt-3"><MapPin size={14} />{p.delivery_address.line}</p>}
      </>}
      <div className={p.items.length ? "perf mt-4 pt-4" : ""}>
        <div className="flex justify-between items-baseline"><span className="text-soft">{p.stage === 2 ? "Second approval" : "Total to approve"}</span><span className="num text-3xl font-semibold">{inr(p.total_inr)}</span></div>
        {p.reasons.map((r) => <Notice key={r.code} tone="amber">{r.message}</Notice>)}
        {p.warnings?.map((w) => <Notice key={w} tone="amber">{w}</Notice>)}
        <div className="mt-4">
          {(usable || phase === "pending" || phase === "done") && <HoldButton phase={phase} disabled={busy && phase === "idle"} onConfirm={() => void approve()} pending="Placing order" done="Order placed"
            label={p.stage === 2 ? "Hold to approve again" : p.reasons.length ? "Hold to approve, 1 of 2" : "Hold to place order"} again={`Press again to approve ${inr(p.total_inr)}`} />}
          {(stale || (phase === "failed" && !!cart?.items.length)) && !busy && <ActionButton act={() => send("", { type: "checkout" })} busy="Checking">Preview again</ActionButton>}
          <p className="text-sm text-soft num mt-2" role={fate ? "alert" : undefined}>{fate ? fate : phase === "done" ? "" : left <= 0 && active ? "This approval expired. Preview again to continue." : !usable && phase === "idle" ? "No longer current" : phase === "idle" ? `Valid for ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` : ""}</p>
        </div>
      </div>
      {p.passport && <TrustScan passport={p.passport} />}
    </motion.section>
  );
}

const STAGES: [Status, string, typeof House][] = [["PLACED", "Placed", ReceiptText], ["ACCEPTED", "Accepted", ThumbsUp], ["PREPARING", "Cooking", CookingPot], ["OUT_FOR_DELIVERY", "On the way", Bike], ["DELIVERED", "Delivered", House]];

/** Said about the simulator's own state, which the note below the line spells out. */
const NOW: Record<Status, string> = { PLACED: "Waiting for the kitchen to accept.", ACCEPTED: "The kitchen has it.", PREPARING: "It's being cooked.", OUT_FOR_DELIVERY: "It has left the kitchen.", DELIVERED: "Enjoy your meal.", CANCELLED: "Nothing will be delivered." };

/** Follows the live order when there is one; the props are only the starting snapshot. */
export function OrderTimeline({ order: first }: { order: Order }) {
  const { order: live, send, busy } = useGenie();
  const order = live?.order_id === first.order_id ? live : first;
  const at = STAGES.findIndex(([s]) => s === order.status), cancelled = order.status === "CANCELLED";
  const [now, setNow] = useState(Date.now());
  useEffect(() => { if (cancelled || at === 4) return; const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t); }, [cancelled, at]);
  const next = STAGES[at + 1]?.[0], from = Date.parse(order.expected[order.status] ?? ""), to = Date.parse((next && order.expected[next]) ?? "");
  const part = next && to > from ? Math.min(1, Math.max(0, (now - from) / (to - from))) : 0;
  const progress = cancelled ? 0 : ((at + part) / 4) * 100;
  return (
    <section aria-label="Order status" className="border-y border-line py-4 @container">
      <div className="flex gap-4 items-center"><span className="flex shrink-0 [&>*+*]:-ml-8">{order.items.slice(0, 3).map((i) => <DishPhoto key={i.dish_id} dish={i} className="size-16 ring-2 ring-bg" />)}</span>
        <div className="min-w-0"><div aria-live="polite"><AnimatePresence mode="wait" initial={false}><motion.div key={order.status} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={ease("micro")}><h3 className="font-display text-2xl font-medium">{cancelled ? "Cancelled" : STAGES[at][1]}</h3><p>{NOW[order.status]}</p></motion.div></AnimatePresence></div>
          <p className="text-sm text-soft">{order.restaurant_name}, <span className="num">{inr(order.total_inr)}</span></p></div></div>
      {!cancelled && <div className="relative mt-6 mb-2 mx-2">
        <div className="h-[3px] bg-line rounded-full" /><motion.div className="absolute top-0 left-0 h-[3px] rounded-full bg-ember" animate={{ width: `${progress}%` }} transition={{ ease: "linear", duration: 0.5 }} />
        <motion.span className="absolute -top-[6px] size-[15px] -ml-[7px] rounded-full bg-ember" animate={{ left: `${progress}%` }} transition={{ ease: "linear", duration: 0.5 }} />
        <ol className="flex justify-between mt-4 -mx-2">{STAGES.map(([s, label, Icon], i) => {
          const done = order.timeline.find((t) => t.status === s);
          return <li key={s} className={`text-xs text-center w-16 ${i <= at ? "text-ink" : "text-faint"}`}><motion.span className="grid place-items-center mb-1" initial={false} animate={{ scale: i === at ? 1.2 : 1, color: i <= at ? "var(--ember)" : "var(--faint)" }} transition={{ ...spring("settle"), color: ease("component") }}><Icon size={17} aria-hidden /></motion.span>{label}{done && <span className="block num text-soft">{new Date(done.at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</span>}</li>;
        })}</ol></div>}
      <div className="flex justify-between items-center gap-3 mt-3"><p className="text-xs text-soft">Simulated delivery, sped up. Not real GPS.<span className="block mono mt-0.5">{order.order_id}</span></p>
        {order.can_cancel && <button className="btn btn-quiet whitespace-nowrap" disabled={busy} onClick={() => void send("", { type: "cancel", order_id: order.order_id })}>Cancel order</button>}</div>
    </section>
  );
}

function CartPreview({ cart }: { cart: Cart }) {
  return <ul className="border-y border-line py-3 space-y-1">{cart.items.map((i) => <li key={i.dish_id} className="flex justify-between"><span>{i.quantity} × {i.name}</span><span className="num">{inr(i.line_total_inr)}</span></li>)}</ul>;
}
function QuickReplies({ options, active }: { options: string[]; active: boolean }) {
  const { send, busy } = useGenie();
  return <div className="flex flex-wrap gap-2">{options.map((o) => <button key={o} className="btn btn-line" disabled={!active || busy} onClick={() => void send(o)}>{o}</button>)}</div>;
}

/** The allowlist. A name the server sends that is not here renders nothing; no markup ever comes from a model. */
const REGISTRY: Record<string, ComponentType<any>> = {
  DishCard, RestaurantCard, MealComparison, FoodUniverse, ConstraintNegotiation: Negotiation, CartPreview, TrustPassport, ConfirmationPanel, OrderTimeline, QuickReplies,
};
export function Generative({ component, active }: { component: UiComponent; active: boolean }) {
  const C = REGISTRY[component.name];
  return C ? <C {...component.props} active={active} /> : null;
}
