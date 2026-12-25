import { motion } from "framer-motion";
import { Mic, MicOff, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useDialog } from "../hooks/useDialog";
import { useGenie, type OrbState } from "../lib/store";
import { GlideTabs } from "./motion/controls";
import { Orb } from "./Orb";
import { ConfirmationPanel } from "./Generative";
import type { Confirmation } from "../lib/types";

const Recognition: any = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition;
const WORDS: Partial<Record<OrbState, string>> = { idle: "Tap the mic and talk", listening: "Listening", speech: "Listening", typing: "Tap the mic and talk", processing: "Understanding", search: "Searching menus", optimize: "Comparing meals", unmet: "Nothing meets every limit", tools: "Building your order", validate: "Checking your rules", success: "Order placed", speaking: "Speaking", confirm: "Say “confirm order” or tap approve", error: "That did not work" };

export function Voice() {
  const { set, send, orb, messages, busy, pending } = useGenie();
  const [local, setLocal] = useState<OrbState | null>(null), [heard, setHeard] = useState(""), [level, setLevel] = useState(0), [problem, setProblem] = useState("");
  const [typed, setTyped] = useState("");
  const rec = useRef<any>(null), mic = useRef<{ stream: MediaStream; ctx: AudioContext; raf: number } | null>(null);
  const reply = messages.at(-1)?.role === "genie" ? messages.at(-1)! : null;
  const panel = reply?.components.findLast((c) => c.name === "ConfirmationPanel");

  const closeMic = useCallback(() => {
    rec.current?.abort(); rec.current = null; setLevel(0);
    if (mic.current) { cancelAnimationFrame(mic.current.raf); mic.current.stream.getTracks().forEach((t) => t.stop()); void mic.current.ctx.close(); mic.current = null; }
  }, []);

  const speak = useCallback((text: string) => {
    if (!text || !("speechSynthesis" in window)) return setLocal(null);
    const u = new SpeechSynthesisUtterance(text.replace(/₹([\d,]+)/g, "$1 rupees"));
    u.lang = "en-IN"; u.voice = speechSynthesis.getVoices().find((v) => v.lang === "en-IN") ?? null;
    u.onend = u.onerror = () => setLocal(null);
    setLocal("speaking"); speechSynthesis.cancel(); speechSynthesis.speak(u);
  }, []);

  const run = useCallback(async (text: string) => { closeMic(); setLocal(null); setHeard(text); speak(await send(text, undefined, "voice")); }, [closeMic, send, speak]);

  const listen = useCallback(async () => {
    speechSynthesis?.cancel(); setProblem(""); setHeard("");
    if (!Recognition) return setProblem("This browser has no speech recognition. Type below instead, and I'll answer aloud.");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const ctx = new AudioContext(), an = ctx.createAnalyser(), data = new Uint8Array(256);
      an.fftSize = 512; ctx.createMediaStreamSource(stream).connect(an);
      const m = { stream, ctx, raf: 0 };
      const tick = () => { an.getByteTimeDomainData(data); let s = 0; for (const v of data) s += ((v - 128) / 128) ** 2; setLevel(Math.min(1, Math.sqrt(s / data.length) * 5)); m.raf = requestAnimationFrame(tick); };
      mic.current = m; tick();
    } catch { return setProblem("I need microphone permission to listen. Allow it in your browser's address bar, or type below."); }
    const r = new Recognition();
    r.lang = "en-IN"; r.interimResults = true; r.maxAlternatives = 1; // en-IN returns Hinglish in Latin script
    let final = "";
    r.onspeechstart = () => setLocal("speech");
    r.onresult = (e: any) => { let t = ""; for (const x of e.results) { t += x[0].transcript; if (x.isFinal) final = t; } setHeard(t); };
    r.onerror = (e: any) => { if (e.error !== "aborted") setProblem(e.error === "no-speech" ? "I didn't hear anything. Try again?" : e.error === "not-allowed" ? "Microphone access is blocked. You can type below." : "Speech recognition stopped. Try again, or type below."); };
    r.onend = () => { if (rec.current !== r) return; rec.current = null; closeMic(); setLocal(null); if (final.trim()) void run(final.trim()); };
    rec.current = r; setLocal("listening"); r.start();
  }, [closeMic, run]);

  const close = useCallback(() => { closeMic(); speechSynthesis?.cancel(); set({ voice: false }); }, [closeMic, set]);
  const box = useRef<HTMLDivElement>(null);
  useDialog(box, close, "[data-mic]");
  useEffect(() => () => { closeMic(); window.speechSynthesis?.cancel(); }, [closeMic]);
  const state = local ?? orb, listening = local === "listening" || local === "speech";
  return (
    <motion.div ref={box} role="dialog" aria-modal="true" aria-label="Voice ordering" className="[&>*]:shrink-0 fixed inset-0 z-50 bg-bg overflow-y-auto flex flex-col items-center px-5 pb-8" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
      <div className="w-full flex justify-between items-center pt-4"><span className="w-11" /><GlideTabs label="Ordering mode" value="voice" options={[["text", "Text"], ["voice", "Voice"]]} onChange={(v) => v === "text" && close()} /><button className="size-11 grid place-items-center text-soft hover:text-ink" aria-label="Leave voice" onClick={close}><X size={22} /></button></div>
      <Orb state={state} level={level} size={Math.round(Math.min(320, innerWidth * 0.7, innerHeight * 0.4))} />
      <p className="text-soft mt-2" role="status">{problem ? "" : WORDS[state]}</p>
      <p className="font-display text-2xl sm:text-3xl font-medium text-center max-w-2xl mt-4 min-h-10 text-balance">{heard}</p>
      {!listening && reply && <p className="text-center text-soft max-w-xl mt-3">{reply.text.join(" ")}</p>}
      {problem && <p role="alert" className="text-amber text-center max-w-md mt-3">{problem}</p>}
      {panel && pending === "approval" && !listening && <div className="mt-6 w-full max-w-lg"><ConfirmationPanel {...(panel.props as unknown as Confirmation)} active /></div>}
      <div className="mt-auto pt-8 flex flex-col items-center gap-5 w-full max-w-md">
        <button data-mic className="size-16 rounded-full grid place-items-center" disabled={busy} style={{ background: listening ? "var(--red)" : "var(--ember)", color: "var(--on-action)" }} aria-label={listening ? "Stop listening" : "Start listening"} onClick={() => (listening ? rec.current?.stop() : void listen())}>{listening ? <MicOff size={24} /> : <Mic size={24} />}</button>
        <form className="w-full" onSubmit={(e) => { e.preventDefault(); if (typed.trim() && !busy) { void run(typed.trim()); setTyped(""); } }}><label htmlFor="voice-text" className="sr-only">Type instead</label><input id="voice-text" className="field text-center" placeholder="Or type: Bhai kuch spicy veg mangwa de" value={typed} onChange={(e) => setTyped(e.target.value)} /></form>
        <p className="text-xs text-soft text-center">Your browser turns speech into text, and may use its maker's servers to do it. A plain “yes” never places an order here.</p>
      </div>
    </motion.div>
  );
}
