import { AnimatePresence, motion } from "framer-motion";
import { ChevronRight, X } from "lucide-react";
import { useState } from "react";
import { nice } from "../lib/api";
import { ease, spring } from "../lib/motion/tokens";
import type { Message } from "../lib/types";

const DOT = { running: "var(--amber)", ok: "var(--mint)", blocked: "var(--red)", error: "var(--red)" };

const STAGE: Record<string, string> = { set_order_limits: "Limits", optimize_meal: "Optimise", search_restaurants: "Search", get_menu: "Menu", add_to_cart: "Add", update_cart: "Update", remove_from_cart: "Remove", view_cart: "Cart", preview_order: "Validate", place_order: "Place", track_order: "Track", cancel_order: "Cancel", explain_constraints: "Rules" };

/** Animated Tool Execution Beam: one node per real event, joined in the order they arrived. */
export function ToolBeam({ m, live }: { m: Message; live: boolean }) {
  const steps = [...(m.trace.some((t) => t.step === "Understand") ? [{ id: 0, name: "Intent", status: "ok" as const, code: undefined }] : []), ...[...m.tools].sort((a, b) => a.id - b.id).map((t) => ({ id: t.id, name: STAGE[t.name] ?? t.name, status: t.status, code: t.code }))];
  if (m.id.startsWith("h-") || steps.length < 2 && !live) return null;
  return <ol className="flex flex-wrap items-center gap-y-2 min-h-5" aria-label="Steps Genie ran">{steps.map((s, i) => { const bad = s.status === "blocked" || s.status === "error"; return (
    <li key={s.id} className="flex items-center text-xs" title={s.code}>
      {i > 0 && <svg width="26" height="10" aria-hidden className="mx-1"><motion.path d="M1 5h24" stroke={bad ? "var(--red)" : "var(--ember)"} strokeWidth="1.5" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={ease("component")} /></svg>}
      <motion.span initial={{ scale: 0 }} animate={{ scale: 1 }} transition={spring("snappy")} className={`grid place-items-center size-3 rounded-full mr-1.5 shrink-0 ${s.status === "running" ? "animate-pulse border-2 border-ember" : ""}`} style={{ background: s.status === "running" ? undefined : bad ? "var(--red)" : "var(--ember)" }}>{bad && <X size={9} strokeWidth={4} className="text-bg" />}</motion.span>
      <span className={bad ? "text-red" : s.status === "running" ? "text-ink" : "text-soft"}>{s.name}{bad && ` ${s.status === "blocked" ? "blocked" : "failed"}`}</span></li>); })}</ol>;
}

/** What actually ran for this reply. Every line is an event the server emitted while it worked. */
export function GlassBox({ m, live }: { m: Message; live: boolean }) {
  const [open, setOpen] = useState(false);
  const running = m.tools.find((t) => t.status === "running"), blocked = m.tools.filter((t) => t.status === "blocked").length;
  if (!m.tools.length && !m.trace.length) return null;
  const longest = Math.max(1, ...m.tools.map((t) => t.ms ?? 0));
  return (
    <div className="text-sm">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex items-center gap-1.5 text-soft hover:text-ink py-1">
        <ChevronRight size={14} className={`transition ${open ? "rotate-90" : ""}`} />
        {live ? (running ? `Running ${running.name}` : "Thinking") : <span>{m.tools.length} tool {m.tools.length === 1 ? "call" : "calls"}{m.done && `, ${m.done.latency_ms} ms`}{blocked > 0 && <span className="text-red">, {blocked} blocked by Shield</span>}</span>}
      </button>
      <AnimatePresence initial={false}>{open && <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }} transition={ease("component")} className="overflow-hidden"><div className="border-l border-line ml-1.5 pl-4 mt-1 space-y-4 pb-2">
        {m.trace.map((t, i) => <div key={i}><p><b>{t.step}</b> <span className="text-soft">{t.detail}</span></p><Detail data={t.data} /></div>)}
        {m.tools.length > 0 && <table className="w-full"><caption className="text-left font-semibold pb-1">MCP calls</caption><tbody>{[...m.tools].sort((a, b) => a.id - b.id).map((t) => (
          <tr key={t.id} className="align-top border-t border-line">
            <td className="py-1.5 pr-3 whitespace-nowrap"><span className="inline-block size-2 rounded-full mr-2" style={{ background: DOT[t.status] }} />{t.name}</td>
            <td className="py-1.5 pr-3 text-soft"><span className="mono break-all">{Object.keys(t.args).length ? JSON.stringify(t.args) : "no arguments"}</span><br />{t.code && <span className="text-red">{t.code}: </span>}{t.summary}</td>
            <td className="py-1.5 w-24 text-right num text-soft">{t.ms ?? "…"} ms<span className="block h-1 mt-1 ml-auto rounded-l-[2px] bg-strong" style={{ width: `${((t.ms ?? 0) / longest) * 100}%` }} /></td>
          </tr>))}</tbody></table>}
        {m.done && <p className="text-soft">Understood by {m.done.understanding === "llm" ? "the language model" : m.done.understanding === "grammar_fallback" ? "the grammar, after the model failed" : "the built-in grammar"}. {(m.done.input_tokens ?? 0) + (m.done.output_tokens ?? 0)} tokens, ${(m.done.cost_usd ?? 0).toFixed(5)}.</p>}
      </div></motion.div>}</AnimatePresence>
    </div>
  );
}

function Detail({ data }: { data: Record<string, any> }) {
  const top = data.top as { name: string; score: number; breakdown: Record<string, number> }[] | undefined;
  return (
    <div className="text-soft space-y-1">
      {data.rejected && <p>Ruled out: {Object.entries(data.rejected as Record<string, number>).map(([k, n]) => `${n} by ${k}`).join(", ") || "none"}.</p>}
      {top?.map((t) => <p key={t.name}><span className="text-ink">{t.name}</span> <span className="num">{t.score}</span> <span className="mono">= {Object.entries(t.breakdown).map(([k, v]) => `${nice(k)} ${v}`).join(" + ")}</span></p>)}
      {data.weights && <p>Weights: {data.weights}</p>}
      {data.constraints && Object.keys(data.constraints).length > 0 && <p className="mono break-all">{JSON.stringify(data.constraints)}</p>}
      {data.changes && <p className="mono">{JSON.stringify(data.changes)}</p>}
      {data.checks && <p>{(data.checks as { label: string; status: string }[]).map((c) => `${c.label}: ${c.status}`).join(", ")}</p>}
    </div>
  );
}
