import { useMutation, useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { Check, Copy, Trash2 } from "lucide-react";
import { useCallback, useEffect, useId, useState } from "react";
import { ALLERGENS, api, ApiError, CUISINES, DIETS, inr, nice, paise, stream } from "../lib/api";
import { ease, spring } from "../lib/motion/tokens";
import { useGenie } from "../lib/store";
import type { Confirmation, Diet, Dish, Order } from "../lib/types";
import { allergenLine, Notice, Spice, VegMark } from "./bits";
import { photoOf, TABLE } from "../lib/photos";
import { DishPhoto } from "./DishPhoto";
import { OrderTimeline, TrustScan } from "./Generative";
import { ActionButton, HoldButton, Switch, type Phase } from "./motion/controls";
import { Rolling } from "./motion/surfaces";

interface Group { group_id: string; name: string; status: string; revision: number; expires_at: string; city: string; order_id: string | null; restaurant_name: string | null; total_inr: number; order?: Order;
  you: { id: string; is_host: boolean; name: string; diet: Diet; allergens: string[]; budget_inr: number; remaining_paise: number };
  people: { id: string; name: string; is_host: boolean; owes_paise: number; ready: boolean }[];
  lines: { line_id: string; quantity: number; shared_by: string[]; line_total_inr: number; dish: Dish }[] }
interface SeatIn { name: string; diet: Diet; allergens: string[]; budget: number; cuisine: string | null; spice: number | null }
type Preview = Confirmation & { confirmation_id: string };
interface Saved { id: string; seat: string; code?: string }
const KEY = "tg-table";
const load = (): Saved | null => { try { return JSON.parse(sessionStorage.getItem(KEY) ?? "null"); } catch { return null; } };

function SeatForm({ title, note, submit, busy, error, action, hosting }: { title: string; note: string; submit: (s: SeatIn, table: string) => void; busy: boolean; error: string; action: string; hosting?: boolean }) {
  const me = useGenie((s) => s.me);
  const [s, setS] = useState<SeatIn>({ name: hosting && me?.kind === "standard" ? me.name : "", diet: me?.diet ?? "veg", allergens: me?.allergens ?? [], budget: me?.budget_inr ?? 300, cuisine: null, spice: null }), [table, setTable] = useState("Our table");
  const chip = (on: boolean) => `btn font-medium ${on ? "bg-selected text-ink border border-(--brand)" : "btn-line"}`;
  return <div className="max-w-5xl mx-auto px-5 sm:px-8 py-10 grid lg:grid-cols-[1.45fr_1fr] gap-12"><form className="w-full max-w-xl mx-auto lg:mx-0 space-y-5" onSubmit={(e) => { e.preventDefault(); submit(s, table); }}>
    <div><h1 className="text-4xl font-medium">{title}</h1><p className="text-soft mt-2">{note}</p></div>
    {hosting && <div><label className="label" htmlFor="table">Table name</label><input id="table" className="field" required maxLength={60} value={table} onChange={(e) => setTable(e.target.value)} /></div>}
    <div className="grid grid-cols-2 gap-4"><div><label className="label" htmlFor="seat">Your name</label><input id="seat" className="field" required maxLength={40} value={s.name} onChange={(e) => setS({ ...s, name: e.target.value })} /></div><div><label className="label" htmlFor="spend">Your budget</label><input id="spend" className="field num" type="number" required min={1} value={s.budget || ""} onChange={(e) => setS({ ...s, budget: +e.target.value })} /></div></div>
    <fieldset><legend className="label">Your diet</legend><div className="flex flex-wrap gap-2">{Object.entries(DIETS).map(([k, v]) => <button type="button" key={k} aria-pressed={s.diet === k} className={chip(s.diet === k)} onClick={() => setS({ ...s, diet: k as Diet })}>{v}</button>)}</div></fieldset>
    <fieldset><legend className="label">Never serve me</legend><div className="flex flex-wrap gap-2">{[...new Set([...ALLERGENS, ...s.allergens])].map((a) => <button type="button" key={a} aria-pressed={s.allergens.includes(a)} className={chip(s.allergens.includes(a))} onClick={() => setS({ ...s, allergens: s.allergens.includes(a) ? s.allergens.filter((x) => x !== a) : [...s.allergens, a] })}>{nice(a)}</button>)}</div></fieldset>
    <div className="grid grid-cols-2 gap-4"><div><label className="label" htmlFor="cu">Favourite cuisine</label><select id="cu" className="field" value={s.cuisine ?? ""} onChange={(e) => setS({ ...s, cuisine: e.target.value || null })}><option value="">No preference</option>{CUISINES.map((c) => <option key={c}>{c}</option>)}</select></div><div><label className="label" htmlFor="sp">Spice</label><select id="sp" className="field" value={s.spice ?? ""} onChange={(e) => setS({ ...s, spice: e.target.value === "" ? null : +e.target.value })}><option value="">No preference</option><option value="1">Mild</option><option value="3">Medium</option><option value="5">Hot</option></select></div></div>
    {error && <Notice>{error}</Notice>}<button className="btn btn-ember w-full min-h-12 text-base" disabled={busy}>{action}</button></form>
    <figure className="hidden lg:block sticky top-10 lg:mt-24"><img src={TABLE.large} alt={`Illustration: ${TABLE.shows}`} width={880} height={600} loading="lazy" decoding="async" className="w-full h-[32rem] object-cover" style={{ objectPosition: TABLE.at }} /><figcaption className="text-xs text-soft mt-2">Illustrative photo of a thali. By <a className="underline underline-offset-2" href={TABLE.href} target="_blank" rel="noreferrer">{TABLE.by}</a>, Unsplash.</figcaption></figure></div>;
}

export default function Together() {
  const [saved, setSaved] = useState<Saved | null>(load), [g, setG] = useState<Group | null>(null), [gone, setGone] = useState("");
  const code = location.hash.slice(1);
  const keep = (s: Saved | null) => { if (s) sessionStorage.setItem(KEY, JSON.stringify(s)); else sessionStorage.removeItem(KEY); setSaved(s); };
  const enter = useMutation({ mutationFn: ({ s, table }: { s: SeatIn; table: string }) => code ? api<any>("/groups/join", "POST", { code, me: s }) : api<any>("/groups", "POST", { name: table, me: s }),
    onSuccess: (r) => { history.replaceState(null, "", "/together"); setGone(""); setG(r.group); keep({ id: r.group_id, seat: r.seat_token, code: r.invite_code }); } });
  useEffect(() => {
    if (!saved || code) return;
    const stop = new AbortController(); let retry: number;
    const go = () => stream(`/groups/${saved.id}/stream`, (_, d) => setG(d), { signal: stop.signal, headers: { "X-Seat-Token": saved.seat } })
      .catch((e) => { if (stop.signal.aborted) return; if (e instanceof ApiError && e.status >= 400 && e.status < 500) { setGone(e.message); setG(null); keep(null); } else retry = window.setTimeout(go, 2000); });
    void go();
    return () => { stop.abort(); clearTimeout(retry); };
  }, [saved?.id, saved?.seat, code]);
  if (code || !saved) return <SeatForm key={code} hosting={!code} title={code ? "Pull up a chair" : "Feed the whole table"} action={code ? "Take my seat" : "Open the table"} busy={enter.isPending} error={enter.error ? (enter.error as Error).message : gone}
    note={code ? "The others see your name and your share. Your diet, allergens and budget stay private." : "Everyone sets their own rules and budget. Genie finds one kitchen that works for all of them and splits the bill."} submit={(s, table) => enter.mutate({ s, table })} />;
  if (!g) return <div className="p-8"><div className="skeleton h-80" /></div>;
  return <Table g={g} seat={saved} setG={setG} leave={async () => { if (g.status === "open") await api(`/groups/${g.group_id}/me`, "DELETE", undefined, { "X-Seat-Token": saved.seat }).catch(() => undefined); keep(null); setG(null); }} />;
}

function Table({ g, seat, setG, leave }: { g: Group; seat: Saved; setG: (g: Group) => void; leave: () => Promise<void> }) {
  const head = { "X-Seat-Token": seat.seat }, base = `/groups/${g.group_id}`;
  const [preview, setPreview] = useState<Preview | null>(null), [extra, setExtra] = useState(false), [phase, setPhase] = useState<Phase>("idle"), [error, setError] = useState(""), [busy, setBusy] = useState(false), [copied, setCopied] = useState(false), [solved, setSolved] = useState(""), [together, setTogether] = useState(false);
  const open = g.status === "open", name = (id: string) => (id === g.you.id ? "You" : g.people.find((p) => p.id === id)?.name ?? "");
  const menu = useQuery({ queryKey: ["group-menu", g.group_id, g.revision], enabled: open, queryFn: () => api<(Dish & { fit: number })[]>(`${base}/menu`, "GET", undefined, head) });
  useEffect(() => setPreview(null), [g.revision]); // the server invalidates the approval too
  const act = useCallback(async (f: () => Promise<void>) => { setBusy(true); setError(""); let ok = true; try { await f(); } catch (e) { setError((e as Error).message); ok = false; } setBusy(false); return ok; }, []);
  const add = (d: Dish) => act(async () => setG(await api<Group>(`${base}/lines`, "POST", { dish_id: d.dish_id, quantity: 1, shared_with: together ? g.people.map((p) => p.id) : [] }, head)));
  const drop = (id: string) => act(async () => setG(await api<Group>(`${base}/lines/${id}`, "DELETE", undefined, head)));
  const solve = () => act(async () => { const r = await api<{ group: Group; result: { proven_optimal: boolean; fairness_floor: number; solve_ms: number } }>(`${base}/optimize`, "POST", { share_a_dish: true }, head); setG(r.group); setSolved(`${r.result.proven_optimal ? "Best possible" : "Best found"} table in ${r.result.solve_ms} ms. The least-suited person still gets a ${r.result.fairness_floor}% match.`); });
  const review = () => act(async () => { setExtra(false); setPreview(await api<Preview>(`${base}/preview`, "POST", undefined, head)); });
  const place = async () => { setPhase("pending"); const ok = await act(async () => { const r = await api<any>(`${base}/place`, "POST", { confirmation_id: preview!.confirmation_id }, head); if (r.order_placed) { setPreview(null); setG({ ...g, status: "ordered", order: r.order }); } else { setPreview({ ...preview!, confirmation_id: r.confirmation_id, expires_at: r.expires_at, reasons: r.reasons }); setExtra(true); } }); setPhase(ok ? "idle" : "failed"); };
  const link = seat.code ? `${location.origin}/together#${seat.code}` : "";
  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-8 py-8">
      <div className="flex flex-wrap justify-between items-start gap-4"><div><h1 className="text-3xl font-medium">{g.name}</h1><p className="text-soft mt-1">{g.restaurant_name ? `${g.restaurant_name}, ${g.city}` : `No kitchen chosen in ${g.city} yet`}{open && `. Open until ${new Date(g.expires_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`}</p></div>
        <div className="flex gap-2">{link && open && <button className="btn btn-line" onClick={() => void navigator.clipboard.writeText(link).then(() => setCopied(true))}>{copied ? <Check size={16} /> : <Copy size={16} />}{copied ? "Invite link copied" : "Copy invite link"}</button>}<ActionButton className="btn btn-quiet" act={leave} busy="Leaving">{g.you.is_host && open ? "Close table" : "Leave table"}</ActionButton></div></div>
      {error && <Notice>{error}</Notice>}{g.status === "expired" && <Notice tone="amber">This table has expired. Open a new one to order.</Notice>}
      {g.order && <div className="mt-6"><OrderTimeline order={{ ...g.order, can_cancel: false }} /></div>}
      <div className="grid lg:grid-cols-2 gap-10 mt-6">
        <div><Round g={g} name={name} />
          {open && g.you.is_host && <div className="flex flex-wrap justify-center gap-3 mt-4"><ActionButton className="btn btn-line" disabled={busy} act={solve} busy="Solving" done="Table set">Let Genie set the table</ActionButton><ActionButton disabled={busy || !g.lines.length} act={review} busy="Checking everyone">Review {inr(g.total_inr)}</ActionButton></div>}
          {open && !g.you.is_host && <p className="text-center text-soft">The host reviews and places the order.</p>}{solved && <p role="status" className="text-sm text-soft text-center mt-3">{solved}</p>}
          {preview && <motion.section initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="ticket p-6 mt-6" aria-label="Group order awaiting your approval"><div className="flex justify-between items-baseline"><span className="text-soft">{extra ? "Second approval" : `${preview.restaurant_name}, ${preview.eta_minutes} min`}</span><span className="num text-3xl font-semibold">{inr(preview.total_inr)}</span></div>
            {preview.reasons?.map((r) => <Notice key={r.code} tone="amber">{r.message}</Notice>)}<div className="mt-4"><HoldButton phase={phase} disabled={busy && phase !== "pending"} onConfirm={() => void place()} pending="Placing order" done="Order placed" label={extra ? "Hold to approve again" : "Hold to order for the table"} again={`Press again to approve ${inr(preview.total_inr)}`} /></div>{preview.passport && <TrustScan passport={preview.passport} />}</motion.section>}
        </div>
        <div><h2 className="text-xl font-medium">On the table</h2><ul className="mt-2">{g.lines.map((l) => <li key={l.line_id} className="flex gap-3 items-center border-t border-line py-3"><DishPhoto dish={l.dish} className="size-14" /><div className="flex-1 min-w-0"><p className="font-medium flex items-center gap-2"><VegMark type={l.dish.veg_type} />{l.quantity > 1 && `${l.quantity} × `}{l.dish.name}</p><p className="text-sm text-soft">{l.shared_by.length === g.people.length && l.shared_by.length > 1 ? "Shared by everyone" : l.shared_by.map(name).join(", ")}</p></div><span className="num">{inr(l.line_total_inr)}</span>
            {open && (g.you.is_host || l.shared_by.includes(g.you.id)) && <button className="size-8 grid place-items-center text-soft hover:text-red" aria-label={`Remove ${l.dish.name}`} disabled={busy} onClick={() => void drop(l.line_id)}><Trash2 size={15} /></button>}</li>)}{!g.lines.length && <li className="text-soft border-t border-line py-3">Empty. {g.you.is_host ? "Pick something below, or let Genie set it." : "Pick something below."}</li>}</ul>
          {open && <><div className="flex flex-wrap justify-between items-center gap-2 mt-8"><h2 className="text-xl font-medium">Fits you</h2>{g.people.length > 1 && <Switch label="Add for everyone to share" on={together} onChange={setTogether} />}</div>
            <p className="text-sm text-soft flex flex-wrap items-center gap-x-1"><Rolling value={g.you.remaining_paise} format={paise} /> left of your {inr(g.you.budget_inr)}. {DIETS[g.you.diet]}{g.you.allergens.length ? `, no ${g.you.allergens.map(nice).join(" or ")}` : ""}.</p>
            <ul className="mt-2 max-h-[420px] overflow-y-auto">{menu.isPending && <li className="skeleton h-24" />}{menu.data?.map((d) => <li key={d.dish_id} className="flex items-center gap-3 border-t border-line py-2.5"><DishPhoto dish={d} className="size-12" /><div className="flex-1 min-w-0"><p className="font-medium flex items-center gap-2"><VegMark type={d.veg_type} /><span className="truncate">{d.name}</span></p><p className="text-sm text-soft flex flex-wrap items-center gap-x-3">{!g.restaurant_name && <span>{d.restaurant_name}</span>}<Spice level={d.spice_level} /><span>{allergenLine(d)}</span></p></div><span className="num">{inr(d.price_inr)}</span><button className="btn btn-line min-h-8 px-3" disabled={busy} aria-label={`Add ${d.name}`} onClick={() => void add(d)}>Add</button></li>)}{menu.data?.length === 0 && <li className="text-soft py-3 border-t border-line">Nothing left here within your budget and rules.</li>}</ul></>}</div>
      </div>
    </div>
  );
}

/** The table from above: people around the rim, dishes in the middle, a line from each dish to whoever eats it. */
function Round({ g, name }: { g: Group; name: (id: string) => string }) {
  const seats = g.people.map((p, i) => { const a = Math.PI / 2 + (i / g.people.length) * Math.PI * 2; return { ...p, x: 250 + Math.cos(a) * 206, y: 230 + Math.sin(a) * 168 }; });
  const plates = g.lines.map((l, i) => { const own = seats.filter((s) => l.shared_by.includes(s.id)), all = own.length > 1; const n = own.length || 1; const mx = own.reduce((t, s) => t + s.x, 0) / n, my = own.reduce((t, s) => t + s.y, 0) / n;
    const k = all ? 0 : 0.5, spin = i * 2.4, off = all ? 30 : 18; return { ...l, own, x: 250 + (mx - 250) * k + Math.cos(spin) * off, y: 230 + (my - 230) * k + Math.sin(spin) * off }; });
  return <svg viewBox="0 0 500 460" className="w-full max-w-lg mx-auto" role="img" aria-label={`${g.people.length} people at the table: ${g.people.map((p) => `${name(p.id)} owes ${paise(p.owes_paise)}`).join(", ")}`}>
    <circle cx="250" cy="230" r="134" fill="var(--raise)" stroke="var(--line-strong)" /><circle cx="250" cy="230" r="124" fill="none" stroke="var(--line)" />
    {plates.flatMap((p) => p.own.map((s) => <motion.line key={p.line_id + s.id} initial={{ opacity: 0 }} animate={{ x1: p.x, y1: p.y, x2: 250 + (s.x - 250) * 0.86, y2: 230 + (s.y - 230) * 0.86, opacity: 0.5 }} transition={spring("travel")} stroke="var(--ember)" strokeWidth="1.5" />))}
    <AnimatePresence>{plates.map((p) => <motion.g key={p.line_id} initial={{ opacity: 0, scale: 0.4, x: p.x, y: p.y }} animate={{ opacity: 1, scale: 1, x: p.x, y: p.y }} exit={{ opacity: 0, scale: 0.4 }} transition={spring("travel")}><title>{p.dish.name}</title><Dishful name={p.dish.name} r={p.own.length > 1 ? 32 : 24} /></motion.g>)}</AnimatePresence>
    <AnimatePresence>{seats.map((s) => <motion.g key={s.id} initial={{ opacity: 0, x: 250 + (s.x - 250) * 1.4, y: 230 + (s.y - 230) * 1.4 }} animate={{ opacity: 1, x: s.x, y: s.y }} exit={{ opacity: 0, scale: 0.6 }} transition={{ ...spring("travel"), opacity: ease("component") }}><circle r="25" fill={s.ready ? "var(--ink)" : "var(--bg)"} stroke="var(--ink)" strokeWidth="1.5" /><text y="6" textAnchor="middle" fontSize="17" fontWeight="700" fill={s.ready ? "var(--bg)" : "var(--ink)"}>{s.name.slice(0, 1).toUpperCase()}</text><text y={s.y < 120 ? -50 : 42} textAnchor="middle" fontSize="13" fill="var(--ink)">{name(s.id).slice(0, 14)}</text><text y={s.y < 120 ? -34 : 58} textAnchor="middle" fontSize="13" fill="var(--soft)">{paise(s.owes_paise)}</text></motion.g>)}</AnimatePresence>
  </svg>;
}

/** A plate seen from above, with the same illustrative photo the menu uses. */
function Dishful({ name, r }: { name: string; r: number }) {
  const p = photoOf({ name }), id = useId();
  return <><circle r={r} fill="var(--bg)" stroke="var(--line-strong)" /><clipPath id={id}><circle r={r - 4} /></clipPath>
    {p ? <image href={p.small} x={-r + 4} y={-r + 4} width={2 * r - 8} height={2 * r - 8} preserveAspectRatio="xMidYMid slice" clipPath={`url(#${id})`} /> : <circle r={r * 0.5} fill="var(--ember)" />}</>;
}
