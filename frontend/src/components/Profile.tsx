import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, CUISINES, inr } from "../lib/api";
import { useGenie } from "../lib/store";
import type { Me, ProfileIn } from "../lib/types";
import { Notice } from "./bits";
import { ActionButton } from "./motion/controls";
import { ThemeToggle } from "./ThemeToggle";
import { ProfileFields } from "./Onboarding";

interface Memory { items: { kind: string; value: string; label: string; source: "explicit" | "inferred"; evidence: string }[]; orders_considered: number; typical_spend_inr: { low: number; high: number } | null }
const KIND: Record<string, string> = { cuisine: "Cuisine", dish: "Dish", restaurant: "Restaurant", spice: "Spice" };

export default function Profile() {
  const { me, set, refreshCart } = useGenie(), client = useQueryClient();
  const [p, setP] = useState<ProfileIn>({ diet: me!.diet, allergens: me!.allergens, city: me!.city, budget: me!.budget_inr });
  const [token, setToken] = useState(""), [copied, setCopied] = useState("");
  const memory = useQuery({ queryKey: ["memory"], queryFn: () => api<Memory>("/memory") });
  const save = useMutation({ mutationFn: () => api<Me>("/me/profile", "PUT", p), onSuccess: (m) => { set({ me: m, pending: null }); void refreshCart(); void client.invalidateQueries(); } });
  const edit = useMutation({ mutationFn: (x: { kind: string; value: string; drop?: boolean }) => x.drop ? api<Memory>(`/memory?kind=${x.kind}&value=${encodeURIComponent(x.value)}`, "DELETE") : api<Memory>("/memory", "POST", { kind: x.kind, value: x.value }), onSuccess: (m) => client.setQueryData(["memory"], m) });
  const issue = useMutation({ mutationFn: () => api<{ token: string }>("/me/mcp-token", "POST"), onSuccess: (t) => setToken(t.token) });
  const url = `${location.origin}/mcp`, config = JSON.stringify({ mcpServers: { "twiggy-genie": { url, headers: { Authorization: `Bearer ${token || "<token>"}` } } } }, null, 2);
  const copy = (what: string, text: string) => void navigator.clipboard.writeText(text).then(() => setCopied(what));
  const signOut = async () => { await api("/auth/logout", "POST"); sessionStorage.clear(); /* the seat at a shared table goes with the account */ location.href = "/"; };
  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-8 space-y-14">
      <section><div className="flex justify-between items-center"><h1 className="text-3xl font-medium">{me!.name}</h1><div className="flex"><span className="lg:hidden"><ThemeToggle /></span><button className="btn btn-quiet" onClick={() => void signOut()}>Sign out</button></div></div>
        <p className="text-soft mt-1 mb-6">Every search, cart and order is checked against these rules on the server. Delivering to {me!.address}.</p>
        <ProfileFields value={p} onChange={setP} />{save.isError && <Notice>{(save.error as Error).message}</Notice>}
        <ActionButton className="btn btn-ember mt-6" act={() => save.mutateAsync()} busy="Re-checking your cart" done="Saved">Save rules</ActionButton>{save.isSuccess && <span role="status" className="text-mint text-sm ml-3">Saved. Your cart was re-checked.</span>}</section>

      <section><h2 className="text-2xl font-medium">What Genie remembers</h2>
        <p className="text-soft mt-1">Used only to break ties between dishes that already fit. Genie never guesses a diet or an allergy from your orders.</p>
        {memory.isPending && <div className="skeleton h-24 mt-4" />}{memory.isError && <Notice>{(memory.error as Error).message}</Notice>}
        {memory.data && <><ul className="mt-4">{memory.data.items.map((i) => <li key={i.kind + i.value} className="flex items-center gap-4 border-t border-line py-2.5"><span className="w-24 text-soft text-sm">{KIND[i.kind]}</span><span className="flex-1 font-medium">{i.label}</span><span className="text-sm text-soft">{i.source === "explicit" ? i.evidence : `Learned from ${i.evidence}`}</span>
          <button className="size-9 grid place-items-center text-soft hover:text-red" aria-label={`Forget ${i.label}`} onClick={() => edit.mutate({ ...i, drop: true })}><Trash2 size={16} /></button></li>)}
          {!memory.data.items.length && <li className="text-soft border-t border-line py-3">Nothing yet. Order something, or add a favourite cuisine.</li>}</ul>
          {memory.data.typical_spend_inr && <p className="text-sm text-soft border-t border-line pt-3">You usually spend {inr(memory.data.typical_spend_inr.low)} to {inr(memory.data.typical_spend_inr.high)}, over {memory.data.orders_considered} orders.</p>}
          <label className="label mt-4" htmlFor="fav">Add a favourite cuisine</label><select id="fav" className="field max-w-60" value="" onChange={(e) => edit.mutate({ kind: "cuisine", value: e.target.value })}><option value="">Choose</option>{CUISINES.map((c) => <option key={c}>{c}</option>)}</select></>}</section>

      <section><h2 className="text-2xl font-medium">Order from another assistant</h2>
        <p className="text-soft mt-1">Connect any MCP client to <code className="mono text-ink">{url}</code>. It gets this account's cart and rules, and the same checks.</p>
        {!token ? <button className="btn btn-line mt-4" disabled={issue.isPending} onClick={() => issue.mutate()}>Create access token</button> : <p className="text-amber text-sm mt-4">This token is shown once and lasts 30 days. Anyone who has it can order as you.</p>}
        {issue.isError && <Notice>{(issue.error as Error).message}</Notice>}
        <pre className="mono bg-raise p-4 mt-4 overflow-x-auto">{config}</pre><button className="btn btn-quiet mt-1" onClick={() => copy("config", config)}><Copy size={15} />{copied ? "Copied" : "Copy config"}</button></section>
    </div>
  );
}
