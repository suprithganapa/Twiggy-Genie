import { AnimatePresence, motion, useAnimate } from "framer-motion";
import { ShieldCheck, ShieldX, Trash2 } from "lucide-react";
import { useEffect, useRef } from "react";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { cuisineColor, inr } from "../lib/api";
import { fly, visible } from "../lib/motion/flight";
import { ease, spring } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import { Notice, VegMark } from "./bits";
import { DishPhoto } from "./DishPhoto";
import { OrderTimeline } from "./Generative";
import { Stepper } from "./motion/controls";
import { Rolling, Sheet } from "./motion/surfaces";

function Body() {
  const { cart, order, setQuantity, send, busy, pending, view, go, notice, set, cartBusy } = useGenie();
  const cap = cart && Math.min(...[cart.budget_inr, cart.limits.max_total].filter((x): x is number => !!x));
  const review = () => { set({ cartOpen: false }); if (view !== "genie") go("genie"); void send("", { type: "checkout" }); };
  return (
    <div className="p-5"><AnimatePresence mode="popLayout" initial={false}>
      {order && <motion.div key={order.order_id} layout initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={spring("travel")} className="mb-6"><OrderTimeline order={order} /></motion.div>}
      {!!cart?.items.length && <motion.section key="cart" layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, y: -16 }} transition={ease("shared")} aria-label="Cart">
        <div className="flex justify-between items-baseline"><h2 className="text-lg font-medium">{cart.restaurant_name}</h2><span className="num text-sm text-soft">{cart.eta_minutes} min</span></div>
        <ul className="mt-2"><AnimatePresence initial={false}>{cart.items.map((i) => (
          <motion.li key={i.dish_id} layout initial={{ opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -24 }} transition={spring("settle")} className="py-3 border-b border-line flex gap-3">
            <DishPhoto dish={i} className="size-16" /><div className="flex-1 min-w-0"><div className="flex justify-between gap-3"><span className="flex gap-2 font-medium"><span className="mt-1"><VegMark type={i.veg_type} /></span>{i.name}</span><Rolling value={i.line_total_inr} /></div>
            <div className="flex justify-between items-center mt-2"><Stepper value={i.quantity} label={i.name} disabled={busy} busy={!!cartBusy} onChange={(q) => void setQuantity(i.dish_id, q)} /><button className="text-soft hover:text-red size-9 grid place-items-center" disabled={busy || !!cartBusy} aria-label={`Remove ${i.name}`} onClick={() => void setQuantity(i.dish_id, 0)}><Trash2 size={16} /></button></div></div>
          </motion.li>))}</AnimatePresence></ul>
        <div className="flex justify-between items-baseline mt-4"><span className="text-soft">Total</span><Rolling value={cart.total_inr} className="text-3xl font-semibold" /></div>
        {cap && Number.isFinite(cap) && <div className="mt-2"><div className="h-1.5 bg-raise2 rounded-full overflow-hidden"><motion.div className="h-full w-full origin-left" initial={false} animate={{ scaleX: Math.min(1, cart.total_inr / cap) }} transition={spring("travel")} style={{ background: cart.total_inr > cap ? "var(--red)" : "var(--ember)" }} /></div>
          <p className="text-sm text-soft mt-1 num">{cart.total_inr > cap ? `${inr(cart.total_inr - cap)} over ${inr(cap)}` : `${inr(cap - cart.total_inr)} left of ${inr(cap)}`}</p></div>}
        <p className="flex items-center gap-2 text-sm mt-4" style={{ color: cart.problems.length ? "var(--red)" : "var(--mint)" }}>{cart.problems.length ? <ShieldX size={16} /> : <ShieldCheck size={16} />}{cart.problems.length ? "Shield found a problem" : "Fits your diet and listed allergens"}</p>
        {cart.problems.map((p) => <Notice key={p.code + p.message}>{p.message}</Notice>)}{cart.warnings.map((w) => <Notice key={w} tone="amber">{w}</Notice>)}{notice && <Notice>{notice}</Notice>}
        {pending === "approval" ? <p className="text-sm text-soft mt-4 rule pt-4">Waiting for your approval on the ticket.</p>
          : <button className="btn btn-ember w-full mt-4 min-h-12 text-base" disabled={busy || cart.problems.some((p) => p.code !== "OVER_ORDER_LIMIT")} onClick={review}>Review order</button>}
      </motion.section>}
    </AnimatePresence></div>
  );
}

export function CartPanel() {
  return <motion.aside data-cart initial={{ width: 0 }} animate={{ width: 340 }} exit={{ width: 0 }} transition={ease("shared")} className="hidden lg:block shrink-0 border-l border-line overflow-y-auto overflow-x-hidden" aria-label="Cart and order"><div className="w-[340px]"><Body /></div></motion.aside>;
}
export function CartSheet() {
  const { cartOpen, set } = useGenie();
  return <Sheet open={cartOpen} close={() => set({ cartOpen: false })} label="Cart" only="lg:hidden"><Body /></Sheet>;
}

/** Fly to Cart. Watches the cart the server returned, so a refused dish never flies. */
export function CartFlights() {
  const cart = useGenie((s) => s.cart), known = useRef<Set<string> | null>(null), calm = useReducedMotion(), [, animate] = useAnimate();
  useEffect(() => {
    const ids = new Set(cart?.items.map((i) => i.dish_id)), before = known.current;
    if (cart) known.current = ids;
    if (!cart || !before || calm) return;
    const added = cart.items.filter((i) => !before.has(i.dish_id));
    if (!added.length) return;
    const t = setTimeout(() => {
      const target = [...document.querySelectorAll("[data-cart]")].find(visible);
      if (!target) return;
      void Promise.all(added.slice(0, 3).map((i) => { const from = [...document.querySelectorAll(`[data-dish="${i.dish_id}"]`)].filter(visible).at(-1); if (!from) return; const r = from.getBoundingClientRect(), to = target.getBoundingClientRect(); return fly(new DOMRect(r.x, r.y, 60, Math.min(60, r.height)), new DOMRect(to.x + to.width / 2 - 20, to.y + Math.min(40, to.height / 2) - 20, 40, 40), { color: cuisineColor(i.cuisine) }); }))
        .then(() => animate(target, { backgroundColor: ["color-mix(in srgb, var(--ember) 16%, var(--bg))", "transparent"] }, ease("signature")));
    }, 60);
    return () => clearTimeout(t);
  }, [cart, calm, animate]);
  return null;
}
