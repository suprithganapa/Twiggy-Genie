/** The landing page's live reading: sentence in, limits out. The reading comes from the server's own grammar (/api/read),
 *  the same one the agent starts from, so the preview cannot promise something the agent would read differently. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, DIETS, GOAL, inr, nice, OCCASION } from "./api";
import { evidence } from "./evidence";
import type { Dish, Me } from "./types";

export interface Read { constraints: Record<string, any>; unsure: boolean }
export interface Token { key: string; kind: "diet" | "allergen" | "budget" | "spice" | "time" | "food" | "goal"; label: string; at: number }
export type Shown = Pick<Dish, "dish_id" | "name" | "restaurant_name" | "cuisine" | "price_inr" | "rating" | "veg_type" | "spice_level" | "jain_friendly" | "allergens" | "prep_minutes"> & { suits: string[] };

export function useReading(text: string) {
  const [settled, setSettled] = useState(text);
  useEffect(() => { const t = setTimeout(() => setSettled(text.trim()), 220); return () => clearTimeout(t); }, [text]);
  return useQuery({ queryKey: ["read", settled], enabled: !!settled, staleTime: Infinity, retry: false, placeholderData: keepPreviousData, queryFn: () => api<Read>("/read", "POST", { text: settled }) });
}

export function tokens(text: string, c: Record<string, any>): Token[] {
  const found = evidence(text, c), at = (k: string) => found.find((e) => e.key === k)?.to ?? text.length, out: Token[] = [];
  const say = (key: string, kind: Token["kind"], label: string) => out.push({ key, kind, label, at: at(key) });
  if (c.query || c.cuisine) say("want", "food", `${c.quantity > 1 ? `${c.quantity} × ` : ""}${c.query ?? c.cuisine}`);
  if (c.occasion) say("occasion", "food", OCCASION[c.occasion]);
  for (const g of c.goals ?? []) say(`goal-${g}`, "goal", GOAL[g]);
  for (const x of c.exclude_cuisines ?? []) say(`not-${x}`, "food", `No ${x}`);
  if (c.min_spice) say("spice", "spice", `Spice ${c.min_spice} or more`); else if (c.max_spice != null) say("spice", "spice", `Spice ${c.max_spice} at most`);
  if (c.diet) say("diet", "diet", DIETS[c.diet]);
  if (c.max_total) say("budget", "budget", `Under ${inr(c.max_total)}`);
  for (const a of [...(c.exclude_allergens ?? []), ...(c.exclude_words ?? [])]) say(`no-${a}`, "allergen", `No ${nice(a)}`);
  if (c.max_eta_minutes) say("time", "time", `Within ${c.max_eta_minutes} min`);
  return out.sort((a, b) => a.at - b.at);
}

/** Which showcased dishes keep to a reading and, for a signed-in person, to their own rules. Display only: the server decides
 *  what can be ordered. */
export function fitting(dishes: Shown[], c: Record<string, any>, me?: Me | null): Shown[] {
  const eats = (d: Shown, diet?: string) => !diet || diet === "nonveg" || (diet === "jain" ? d.jain_friendly && d.veg_type === "veg" : d.veg_type === "veg" || (diet === "eggetarian" && d.veg_type === "egg"));
  const never = [...(c.exclude_allergens ?? []), ...(me?.allergens ?? [])], wants = String(c.query ?? "").toLowerCase().split(" ").filter(Boolean);
  // The same two rules as the server: a meal is not answered with a snack, and a dessert has to be asked for.
  const free = c.query || c.cuisine === "Desserts", suited = (d: Shown) => (free || !c.occasion || d.suits.includes(c.occasion)) && (c.goals ?? []).every((g: string) => d.suits.includes(g))
    && !(c.exclude_cuisines ?? []).includes(d.cuisine) && (free || !Object.keys(c).length || d.cuisine !== "Desserts");
  return dishes.filter((d) => suited(d) && eats(d, c.diet) && eats(d, me?.diet) && !never.some((a) => d.allergens.includes(a)) && !(c.exclude_words ?? []).some((w: string) => d.name.toLowerCase().includes(w))
    && (!c.max_total || d.price_inr <= c.max_total) && d.spice_level >= (c.min_spice ?? 0) && d.spice_level <= (c.max_spice ?? 5) && (!c.max_eta_minutes || d.prep_minutes < c.max_eta_minutes)
    && (!c.cuisine || d.cuisine === c.cuisine) && wants.every((w) => d.name.toLowerCase().includes(w)));
}
