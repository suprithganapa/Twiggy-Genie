import { motion } from "framer-motion";
import { cuisineColor } from "../lib/api";
import { spring } from "../lib/motion/tokens";
import { photoOf } from "../lib/photos";
import type { Dish } from "../lib/types";

type Shown = Pick<Dish, "name"> & { cuisine?: string };

/** A photo of this kind of food, or a plate when none is honest. `share` lets it travel between a card and its detail. */
export function DishPhoto({ dish, wide, share, className = "" }: { dish: Shown; wide?: boolean; share?: string; className?: string }) {
  const p = photoOf(dish);
  return <motion.span layoutId={share} transition={spring("settle")} className={`block overflow-hidden bg-raise2 shrink-0 ${className}`} style={{ borderRadius: wide ? 0 : 8 }}>
    {p ? <img src={wide ? p.large : p.small} alt={`Illustration: ${p.shows}`} width={wide ? 880 : 168} height={wide ? 600 : 168} loading="lazy" decoding="async" className="size-full object-cover" style={{ objectPosition: wide ? p.at : undefined }} />
      : <Plate color={dish.cuisine ? cuisineColor(dish.cuisine) : "var(--brand)"} whole={wide} />}
  </motion.span>;
}

/** An empty ceramic plate with the Genie's fluting, tinted by cuisine. */
function Plate({ color, whole }: { color: string; whole?: boolean }) {
  return <svg viewBox="0 0 100 100" className="size-full" preserveAspectRatio={`xMidYMid ${whole ? "meet" : "slice"}`} aria-hidden>
    <circle cx="50" cy="52" r="37" fill="var(--cast)" opacity=".14" /><circle cx="50" cy="50" r="37" fill="var(--raise)" stroke="var(--line)" />
    <circle cx="50" cy="50" r="25" fill={color} opacity=".16" /><g fill="none" stroke={color} strokeWidth="1.6" strokeLinecap="round" opacity=".7">
      {[0, 1, 2, 3, 4, 5, 6].map((i) => <path key={i} d="M50 32Q58 41 54 50" transform={`rotate(${(i * 360) / 7} 50 50)`} />)}</g></svg>;
}

export function PhotoCredit({ dish, className = "" }: { dish: Shown; className?: string }) {
  const p = photoOf(dish);
  return p && <p className={`text-xs text-soft ${className}`}>Illustrative photo of {p.shows}, not this restaurant's own dish. By <a className="underline underline-offset-2" href={p.href} target="_blank" rel="noreferrer">{p.by}</a>, Unsplash.</p>;
}
