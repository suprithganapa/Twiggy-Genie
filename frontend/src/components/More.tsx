import { useInfiniteQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowLeftRight, Check, Clock, Plus, Scale, Star, X } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import { api, inr } from "../lib/api";
import { ease, spring, stagger } from "../lib/motion/tokens";
import { baseName } from "../lib/photos";
import { useGenie } from "../lib/store";
import type { Cart, Match, Matches } from "../lib/types";
import { allergenLine, Favourite, Notice, Spice, VegMark } from "./bits";
import { DishDetail } from "./DishDetail";
import { DishPhoto } from "./DishPhoto";
import { ActionButton, GlideTabs } from "./motion/controls";
import { Sheet } from "./motion/surfaces";

type Sort = "relevance" | "price" | "rating" | "time";
const SORTS: [Sort, string][] = [["relevance", "Best match"], ["price", "Price"], ["rating", "Rating"], ["time", "Fastest"]];
const PAGE = 9, MOST = 3;

/** Every further dish that keeps to the same rules, a page at a time. Paging, sorting and comparing never call a model, and
 *  nothing here is ordered: a tap changes the cart, and the cart still has to be previewed and approved. */
export function MoreMatches({ matches, search }: { matches: Matches; search: Record<string, unknown>; active: boolean }) {
  const [sort, setSort] = useState<Sort>("relevance"), [picked, setPicked] = useState<Match[]>([]), [comparing, setComparing] = useState(false), [error, setError] = useState("");
  const kitchen = useGenie((s) => s.cart?.items.length ? s.cart.restaurant_id : null), portions = Number(search.portions ?? 1);
  const pages = useInfiniteQuery({
    queryKey: ["matches", search, sort], staleTime: Infinity, initialPageParam: 0, retry: 1,
    queryFn: ({ pageParam }) => api<Matches>("/matches", "POST", { ...search, sort, offset: pageParam, limit: PAGE }),
    getNextPageParam: (_, all) => { const had = all.reduce((n, p) => n + p.items.length, 0); return had < all[0].total && all.at(-1)!.items.length ? had : undefined; },
    initialData: sort === "relevance" ? { pages: [matches], pageParams: [0] } : undefined, placeholderData: (before) => before,
  });
  const dishes = pages.data?.pages.flatMap((p) => p.items) ?? [], total = pages.data?.pages[0].total ?? matches.total, next = Math.min(PAGE, total - dishes.length);
  const ids = dishes.map((d) => d.dish_id).join();
  useEffect(() => { useGenie.setState((s) => ({ seen: [...new Set([...s.seen, ...ids.split(",").filter(Boolean)])].slice(-100) })); }, [ids]);
  const toggle = (d: Match) => setPicked((p) => p.some((x) => x.dish_id === d.dish_id) ? p.filter((x) => x.dish_id !== d.dish_id) : p.length < MOST ? [...p, d] : p);

  return <section aria-label="More matches for your craving" className="@container pt-4">
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div><h3 className="text-2xl font-medium">More matches for your craving</h3>
        <p className="text-sm text-soft mt-1" role="status">{dishes.length === total ? (total === 1 ? "One more dish keeps" : `All ${total} other dishes that keep`) : `${dishes.length} of ${total} other dishes that keep`} to your diet, allergies and limits</p></div>
      {total > 1 && <div className="max-w-full overflow-x-auto [scrollbar-width:none] [&_button]:whitespace-nowrap"><GlideTabs label="Sort matches" value={sort} onChange={setSort} options={SORTS} /></div>}
    </div>
    <ul className={`grid grid-cols-2 @2xl:grid-cols-3 gap-x-4 gap-y-7 mt-5 transition-opacity ${pages.isPlaceholderData ? "opacity-50" : ""}`} aria-busy={pages.isFetching}>
      {dishes.map((d, i) => <Tile key={d.dish_id} dish={d} order={i % PAGE} portions={portions} picked={picked.some((x) => x.dish_id === d.dish_id)} full={picked.length >= MOST} toggle={() => toggle(d)} fail={setError} />)}
      {pages.isFetchingNextPage && Array.from({ length: next }, (_, i) => <li key={`s${i}`} aria-hidden><div className="skeleton aspect-[4/3] rounded-lg" /><div className="skeleton h-4 w-3/4 mt-3 rounded-sm" /><div className="skeleton h-4 w-1/2 mt-2 rounded-sm" /></li>)}
    </ul>
    {(error || pages.isError) && <Notice>{error || (pages.error as Error).message}</Notice>}
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2 mt-6">
      {pages.hasNextPage && <button className="btn btn-line" disabled={pages.isFetching} onClick={() => void pages.fetchNextPage()}>{pages.isFetchingNextPage ? "Loading" : `Show ${next} more`}</button>}
      {kitchen && dishes.some((d) => d.restaurant_id !== kitchen) && <p className="text-sm text-soft">One order comes from one kitchen, so a dish from another one replaces your cart.</p>}
    </div>
    <p className="text-xs text-soft mt-3">Photos are illustrations of the kind of dish.{dishes.some((d) => d.tag) && " Notes such as “likely high in protein” are estimates: the menus list no nutrition figures."}</p>
    <AnimatePresence>{picked.length > 0 && <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 16 }} transition={spring("settle")} className="sticky bottom-20 z-10 mt-4 flex items-center gap-3 bg-raise border border-strong rounded-lg p-2 pl-3 shadow-soft">
      <span className="flex [&>*+*]:-ml-3">{picked.map((d) => <DishPhoto key={d.dish_id} dish={d} className="size-10 ring-2 ring-raise" />)}</span>
      <span className="flex-1 text-sm text-soft truncate" role="status">{picked.length === 1 ? "Pick another to compare" : `${picked.length} picked`}</span>
      <button className="btn btn-ember" disabled={picked.length < 2} onClick={() => setComparing(true)}>Compare</button>
      <button className="size-10 grid place-items-center text-soft hover:text-ink" aria-label="Clear comparison" onClick={() => setPicked([])}><X size={18} /></button></motion.div>}</AnimatePresence>
    <Sheet open={comparing} close={() => setComparing(false)} label="Compare dishes"><Compare dishes={picked} portions={portions} /></Sheet>
  </section>;
}

function Tile({ dish, order, portions, picked, full, toggle, fail }: { dish: Match; order: number; portions: number; picked: boolean; full: boolean; toggle: () => void; fail: (e: string) => void }) {
  const id = useId(), [open, setOpen] = useState(false);
  return <motion.li layout="position" data-dish={dish.dish_id} className="group flex flex-col min-w-0" initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ ...ease("component", stagger(order)), layout: spring("settle") }}>
    <div className="relative">
      <button className="block w-full overflow-hidden rounded-lg" onClick={() => setOpen(true)} aria-label={`Details of ${dish.name} from ${dish.restaurant_name}`}><DishPhoto dish={dish} wide share={`${id}photo`} className="aspect-[4/3] w-full [&_img]:transition-transform [&_img]:duration-500 motion-safe:group-hover:[&_img]:scale-[1.04]" /></button>
      <button type="button" aria-pressed={picked} disabled={!picked && full} aria-label={`Compare ${dish.name}`} title={!picked && full ? `Compare up to ${MOST}` : "Compare"} onClick={toggle}
        className={`absolute top-2 left-2 size-9 grid place-items-center rounded-full transition-colors disabled:opacity-50 ${picked ? "bg-action text-onaction" : "bg-bg text-soft hover:text-ink"}`}>{picked ? <Check size={16} /> : <Scale size={16} />}</button>
      <span className="absolute top-2 right-2 rounded-full bg-bg size-9 grid place-items-center overflow-visible"><Favourite name={dish.name} /></span>
    </div>
    <h4 className="font-semibold leading-snug mt-3 flex gap-1.5"><span className="mt-[3px]"><VegMark type={dish.veg_type} /></span><motion.span layoutId={`${id}name`} transition={spring("settle")} className="min-w-0 break-words">{dish.name}</motion.span></h4>
    <p className="text-xs text-soft mt-0.5 truncate" title={dish.restaurant_name}>{dish.restaurant_name}, {dish.cuisine}</p>
    <p className="flex flex-wrap items-center gap-x-3 gap-y-0.5 mt-1.5 text-sm text-soft num"><motion.span layoutId={`${id}price`} transition={spring("settle")} className="text-base font-semibold text-ink">{inr(dish.price_inr)}</motion.span>
      <span className="inline-flex items-center gap-1" title="Delivery time"><Clock size={13} aria-hidden />{dish.eta_minutes} min</span><span className="inline-flex items-center gap-1" title="Rating"><Star size={13} aria-hidden /><span className="sr-only">Rated </span>{dish.rating}</span></p>
    {dish.tag && <p className="text-xs text-emberink mt-1" title="An estimate from the kind of dish. The menus list no nutrition figures.">{dish.tag}</p>}
    <div className="mt-auto pt-3"><CartActions dish={dish} portions={portions} fail={fail} /></div>
    {createPortal(<AnimatePresence>{open && <DishDetail key="d" id={id} dish={dish} close={() => setOpen(false)}><CartActions dish={dish} portions={portions} fail={fail} big /></DishDetail>}</AnimatePresence>, document.body)}
  </motion.li>;
}

/** Add, or replace what is there. A different kitchen can only replace, and a cart with several dishes asks once more. */
function CartActions({ dish, portions, fail, big }: { dish: Match; portions: number; fail: (e: string) => void; big?: boolean }) {
  const { cart, busy, set } = useGenie(), [sure, setSure] = useState(false), lines = cart?.items.length ?? 0;
  useEffect(() => { if (!sure) return; const t = setTimeout(() => setSure(false), 5000); return () => clearTimeout(t); }, [sure]);
  const put = async (replace: boolean) => {
    if (useGenie.getState().cartBusy) return false;
    fail(""); set({ cartBusy: dish.dish_id }); setSure(false);
    try { set({ cart: await api<Cart>("/cart/items", "POST", { dish_id: dish.dish_id, quantity: portions, replace_cart: replace }), pending: null, notice: null, orb: "idle" }); return true; }
    catch (e) { fail((e as Error).message); return false; }
    finally { set({ cartBusy: null }); }
  };
  if (cart?.items.some((i) => i.dish_id === dish.dish_id)) return <p className="inline-flex items-center gap-1.5 min-h-10 text-sm font-semibold text-mint"><Check size={16} aria-hidden />In your cart</p>;
  const here = !lines || cart!.restaurant_id === dish.restaurant_id, tall = big ? "min-h-12" : "", what = baseName(dish.name);
  if (sure) return <button className={`btn btn-ember w-full px-2 ${tall}`} disabled={busy} onClick={() => void put(true)}>Replace {lines} dishes?</button>;
  const swap = async () => { if (lines > 1) { setSure(true); return true; } return put(true); };
  return <div className="flex gap-2">
    {here ? <ActionButton className={`btn btn-line flex-1 px-2 ${tall}`} act={() => put(false)} busy="Adding" done="Added" disabled={busy}><Plus size={15} aria-hidden /><span>Add{portions > 1 && ` ${portions}`}</span><span className="sr-only"> {what}</span></ActionButton>
      : <ActionButton className={`btn btn-line flex-1 px-2 ${tall}`} act={swap} busy="Replacing" disabled={busy}><ArrowLeftRight size={15} aria-hidden /><span>Replace cart</span><span className="sr-only"> with {what}</span></ActionButton>}
    {here && lines > 0 && <button type="button" className={`btn btn-line px-3 ${tall}`} disabled={busy} title="Replace your cart with this" aria-label={`Replace your cart with ${what}`} onClick={() => void swap()}><ArrowLeftRight size={15} aria-hidden /></button>}
  </div>;
}

function Compare({ dishes, portions }: { dishes: Match[]; portions: number }) {
  const [error, setError] = useState(""), best = (f: (d: Match) => number) => Math.min(...dishes.map(f));
  const mark = (d: Match, f: (d: Match) => number, word: string) => dishes.some((x) => f(x) !== f(d)) && f(d) === best(f) ? <span className="block text-xs text-mint font-sans">{word}</span> : null;
  const rows: [string, (d: Match) => React.ReactNode][] = [
    ["Price", (d) => <><b className="num text-lg">{inr(d.price_inr)}</b>{mark(d, (x) => x.price_inr, "Lowest")}</>],
    ["Arrives", (d) => <><span className="num">{d.eta_minutes} min</span>{mark(d, (x) => x.eta_minutes ?? 999, "Soonest")}</>],
    ["Rated", (d) => <><span className="num">{d.rating}</span>{mark(d, (x) => -x.rating, "Highest")}</>],
    ["Spice", (d) => <Spice level={d.spice_level} />], ["Kitchen", (d) => `${d.restaurant_name}, rated ${d.restaurant_rating}`], ["Allergens", allergenLine],
    ...(dishes.some((d) => d.tag) ? [["Estimate", (d) => d.tag ?? "Unknown"]] as [string, (d: Match) => React.ReactNode][] : [])];
  return <div className="p-5 pt-2 overflow-x-auto"><table className="w-full text-sm align-top table-fixed min-w-[20rem]"><caption className="text-left text-xl font-display font-medium pb-3">Side by side</caption>
    <thead><tr><td className="w-16 sm:w-20" />{dishes.map((d) => <th key={d.dish_id} scope="col" className="text-left align-top font-semibold pr-3 pb-3"><DishPhoto dish={d} className="w-full h-20 mb-2" />{d.name}</th>)}</tr></thead>
    <tbody>{rows.map(([k, f]) => <tr key={k} className="border-t border-line"><th scope="row" className="text-left font-normal text-soft py-2.5 pr-2 align-top">{k}</th>{dishes.map((d) => <td key={d.dish_id} className="py-2.5 pr-3 align-top break-words">{f(d)}</td>)}</tr>)}
      <tr className="border-t border-line"><td />{dishes.map((d) => <td key={d.dish_id} className="pt-3 pr-3"><CartActions dish={d} portions={portions} fail={setError} /></td>)}</tr></tbody></table>{error && <Notice>{error}</Notice>}</div>;
}
