import { motion } from "framer-motion";
import { X } from "lucide-react";
import { useRef, type ReactNode } from "react";
import { useDialog } from "../hooks/useDialog";
import { inr } from "../lib/api";
import { ease, spring } from "../lib/motion/tokens";
import type { Dish } from "../lib/types";
import { allergenLine, Favourite, Spice, VegMark } from "./bits";
import { DishPhoto, PhotoCredit } from "./DishPhoto";

type Detail = Omit<Dish, "compatible" | "blocked_reasons">;

/** A dish up close. The card it came from lends it its picture, name and price. */
export function DishDetail({ id, dish, close, choose, children }: { id: string; dish: Detail; close: () => void; choose?: () => void; children?: ReactNode }) {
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
      {choose && <button className="btn btn-ember w-full mt-4 min-h-12" onClick={choose}>Choose this dish</button>}{children && <div className="mt-4">{children}</div>}</div></motion.div></motion.div>;
}
