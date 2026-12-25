import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Activity, Flame, Orbit, Plus, ReceiptText, ShoppingBag, UserRound, Users } from "lucide-react";
import { api } from "../lib/api";
import { spring } from "../lib/motion/tokens";
import { useGenie, type View } from "../lib/store";
import { ThemeToggle } from "./ThemeToggle";
import { Wordmark } from "./Wordmark";

const ITEMS: [View, string, typeof Flame][] = [["genie", "Genie", Flame], ["explore", "Constellation", Orbit], ["together", "Together", Users], ["orders", "Orders", ReceiptText], ["profile", "You", UserRound],];
const HOOD: [View, string, typeof Flame] = ["mission", "Mission Control", Activity];

export function Rail() {
  const { view, go, newChat, openChat, conversation, messages } = useGenie();
  const chats = useQuery({ queryKey: ["chats", conversation, messages.length > 0], queryFn: () => api<{ id: string; title: string }[]>("/conversations") });
  const item = ([v, label, Icon]: [View, string, typeof Flame]) => (
    <button key={v} onClick={() => go(v)} aria-current={view === v ? "page" : undefined} className={`relative w-full flex items-center gap-3 px-2 min-h-10 text-sm font-medium ${view === v ? "text-ink" : "text-soft hover:text-ink"}`}>{view === v && <motion.span layoutId="rail" className="absolute inset-0 bg-selected" style={{ borderRadius: 6 }} transition={spring("settle")} />}<Icon size={17} className="relative" style={{ color: view === v ? "var(--brand)" : undefined }} /><span className="relative">{label}</span></button>);
  return (
    <aside className="hidden lg:flex w-56 shrink-0 flex-col border-r border-line p-4">
      <button className="text-left px-2 py-1" onClick={newChat}><Wordmark small /></button>
      <button className="btn btn-line mt-5" onClick={newChat}><Plus size={16} />New craving</button>
      <nav className="mt-5 space-y-0.5" aria-label="Main">{ITEMS.map(item)}</nav>
      <div className="mt-6 flex-1 min-h-0 overflow-y-auto">{!!chats.data?.length && <><h2 className="text-sm text-soft px-2 font-sans tracking-normal">Earlier</h2>
        <ul className="mt-1">{chats.data.slice(0, 12).map((c) => <li key={c.id}><button onClick={() => void openChat(c.id)} className={`w-full truncate text-left text-sm px-2 py-1.5 rounded-md hover:text-ink ${c.id === conversation ? "text-ink" : "text-soft"}`}>{c.title}</button></li>)}</ul></>}</div>
      <div className="border-t border-line pt-3 mt-3">{item(HOOD)}</div><div className="px-2"><ThemeToggle label /></div>
    </aside>
  );
}

export function MobileBar() {
  const { view, go, cart, set } = useGenie(), tab = "flex-1 min-w-0 h-14 flex flex-col items-center justify-center gap-0.5 text-[11px] font-medium";
  return (
    <nav aria-label="Main" className="lg:hidden fixed bottom-0 inset-x-0 z-30 bg-bg border-t border-line flex justify-around pb-[env(safe-area-inset-bottom)]">
      {ITEMS.map(([v, label, Icon]) => <button key={v} aria-current={view === v ? "page" : undefined} onClick={() => go(v)} className={tab} style={{ color: view === v ? "var(--ember-ink)" : "var(--soft)" }}><Icon size={20} aria-hidden /><span>{v === "explore" ? "Explore" : label}</span></button>)}
      {!!cart?.item_count && <button data-cart aria-label={`Cart, ${cart.item_count} ${cart.item_count === 1 ? "item" : "items"}`} onClick={() => set({ cartOpen: true })} className={`${tab} relative text-ink`}><ShoppingBag size={20} aria-hidden /><span>Cart</span><span className="num absolute top-1 left-1/2 ml-1.5 text-[11px] bg-action text-onaction rounded-full min-w-4 px-1">{cart.item_count}</span></button>}
    </nav>
  );
}
