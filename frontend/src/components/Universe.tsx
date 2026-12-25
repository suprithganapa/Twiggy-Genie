import { AnimatePresence, motion } from "framer-motion";
import { useId, useState } from "react";
import { inr } from "../lib/api";
import { ease, spring } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import type { Universe, UniverseName } from "../lib/types";
import { allergenLine, Favourite, Spice, VegMark } from "./bits";
import { DishPhoto } from "./DishPhoto";
import { Rolling } from "./motion/surfaces";

const ORDER: UniverseName[] = ["VELOCITY", "EQUILIBRIUM", "INDULGENCE", "VALUE"];
const META: Record<UniverseName, { color: string; line: string }> = {
  VELOCITY: { color: "var(--velocity)", line: "Arrives first" }, EQUILIBRIUM: { color: "var(--equilibrium)", line: "Best balance" },
  INDULGENCE: { color: "var(--indulgence)", line: "Rated highest" }, VALUE: { color: "var(--value)", line: "Costs least" },
};
const title = (s: string) => s[0] + s.slice(1).toLowerCase();
const signed = (n: number, f: (n: number) => string) => (n === 0 ? "same" : `${n > 0 ? "+" : "−"}${f(Math.abs(n))}`);

/** Real optimiser results side by side. Identical solutions arrive merged, so three columns can carry four names. */
export function FoodUniverse({ universes, valid, considered, typical = valid, active }: { universes: Universe[]; chosen: string; valid: number; considered: number; typical?: number; active: boolean }) {
  const { send, busy, cart } = useGenie(), id = useId();
  const sorted = [...universes].map((u) => ({ ...u, universes: [...u.universes].sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b)) }))
    .sort((a, b) => ORDER.indexOf(a.universes[0]) - ORDER.indexOf(b.universes[0]));
  const [open, setOpen] = useState(() => sorted.find((u) => u.option === 0)!.option);
  const contents = (items: { dish_id: string; quantity: number }[]) => items.map((i) => `${i.dish_id}x${i.quantity}`).sort().join();
  const inCart = sorted.find((u) => contents(u.items) === contents(cart?.items ?? []))?.option; // what the server says is in the cart
  const shown = sorted.find((u) => u.option === open)!;
  const max = { price: Math.max(...sorted.map((u) => u.total_inr)), eta: Math.max(...sorted.map((u) => u.eta_minutes)) };
  const color = META[shown.universes[0]].color;
  const rows: [string, (u: Universe) => number, (u: Universe) => string][] = [
    ["Price", (u) => u.total_inr / max.price, (u) => inr(u.total_inr)], ["Time", (u) => u.eta_minutes / max.eta, (u) => `${u.eta_minutes} min`],
    ["Rating", (u) => u.rating / 5, (u) => u.rating.toFixed(1)]];

  return (
    <section aria-label="Parallel food universes" className="border-y border-line -mx-4 sm:mx-0">
      <div role="tablist" className="flex overflow-x-auto">
        {sorted.map((u) => {
          const c = META[u.universes[0]].color, on = u.option === open;
          return (
            <button key={u.option} role="tab" aria-selected={on} onClick={() => setOpen(u.option)}
              className="relative flex-1 min-w-32 text-left px-4 py-3 border-r border-line last:border-0 transition-colors" style={{ background: on ? "var(--raise)" : undefined }}>
              {on && <motion.span layoutId={id} transition={spring("settle")} className="absolute inset-x-0 top-0 h-[3px] transition-colors" style={{ background: c }} />}
              <span className="flex items-center gap-2 font-display font-semibold text-sm">
                <span className="flex shrink-0 -space-x-1">{u.universes.map((n) => <span key={n} className="size-2.5 rounded-full ring-2 ring-bg" style={{ background: META[n].color }} />)}</span>{u.universes.map(title).join(" + ")}</span>
              <span className="block text-xs text-soft mt-0.5">{u.universes.map((n) => META[n].line).join(", ").toLowerCase().replace(/^./, (x) => x.toUpperCase())}</span>
            </button>
          );
        })}
      </div>
      <div role="tabpanel" className="bg-raise border-t border-line">
      <div className="relative h-44 sm:h-60 overflow-hidden"><AnimatePresence initial={false}><motion.div key={shown.items.map((i) => i.dish_id).join()} className="absolute inset-0 flex gap-1" initial={{ opacity: 0, x: 28 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={ease("shared")}>
        {shown.items.slice(0, 3).map((i) => <DishPhoto key={i.dish_id} dish={i} wide className="flex-1 min-w-0 h-full" />)}</motion.div></AnimatePresence></div>
      <div className="grid md:grid-cols-[1.1fr_1fr] gap-x-8 gap-y-5 p-4 sm:p-5">
        <div>
          <ul className="relative"><AnimatePresence mode="popLayout" initial={false}>{shown.items.map((i) => (
            <motion.li key={i.dish_id} layout data-dish={i.dish_id} initial={{ opacity: 0, x: 18 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -18 }} transition={{ ...spring("settle"), opacity: ease("micro") }} className="mb-2 flex justify-between gap-2">
              <div><h3 className="text-xl font-semibold flex items-baseline gap-2"><VegMark type={i.veg_type} />{i.quantity > 1 && <span className="num">{i.quantity} ×</span>}{i.name}</h3>
                <p className="text-sm text-soft flex flex-wrap items-center gap-x-3 mt-1"><Spice level={i.spice_level} /><span>{i.restaurant_name}</span><span>{allergenLine(i)}</span></p></div><Favourite name={i.name} />
            </motion.li>))}</AnimatePresence></ul>
          <dl className="flex gap-6 mt-4">
            {([["Total", shown.total_inr, inr], ["Arrives", shown.eta_minutes, (n) => `${n} min`], ["Rated", shown.rating, (n) => n.toFixed(1)]] as [string, number, (n: number) => string][]).map(([k, v, f]) => (
              <div key={k}><dt className="text-xs text-soft">{k}</dt><dd className="text-2xl font-semibold"><Rolling value={v} format={f} /></dd></div>))}
          </dl>
          {!shown.universes.includes("EQUILIBRIUM") && (
            <p className="text-sm text-soft mt-3">Against Equilibrium: {signed(shown.versus_equilibrium.price_inr, inr)} price, {signed(shown.versus_equilibrium.eta_minutes, (n) => `${n} min`)} time, {signed(shown.versus_equilibrium.rating, (n) => n.toFixed(1))} rating.</p>)}
          <button className="btn mt-4 transition-colors duration-300" style={{ background: inCart === open ? "transparent" : color, color: inCart === open ? "var(--soft)" : "var(--on-universe)", border: `1px solid ${inCart === open ? "var(--line-strong)" : color}` }}
            disabled={!active || busy || inCart === open} onClick={() => void send("", { type: "choose", index: shown.option })}>
            {inCart === open ? "In your cart" : "Switch to this"}</button>
        </div>
        <table className="w-full self-start text-sm">
          <caption className="sr-only">Price, time and rating of each option</caption>
          <tbody>{rows.map(([name, size, text]) => sorted.map((u, i) => (
            <tr key={name + u.option} className="cursor-pointer" onClick={() => setOpen(u.option)} title={`${u.universes.map(title).join(" + ")}: ${text(u)}`}>
              {i === 0 && <th scope="rowgroup" rowSpan={sorted.length} className="w-14 text-left align-top font-normal text-soft pt-1 pb-4">{name}</th>}
              <td className={i === sorted.length - 1 ? "pb-4" : ""}>
                <span className="block h-2 rounded-r-[4px] transition-opacity duration-300" style={{ width: `${size(u) * 100}%`, background: META[u.universes[0]].color, opacity: u.option === open ? 1 : 0.38 }} />
              </td>
              <td className={`num w-16 text-right text-xs leading-4 ${i === sorted.length - 1 ? "pb-4" : ""} ${u.option === open ? "text-ink" : "text-soft"}`}>{text(u)}</td>
            </tr>)))}</tbody>
        </table>
      </div></div>
      <p className="text-xs text-soft px-4 sm:px-5 py-2.5 bg-raise border-t border-line">{valid} of {considered} dishes pass every rule. {typical < valid ? `These come from the ${typical} most typical for what you asked, each the best` : `Each option is the best of those ${valid}`} by its own measure{sorted.every((u) => u.proven_optimal) ? ", proven optimal" : ""}. Photos show the kind of dish, not the restaurant's own.</p>
    </section>
  );
}
