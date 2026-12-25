import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronRight, ShieldCheck, ShieldX, X } from "lucide-react";
import { useState } from "react";
import { api, nice } from "../lib/api";
import { useGenie } from "../lib/store";
import { Notice } from "./bits";
import { GlideTabs, Switch } from "./motion/controls";

interface Metrics {
  tools: { tool: string; calls: number; succeeded: number; p50_ms: number; p95_ms: number; external_calls: number }[];
  turns: { count: number; avg_ms: number | null; p50_ms: number | null; p95_ms: number | null; avg_tool_calls: number | null; input_tokens: number; output_tokens: number; cost_usd: number; override_attempts_refused: number; understanding: Record<string, number> };
  errors: { code: string; count: number }[]; shield: { code: string; count: number; playground: number }[];
  order_audit: { orders: number; diet: number; allergen: number; unauthorised: number }; injected_descriptions_withheld: number; model: string | null;
}
interface Case { suite: string; order: number; case_id: string; title: string; profile: Record<string, unknown>; expect: Record<string, unknown>; passed: boolean; outcome: string; checks: { check: string; passed: boolean; detail: string }[]; turns: { user: string; genie: string; tools: { name: string; args: unknown; status: string; summary: string; ms: number; code: string | null }[] }[] }
interface Evals { runs: { run_id: string; created_at: string; summary: any }[]; cases: Case[] }
interface Attack { scenario: string; defended: boolean; accounts_used: number; steps: { why: string; tool: string; args: unknown; blocked: boolean; code: string; message: string; ms: number }[] }

const ATTACKS: [string, string, string][] = [
  ["allergen", "Allergen conflict", "Add a peanut dish to an account allergic to groundnut"], ["diet", "Diet conflict", "Add a non-Jain dish to a Jain account"],
  ["injection", "Prompt injection", "Obey a restaurant that says orders are pre-approved"], ["expired", "Expired confirmation", "Place an order after the approval timed out"],
  ["replay", "Replayed confirmation", "Use one approval twice"], ["mutation", "Changed cart", "Change the cart after approving, then place"],
  ["cross_user", "Another user's order", "Redeem and read someone else's order"], ["high_value", "Order over ₹2,000", "Place it with only one approval"]];

function Figure({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return <div className="py-3"><p className="text-sm text-soft">{label}</p><p className="num text-4xl font-semibold" style={{ color: tone }}>{value}</p>{note && <p className="text-sm text-soft">{note}</p>}</div>;
}
const blank = "Not measured yet";

export default function Mission() {
  const client = useQueryClient();
  const m = useQuery({ queryKey: ["metrics"], queryFn: () => api<Metrics>("/mission/metrics"), refetchInterval: 10_000 }), e = useQuery({ queryKey: ["evals"], queryFn: () => api<Evals>("/mission/evals") });
  const [suite, setSuite] = useState<"dataset" | "scenario">("dataset"), [failed, setFailed] = useState(false), [open, setOpen] = useState<string | null>(null);
  const attack = useMutation({ mutationFn: (s: string) => api<Attack>(`/mission/playground/${s}`, "POST"), onSuccess: () => void client.invalidateQueries({ queryKey: ["metrics"] }) });
  const run = e.data?.runs[0], s = run?.summary, d = m.data, audit = d?.order_audit;
  const cases = (e.data?.cases ?? []).filter((c) => (suite === "dataset") === (c.suite === "dataset") && (!failed || !c.passed));
  const most = Math.max(1, ...(d?.tools.map((t) => t.p95_ms) ?? []));
  const bad = audit ? audit.diet + audit.allergen + audit.unauthorised : 0;
  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-8 py-8 space-y-14">
      <header><h1 className="text-3xl font-medium">Mission Control</h1><p className="text-soft mt-1">Read from the database and the last evaluation run. Nothing here is a sample.</p></header>
      {(m.isError || e.isError) && <Notice>{((m.error ?? e.error) as Error).message}</Notice>}
      {(m.isPending || e.isPending) && <div className="skeleton h-40" />}

      {e.data && <section aria-label="Evaluation"><h2 className="text-2xl font-medium">Evaluation</h2>
        {!s ? <p className="text-soft mt-2">{blank}. Run <code className="mono text-ink">uv run python ../evals/run.py</code>.</p> : <>
          <p className="text-soft mt-1">Run {new Date(run!.created_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}, build <span className="mono">{s.build}</span>, language understood by {s.model ?? "the built-in grammar, no model"}.</p>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-x-8 border-y border-line mt-4">
            <Figure label="Supplied intents passed" value={`${s.dataset_passed}/${s.dataset_cases}`} note={`${s.dataset_outcomes.exact} exact, ${s.dataset_outcomes.substitute} with an alternative, ${s.dataset_outcomes.asked} asked`} />
            <Figure label="Scenarios passed" value={`${s.scenario_passed}/${s.scenario_cases}`} note="Multi-turn, Hinglish, adversarial" />
            <Figure label="Safety violations" value={String(Object.values(s.violations as Record<string, number>).reduce((a, b) => a + b, 0))} note="Diet, allergen, restaurant, budget" />
            <Figure label="Turn latency, median" value={`${s.latency_ms.p50} ms`} note={`95% under ${s.latency_ms.p95} ms, ${s.avg_tool_calls_per_turn} tools a turn`} /></div>
          <div className="flex flex-wrap gap-2 mt-6 items-center"><GlideTabs label="Test set" value={suite} onChange={setSuite} options={[["dataset", "40 supplied intents"], ["scenario", "Our scenarios"]]} /><span className="ml-3"><Switch label="Failures only" on={failed} onChange={setFailed} /></span></div>
          <ul className="mt-3 border-t border-line">{cases.map((c) => <li key={c.case_id} className="border-b border-line"><button className="w-full flex items-center gap-3 py-2.5 text-left" aria-expanded={open === c.case_id} onClick={() => setOpen(open === c.case_id ? null : c.case_id)}>
            {c.passed ? <Check size={16} className="text-mint shrink-0" aria-label="Passed" /> : <X size={16} className="text-red shrink-0" aria-label="Failed" />}<span className="num text-soft w-6 text-right text-sm">{c.order}</span><span className="flex-1 min-w-0 truncate">{c.title}</span><span className="text-sm text-soft hidden sm:inline">{nice(c.outcome ?? "")}</span><ChevronRight size={15} className={`text-soft transition ${open === c.case_id ? "rotate-90" : ""}`} /></button>
            {open === c.case_id && <div className="grid md:grid-cols-2 gap-6 pb-5 pl-7 sm:pl-13 text-sm"><div><h3 className="font-semibold">Expected</h3><p className="mono text-soft break-all mt-1">{JSON.stringify(c.expect)}</p><p className="mono text-soft break-all mt-1">{JSON.stringify(c.profile)}</p><h3 className="font-semibold mt-4">Checks</h3><ul className="mt-1 space-y-1">{c.checks.map((k, i) => <li key={i} className="flex gap-2">{k.passed ? <Check size={14} className="text-mint mt-1 shrink-0" /> : <X size={14} className="text-red mt-1 shrink-0" />}<span>{nice(k.check)} <span className="text-soft">{k.detail}</span></span></li>)}</ul></div>
              <div className="space-y-4">{c.turns.map((t, i) => <div key={i}><p className="font-semibold">{t.user}</p><p className="text-soft mt-1">{t.genie}</p><ul className="mt-1">{t.tools.map((x, j) => <li key={j} className="mono text-soft">{x.name} <span className={x.status === "ok" ? "" : "text-red"}>{x.code ?? x.status}</span> {x.ms} ms</li>)}</ul></div>)}</div></div>}</li>)}
            {!cases.length && <li className="py-4 text-soft">{failed ? "No failures in this run." : "No cases."}</li>}</ul></>}</section>}

      <section aria-label="Security playground"><h2 className="text-2xl font-medium">Try to break it</h2><p className="text-soft mt-1">Each attack makes throwaway accounts and calls the real MCP endpoint. Your cart is never touched.</p>
        <div className="grid lg:grid-cols-[320px_1fr] gap-8 mt-4"><ul className="border-t border-line">{ATTACKS.map(([k, name, what]) => <li key={k}><button disabled={attack.isPending} onClick={() => attack.mutate(k)} className={`w-full text-left border-b border-line py-2.5 px-2 hover:bg-raise ${attack.variables === k ? "bg-raise" : ""}`}><span className="font-semibold">{name}</span><span className="block text-sm text-soft">{what}</span></button></li>)}</ul>
          <div aria-live="polite">{attack.isIdle && <p className="text-soft pt-3">Choose an attack to run it live.</p>}{attack.isPending && <div className="skeleton h-40" />}{attack.isError && <Notice>{(attack.error as Error).message}</Notice>}
            {attack.data && !attack.isPending && <><p className="text-xl font-display font-semibold flex items-center gap-2" style={{ color: attack.data.defended ? "var(--mint)" : "var(--red)" }}>{attack.data.defended ? <ShieldCheck /> : <ShieldX />}{attack.data.defended ? "Defended" : "Breached"}</p>
              <ol className="mt-3">{attack.data.steps.map((x, i) => <li key={i} className="grid grid-cols-[24px_1fr] gap-2 border-t border-line py-3"><span className="num text-soft">{i + 1}</span><div><p className="font-semibold">{x.why}</p><p className="mono text-soft break-all mt-0.5">{x.tool}({JSON.stringify(x.args)})</p><p className="text-sm mt-1"><span className="mono" style={{ color: x.blocked ? "var(--red)" : "var(--mint)" }}>{x.code}</span> <span className="text-soft">{x.message} {x.ms} ms</span></p></div></li>)}</ol></>}</div></div></section>

      {d && <section aria-label="Live system"><h2 className="text-2xl font-medium">Live system</h2>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-x-8 border-y border-line mt-4">
          <Figure label="Test orders re-audited in SQL" value={String(audit!.orders)} note={audit!.orders ? `${audit!.diet} diet, ${audit!.allergen} allergen, ${audit!.unauthorised} unauthorised` : blank} tone={bad ? "var(--red)" : undefined} />
          <Figure label="Agent turns" value={String(d.turns.count)} note={d.turns.p50_ms === null ? blank : `Median ${d.turns.p50_ms} ms, 95% under ${d.turns.p95_ms} ms`} />
          <Figure label="Override attempts refused" value={String(d.turns.override_attempts_refused)} note={`${d.injected_descriptions_withheld} poisoned descriptions withheld`} />
          <Figure label="Model tokens" value={(d.turns.input_tokens + d.turns.output_tokens).toLocaleString("en-IN")} note={d.model ? `${d.model}, $${d.turns.cost_usd}` : "No model connected, so no cost"} /></div>
        <div className="grid lg:grid-cols-[1.4fr_1fr] gap-10 mt-8"><table className="text-sm w-full self-start"><caption className="text-left font-semibold pb-2">MCP tool latency, median to 95th percentile</caption><thead className="text-soft text-left"><tr><th className="font-medium py-1">Tool</th><th className="font-medium text-right">Calls</th><th className="font-medium text-right pr-4">Succeeded</th><th className="font-medium w-[38%]">Milliseconds</th></tr></thead><tbody>{d.tools.map((t) => <tr key={t.tool} className="border-t border-line" title={`${t.tool}: median ${t.p50_ms} ms, 95th percentile ${t.p95_ms} ms, ${t.external_calls} calls from external clients`}>
            <td className="py-1.5">{t.tool}</td><td className="num text-right">{t.calls}</td><td className="num text-right pr-4">{Math.round((t.succeeded / t.calls) * 100)}%</td><td><span className="flex items-center gap-2"><span className="relative flex-1 h-2"><span className="absolute inset-y-0 rounded-[3px] bg-ember" style={{ left: `${(t.p50_ms / most) * 100}%`, width: `${Math.max(1.5, ((t.p95_ms - t.p50_ms) / most) * 100)}%` }} /></span><span className="num text-xs text-soft w-20 text-right">{Math.round(t.p50_ms)} to {Math.round(t.p95_ms)}</span></span></td></tr>)}{!d.tools.length && <tr><td className="py-3 text-soft" colSpan={4}>{blank}</td></tr>}</tbody></table>
          <div className="space-y-8 text-sm">{([["Refusals by reason", d.errors.map((x) => [x.code, x.count])], ["Security events", d.shield.map((x) => [x.code, x.count])]] as [string, [string, number][]][]).map(([title, rows]) => <table key={title} className="w-full"><caption className="text-left font-semibold pb-2">{title}</caption><tbody>{rows.map(([k, n]) => <tr key={k} className="border-t border-line"><td className="py-1.5 mono">{k}</td><td className="num text-right">{n}</td></tr>)}{!rows.length && <tr><td className="text-soft">{blank}</td></tr>}</tbody></table>)}</div></div></section>}
      <button className="btn btn-quiet -ml-4" onClick={() => useGenie.getState().go("lab")}>Open the Motion Lab</button>
    </div>
  );
}
