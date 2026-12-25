import { motion } from "framer-motion";
import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useDialog } from "../hooks/useDialog";
import { ALLERGENS, api, CITIES, DIETS, nice } from "../lib/api";
import { useReading } from "../lib/reading";
import { useGenie } from "../lib/store";
import type { Diet, Me, ProfileIn } from "../lib/types";
import { ease, spring } from "../lib/motion/tokens";
import { Notice } from "./bits";
import { ActionButton } from "./motion/controls";
import { Photo } from "./Photo";

export function ProfileFields({ value, onChange }: { value: ProfileIn; onChange: (p: ProfileIn) => void }) {
  const [other, setOther] = useState("");
  const toggle = (a: string) => onChange({ ...value, allergens: value.allergens.includes(a) ? value.allergens.filter((x) => x !== a) : [...value.allergens, a] });
  const chip = (on: boolean) => `btn font-medium ${on ? "bg-selected text-ink border border-(--brand)" : "btn-line"}`;
  return (
    <div className="space-y-5" data-first>
      <fieldset><legend className="label">Your diet</legend><div className="flex flex-wrap gap-2">{Object.entries(DIETS).map(([k, v]) =>
        <button type="button" key={k} aria-pressed={value.diet === k} className={chip(value.diet === k)} onClick={() => onChange({ ...value, diet: k as Diet })}>{v}</button>)}</div></fieldset>
      <fieldset><legend className="label">Never serve me</legend><div className="flex flex-wrap gap-2">{[...ALLERGENS, ...value.allergens.filter((a) => !ALLERGENS.includes(a))].map((a) =>
        <button type="button" key={a} aria-pressed={value.allergens.includes(a)} className={chip(value.allergens.includes(a))} onClick={() => toggle(a)}>{nice(a)}</button>)}
        <input className="field w-40 min-h-10" value={other} onChange={(e) => setOther(e.target.value)} placeholder="Another allergen" aria-label="Another allergen" maxLength={40}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (other.trim()) toggle(other.trim().toLowerCase()); setOther(""); } }} onBlur={() => { if (other.trim()) toggle(other.trim().toLowerCase()); setOther(""); }} /></div></fieldset>
      <div className="grid grid-cols-2 gap-4">
        <div><label className="label" htmlFor="city">City</label><select id="city" className="field" value={value.city} onChange={(e) => onChange({ ...value, city: e.target.value })}>{CITIES.map((c) => <option key={c}>{c}</option>)}</select></div>
        <div><label className="label" htmlFor="budget">Usual budget (optional)</label><input id="budget" className="field num" type="number" min={1} inputMode="numeric" placeholder="₹" value={value.budget ?? ""} onChange={(e) => onChange({ ...value, budget: e.target.value ? Number(e.target.value) : null })} /></div>
      </div>
    </div>
  );
}

export function Onboarding() {
  const { onboarding, signedIn, set } = useGenie();
  const [mode, setMode] = useState<"guest" | "signup" | "login">(onboarding ? "guest" : "login");
  const [profile, setProfile] = useState<ProfileIn>({ diet: "veg", allergens: [], city: "Bengaluru", budget: null });
  const [who, setWho] = useState({ name: "", email: "", password: "" });
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const box = useRef<HTMLFormElement>(null);
  // Rules already in the craving are ticked for them, once, and said out loud. Nothing is saved until they press the button.
  const said = useReading(onboarding ?? "").data?.constraints, filled = useRef(false), [heard, setHeard] = useState(false);
  useEffect(() => {
    if (!said || !onboarding || filled.current) return;
    filled.current = true;
    if (said.diet || said.exclude_allergens?.length) { setHeard(true); setProfile((p) => ({ ...p, diet: said.diet ?? p.diet, allergens: said.exclude_allergens ?? p.allergens })); }
  }, [said, onboarding]);
  const close = () => set({ onboarding: null });
  useDialog(box, close, "[data-first] button, input");
  const submit = async () => {
    setBusy(true); setError("");
    try {
      signedIn(await api<Me>(`/auth/${mode}`, "POST", mode === "guest" ? { profile } : mode === "signup" ? { ...who, profile } : { email: who.email, password: who.password }));
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };
  const tab = (m: typeof mode, t: string) => <button type="button" aria-pressed={mode === m} onClick={() => { setMode(m); setError(""); }} className={`pb-2 border-b-2 text-sm font-semibold ${mode === m ? "border-ember" : "border-transparent text-soft"}`}>{t}</button>;
  return (
    <motion.div className="fixed inset-0 z-50 bg-black/70 grid items-end sm:place-items-center overflow-y-auto" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={ease("component")}>
      <motion.form ref={box} role="dialog" aria-modal="true" aria-label="Set your food rules" initial={{ y: 40 }} animate={{ y: 0 }} exit={{ y: 24 }} transition={spring("settle")} onSubmit={(e) => { e.preventDefault(); void submit(); }} className="bg-bg w-full max-w-xl lg:max-w-5xl rounded-t-lg sm:rounded-lg shadow-soft lg:grid lg:grid-cols-[0.72fr_1fr]">
        <Photo flush className="hidden lg:block h-full min-h-0" />
        <div className="p-6 sm:p-8 min-w-0">
        <div className="flex justify-between gap-4"><h2 className="text-2xl font-medium">{mode === "login" ? "Welcome back" : "First, what must I never get wrong?"}</h2><button type="button" className="text-soft size-11 -mt-2 -mr-2 shrink-0 grid place-items-center" aria-label="Close" onClick={close}><X size={20} /></button></div>
        {mode !== "login" && <p className="text-soft mt-1">These rules are enforced on every order and can't be talked around in chat.</p>}
        {mode !== "login" && !!onboarding && <p className="mt-4 pl-3 border-l-2 border-ember"><span className="font-display text-lg">“{onboarding}”</span>{heard && <span className="block text-sm text-soft mt-0.5">The rules in your message are ticked below. Change anything that's only for today.</span>}</p>}
        <div className="flex gap-5 border-b border-line my-5">{tab("guest", "Continue as guest")}{tab("signup", "Create account")}{tab("login", "Sign in")}</div>
        {mode !== "guest" && <div className="space-y-4 mb-5">
          {mode === "signup" && <div><label className="label" htmlFor="name">Name</label><input id="name" required maxLength={60} className="field" autoComplete="name" value={who.name} onChange={(e) => setWho({ ...who, name: e.target.value })} /></div>}
          <div><label className="label" htmlFor="email">Email</label><input id="email" required type="email" className="field" autoComplete="email" value={who.email} onChange={(e) => setWho({ ...who, email: e.target.value })} /></div>
          <div><label className="label" htmlFor="password">Password{mode === "signup" && " (10 characters or more)"}</label><input id="password" required type="password" minLength={mode === "signup" ? 10 : 1} className="field" autoComplete={mode === "signup" ? "new-password" : "current-password"} value={who.password} onChange={(e) => setWho({ ...who, password: e.target.value })} /></div></div>}
        {mode !== "login" && <ProfileFields value={profile} onChange={setProfile} />}
        {error && <Notice>{error}</Notice>}
        <ActionButton submit={busy ? "pending" : "idle"} busy="Saving" className="btn btn-ember w-full mt-6 min-h-12 text-base">{mode === "login" ? "Sign in" : mode === "signup" ? "Create account" : onboarding ? "Save and find my food" : "Save and start"}</ActionButton></div>
      </motion.form>
    </motion.div>
  );
}
