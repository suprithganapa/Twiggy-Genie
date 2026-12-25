import { create } from "zustand";
import { choose, currentTheme, followSystem, type Theme } from "./theme";
import { api, ApiError, stream } from "./api";
import type { Action, Cart, Limits, Me, Message, Order } from "./types";

export type View = "genie" | "explore" | "together" | "orders" | "mission" | "profile" | "lab";
export type OrbState = "idle" | "typing" | "listening" | "speech" | "processing" | "search" | "optimize" | "tools" | "validate" | "speaking" | "confirm" | "success" | "unmet" | "error";
const VIEWS: View[] = ["genie", "explore", "together", "orders", "mission", "profile", "lab"];
const readView = (): View => { const v = location.pathname.slice(1).split("/")[0] as View; return VIEWS.includes(v) ? v : "genie"; };

interface State {
  me: Me | null | undefined; view: View; theme: Theme; messages: Message[]; conversation: string | null;
  cart: Cart | null; limits: Limits; craving: Record<string, any>; pending: string | null; busy: boolean; orb: OrbState;
  order: Order | null; onboarding: string | null; voice: boolean; cartOpen: boolean; cartBusy: string | null; wave: { x: number; y: number; id: number } | null; notice: string | null; stroke: number;
  seen: string[]; // dishes on screen, sent along so that "show me more options" brings new ones
  typed: () => void; boot: () => Promise<void>; go: (v: View) => void; setTheme: (t: Theme, from?: Element | null) => void; set: (p: Partial<State>) => void;
  send: (text: string, action?: Action, source?: "text" | "voice") => Promise<string>; ask: (text: string) => void;
  refreshCart: () => Promise<void>; reconcile: () => Promise<"placed" | "not_placed" | "unknown">; setQuantity: (dish: string, q: number) => Promise<void>; follow: (order: Order) => void;
  newChat: () => void; openChat: (id: string) => Promise<void>; signedIn: (me: Me) => void;
}

/** Puts what was just understood on the ribbon straight away. It can only add exclusions here. */
function understood(s: State, c: Record<string, any>): Partial<State> {
  const limits: Limits = { ...s.limits };
  for (const k of ["max_total", "max_eta_minutes", "diet"] as const) if (c[k] !== undefined) Object.assign(limits, { [k]: c[k] });
  if (c.exclude_allergens?.length) limits.exclude_allergens = [...new Set([...(limits.exclude_allergens ?? []), ...c.exclude_allergens])];
  const craving = c.query || c.cuisine ? {} : { ...s.craving };
  if (c.min_spice !== undefined || c.max_spice !== undefined) { delete craving.min_spice; delete craving.max_spice; }
  for (const k of ["query", "cuisine", "min_spice", "max_spice", "occasion", "goals", "exclude_cuisines"]) if (c[k] !== undefined) craving[k] = c[k];
  return { limits, craving };
}

let follower: AbortController | null = null;
let quiet: number | undefined;
/** What the Genie does while each real tool runs. */
const DOING: Record<string, OrbState> = { search_restaurants: "search", get_menu: "search", optimize_meal: "optimize", explain_constraints: "optimize", preview_order: "validate", set_order_limits: "validate" };
let resting: number | undefined;

export const useGenie = create<State>((set, get) => ({
  me: undefined, view: readView(), theme: currentTheme(), messages: [], conversation: null,
  cart: null, limits: {}, craving: {}, pending: null, busy: false, orb: "idle", order: null, onboarding: null, voice: false, cartOpen: false, cartBusy: null, wave: null, notice: null, stroke: 0, seen: [],

  set: (p) => set(p),
  setTheme: (theme, from) => choose(theme, (t) => set({ theme: t }), from),
  go: (view) => { history.pushState(null, "", view === "genie" ? "/" : `/${view}`); set({ view }); },

  /** Called on each keystroke. The Genie reads along, then goes back to what it was doing. */
  typed: () => {
    if (get().busy) return;
    window.clearTimeout(resting);
    set({ stroke: performance.now(), orb: "typing" });
    resting = window.setTimeout(() => { if (get().orb === "typing") set({ orb: get().pending === "approval" ? "confirm" : "idle" }); }, 1400);
  },

  boot: async () => {
    followSystem((theme) => set({ theme }));
    window.addEventListener("popstate", () => set({ view: readView() }));
    try {
      set({ me: await api<Me>("/me") });
      await get().refreshCart();
      const latest = (await api<Order[]>("/orders"))[0];
      if (latest && !["DELIVERED", "CANCELLED"].includes(latest.status)) get().follow(latest);
    } catch (e) {
      set({ me: null, notice: e instanceof ApiError && e.status === 401 ? null : (e as Error).message });
    }
  },

  signedIn: (me) => {
    const waiting = get().onboarding;
    set({ me, onboarding: null });
    void get().refreshCart();
    if (waiting) void get().send(waiting);
  },

  /** Entry point for the landing prompt: a first-time visitor sets their food rules before anything is searched. */
  ask: (text) => { if (!get().me) set({ onboarding: text }); else { if (get().view !== "genie") get().go("genie"); void get().send(text); } },

  send: async (text, action, source = "text") => {
    if (get().busy) return "";
    window.clearTimeout(quiet); window.clearTimeout(resting);
    const id = crypto.randomUUID();
    if (!get().messages.length) { // Genie Awakening: the wave starts where the orb is now
      const orb = document.querySelector("[data-orb]")?.getBoundingClientRect();
      if (orb) set({ wave: { x: orb.x + orb.width / 2, y: orb.y + orb.height / 2, id: Date.now() } });
    }
    const reply: Message = { id, role: "genie", text: [], components: [], tools: [], trace: [] };
    set((s) => ({ busy: true, orb: "processing", notice: null, messages: [...s.messages,
      ...(text ? [{ ...reply, id: `u-${id}`, role: "user" as const, text: [text] }] : []), reply] }));
    const patch = (f: (m: Message) => Partial<Message>) =>
      set((s) => ({ messages: s.messages.map((m) => (m.id === id ? { ...m, ...f(m) } : m)) }));
    let failed = false;
    try {
      await stream("/chat", (event, d) => {
        if (event === "start") set({ conversation: d.conversation_id });
        else if (event === "text") patch((m) => ({ text: [...m.text, d.text] }));
        else if (event === "trace") {
          patch((m) => ({ trace: [...m.trace, d] }));
          if (d.step === "Understand" && d.data.constraints) set((s) => understood(s, d.data.constraints)); // the closing "state" event has the last word
        }
        else if (event === "component") {
          patch((m) => ({ components: [...m.components, d] }));
          if (d.name === "MoreMatches") set({ seen: d.props.search.exclude_dish_ids });
          if (d.name === "OrderTimeline") get().follow(d.props.order as Order);
        } else if (event === "tool") {
          if (d.status === "running") set({ orb: DOING[d.name] ?? "tools" });
          patch((m) => ({ tools: [...m.tools.filter((t) => t.id !== d.id), d] }));
        } else if (event === "state") set({ cart: d.cart, limits: d.limits, craving: d.craving, pending: d.pending });
        else if (event === "error") failed = true;
        else if (event === "done") patch(() => ({ done: d }));
      }, { body: { message: text, action, source, conversation_id: get().conversation, seen: get().seen } });
    } catch (e) {
      failed = true;
      patch((m) => ({ text: [...m.text, (e as Error).message] }));
      if (e instanceof ApiError && e.status === 401) set({ me: null });
    }
    const placed = action?.type === "approve" && !!get().messages.at(-1)?.components.some((c) => c.name === "OrderTimeline");
    const said = get().messages.at(-1), unmet = !!said?.components.some((c) => c.name === "ConstraintNegotiation") || !!said?.tools.some((t) => t.status === "blocked");
    set({ busy: false, orb: failed ? "error" : placed ? "success" : get().pending === "approval" ? "confirm" : unmet ? "unmet" : "idle" });
    if (failed || placed) quiet = window.setTimeout(() => { if (["error", "success"].includes(get().orb)) set({ orb: "idle" }); }, placed ? 2600 : 4000);
    return get().messages.find((m) => m.id === id)?.text.join(" ") ?? "";
  },

  /** After a lost reply nobody knows whether the order went through, so ask. Placing an order empties the cart in the
   *  same transaction, which makes the cart the evidence. */
  reconcile: async () => {
    await new Promise((r) => setTimeout(r, 1200)); // let a request that did arrive finish
    try {
      await get().refreshCart();
      if (get().cart!.items.length) return "not_placed";
      const latest = (await api<Order[]>("/orders"))[0];
      if (!latest) return "not_placed";
      get().follow(latest);
      return "placed";
    } catch { return "unknown"; }
  },
  refreshCart: async () => { const cart = await api<Cart>("/cart"); set({ cart, limits: cart.limits }); },
  setQuantity: async (dish, quantity) => {
    if (get().cartBusy) return; // one change at a time, so rapid taps cannot race each other
    set({ cartBusy: dish });
    try { set({ cart: await api<Cart>(`/cart/items/${dish}`, "PATCH", { quantity }), pending: null, orb: "idle", notice: null }); }
    catch (e) { set({ notice: (e as Error).message }); }
    set({ cartBusy: null });
  },

  follow: (order) => {
    follower?.abort();
    follower = new AbortController();
    set({ order });
    stream(`/orders/${order.order_id}/stream`, (_, d) => set({ order: d }), { signal: follower.signal }).catch(() => undefined);
  },

  newChat: () => { const cart = get().cart; set({ messages: [], seen: [], conversation: null, limits: cart?.items.length ? cart.limits : {}, craving: {}, pending: null, orb: "idle" }); get().go("genie"); },
  openChat: async (id) => {
    const rows = await api<{ id: number; role: "user" | "genie"; text: string; components: Message["components"] }[]>(`/conversations/${id}`);
    set({ conversation: id, seen: [], pending: null, orb: "idle", messages: rows.map((r) => ({ id: `h-${r.id}`, role: r.role, text: [r.text], components: r.components, tools: [], trace: [] })) });
    get().go("genie");
  },
}));
