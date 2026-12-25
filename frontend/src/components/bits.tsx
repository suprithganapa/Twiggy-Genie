import { Check, CircleHelp, TriangleAlert, X } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { Check as PolicyCheck, Dish } from "../lib/types";
import { api, nice } from "../lib/api";
import { LiquidHeart } from "./motion/controls";

/** Spice as five ticks, readable without colour. */
export function Spice({ level }: { level: number }) {
  return (
    <span className="inline-flex items-end gap-[3px]" role="img" aria-label={`Spice ${level} of 5`} title={`Spice ${level} of 5`}>
      {[1, 2, 3, 4, 5].map((i) => <span key={i} className="w-[4px] rounded-[1px]" style={{ height: 4 + i * 2, background: i <= level ? "var(--ember)" : "var(--line)" }} />)}
    </span>
  );
}

/** The Indian food-label mark: a dot in a square for veg and egg, a triangle for non-veg. */
export function VegMark({ type }: { type: Dish["veg_type"] }) {
  const color = { veg: "var(--mint)", egg: "var(--amber)", nonveg: "var(--red)" }[type];
  const label = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" }[type];
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" role="img" aria-label={label} className="shrink-0"><title>{label}</title>
      <rect x="1" y="1" width="12" height="12" fill="none" stroke={color} strokeWidth="1.5" />
      {type === "nonveg" ? <path d="M7 4l3.2 5.6H3.8z" fill={color} /> : <circle cx="7" cy="7" r="2.8" fill={color} />}
    </svg>
  );
}

export const STATUS = {
  pass: { icon: Check, color: "var(--mint)", word: "Pass" }, fail: { icon: X, color: "var(--red)", word: "Fail" },
  unknown: { icon: CircleHelp, color: "var(--amber)", word: "Can't verify" }, attention: { icon: TriangleAlert, color: "var(--amber)", word: "Look at this" },
};
export function StatusRow({ check }: { check: PolicyCheck }) {
  const s = STATUS[check.status], Icon = s.icon;
  return (
    <li className="grid grid-cols-[20px_1fr] gap-2 py-2">
      <Icon size={16} style={{ color: s.color }} className="mt-[3px]" aria-hidden />
      <div><span className="font-semibold text-sm">{check.label}</span> <span className="text-xs" style={{ color: s.color }}>{s.word}{check.status !== "pass" && ` (${check.code})`}</span>
        <p className="text-sm text-soft">{check.detail}</p></div>
    </li>
  );
}

export function Notice({ children, tone = "red" }: { children: ReactNode; tone?: "red" | "amber" }) {
  return <p role="alert" className="flex gap-2 text-sm py-2" style={{ color: `var(--${tone})` }}><TriangleAlert size={16} className="mt-0.5 shrink-0" />{children}</p>;
}

export const allergenLine = (d: Pick<Dish, "allergens">) => (d.allergens.length ? `Lists ${d.allergens.map(nice).join(", ")}` : "No listed allergens");

/** A favourite is an explicit dish preference in Genie's memory. It breaks ties; it never overrides a rule. */
export function Favourite({ name }: { name: string }) {
  const client = useQueryClient(), value = name.replace(/ \((Combo|Large|Regular|Special)\)$/, ""), key = ["memory"];
  type Memory = { items: { kind: string; value: string; label: string; source: string; evidence: string }[] };
  const memory = useQuery({ queryKey: key, queryFn: () => api<Memory>("/memory") });
  const on = !!memory.data?.items.some((i) => i.kind === "dish" && i.value === value && i.source === "explicit");
  const save = useMutation({
    mutationFn: (want: boolean) => want ? api<Memory>("/memory", "POST", { kind: "dish", value }) : api<Memory>(`/memory?kind=dish&value=${encodeURIComponent(value)}`, "DELETE"),
    onMutate: async (want) => { await client.cancelQueries({ queryKey: key }); const before = client.getQueryData<Memory>(key);
      if (before) client.setQueryData<Memory>(key, { ...before, items: [...(want ? [{ kind: "dish", value, label: value, source: "explicit", evidence: "You told Genie" }] : []), ...before.items.filter((i) => i.kind !== "dish" || i.value !== value)] }); return before; },
    onError: (_, __, before) => client.setQueryData(key, before), onSuccess: (m) => client.setQueryData(key, m) });
  return <span className="inline-flex items-center"><LiquidHeart on={on} disabled={!memory.data || save.isPending} onToggle={() => save.mutate(!on)} label={on ? `Remove ${value} from favourites` : `Add ${value} to favourites`} />{save.isError && <span role="alert" className="text-xs text-red">Not saved</span>}</span>;
}
