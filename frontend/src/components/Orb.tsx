import { useEffect, useRef } from "react";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { blend, sculpt, token, type Rgb } from "../lib/clay";
import { useGenie, type OrbState } from "../lib/store";

/** How the clay behaves in each state. `turn` is rotation speed, `twist` how far the flutes lean, `depth` how deep they cut. */
const LOOK: Record<OrbState, { turn: number; twist: number; depth: number; tone: "--clay" | "--mint" | "--amber" | "--red"; dye: number }> = {
  idle: { turn: 0.07, twist: 0.7, depth: 0.55, tone: "--clay", dye: 0 },
  listening: { turn: 0.1, twist: 0.45, depth: 0.45, tone: "--clay", dye: 0 },
  speech: { turn: 0.16, twist: 0.5, depth: 0.7, tone: "--clay", dye: 0 },
  processing: { turn: 0.55, twist: 1.5, depth: 0.7, tone: "--clay", dye: 0 },
  search: { turn: 0.4, twist: 1.1, depth: 0.6, tone: "--clay", dye: 0 },
  tools: { turn: 0.75, twist: 1.9, depth: 0.8, tone: "--clay", dye: 0 },
  validate: { turn: 0.2, twist: 0.9, depth: 0.5, tone: "--clay", dye: 0 },
  speaking: { turn: 0.18, twist: 0.8, depth: 0.65, tone: "--clay", dye: 0 },
  confirm: { turn: 0.04, twist: 0.7, depth: 0.55, tone: "--amber", dye: 0.45 },
  success: { turn: 0.2, twist: 0.7, depth: 0.55, tone: "--mint", dye: 0.7 },
  error: { turn: 0.02, twist: 0.35, depth: 0.35, tone: "--red", dye: 0.55 },
};

const k2 = (dt: number, still: boolean) => (still ? 1 : 1 - Math.exp(-dt * 7));

export function Orb({ state, size, level = 0 }: { state: OrbState; size: number; level?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const live = useRef({ state, level });
  live.current = { state, level };
  const redraw = useRef<(() => void) | null>(null), calm = useReducedMotion(), theme = useGenie((x) => x.theme);
  useEffect(() => { redraw.current?.(); }, [state]); // without motion the orb still changes with the state, in one step

  useEffect(() => {
    const canvas = ref.current!, g = canvas.getContext("2d")!;
    const extra: Partial<Record<OrbState, number>> = {};
    let shown = true;
    const dpr = Math.min(2, devicePixelRatio || 1);
    canvas.width = canvas.height = size * dpr;
    const still = calm;
    const small = size < 80, paint = { clay: token("--clay"), hi: token("--clay-hi"), lo: token("--clay-lo"), cast: token("--cast"), "--clay": token("--clay"), "--mint": token("--mint"), "--amber": token("--amber"), "--red": token("--red") };
    const now = { ...LOOK.idle, level: 0, base: paint.clay as Rgb };
    let frame = 0, t = 1, last = performance.now(), turn = 0;

    const draw = (time: number) => {
      const dt = Math.min(0.05, (time - last) / 1000);
      last = time;
      const want = LOOK[live.current.state], k = still ? 1 : 1 - Math.exp(-dt * 4);
      for (const key of ["turn", "twist", "depth"] as const) now[key] += (want[key] - now[key]) * k;
      now.level += (live.current.level - now.level) * (still ? 1 : 1 - Math.exp(-dt * 14));
      now.base = blend(now.base, blend(paint.clay, paint[want.tone], want.dye), k);
      t += dt; turn += dt * now.turn;
      const c = (size * dpr) / 2, rgb = now.base.map(Math.round).join(",");
      const R = c * ((small ? 0.8 : 0.7) + 0.014 * Math.sin(t * 1.1) + now.level * 0.06);
      g.clearRect(0, 0, c * 2, c * 2);
      if (!small) { // it rests on the page: a soft cast shadow, never a glow
        g.save(); g.translate(c * 1.03, c + R * 0.98); g.scale(1, 0.15);
        const cast = g.createRadialGradient(0, 0, 0, 0, 0, R * 0.95), shade = paint.cast.join(",");
        cast.addColorStop(0, `rgba(${shade},.34)`); cast.addColorStop(0.55, `rgba(${shade},.14)`); cast.addColorStop(1, `rgba(${shade},0)`);
        g.fillStyle = cast; g.beginPath(); g.arc(0, 0, R * 0.95, 0, 7); g.fill(); g.restore();
      }
      const dyed = LOOK[live.current.state].dye * 0.5;
      sculpt(g, c, R, { base: now.base, light: blend(paint.hi, now.base, dyed * 0.6), deep: blend(paint.lo, blend(now.base, [20, 20, 18], 0.6), dyed), turn, twist: now.twist, depth: now.depth, wobble: small ? 0.6 : 1, level: now.level, time: t, flutes: small ? 7 : 11 });
      // One overlay per state, faded in and out, so an interrupted state never jumps.
      for (const k of ["processing", "search", "tools", "validate", "speaking", "success"] as OrbState[]) extra[k] = (extra[k] ?? 0) + ((k === live.current.state ? 1 : 0) - (extra[k] ?? 0)) * k2(dt, still);
      const T = time / 1000, line = Math.max(1, R * 0.02), ink = (a: number) => `rgba(${rgb},${a})`, on = (k: OrbState) => (extra[k] ?? 0) > 0.02 ? extra[k]! : 0;
      g.lineWidth = line; g.lineCap = "round";
      if (on("processing")) for (let i = 0; i < 2; i++) { g.strokeStyle = ink(0.7 * on("processing")); g.beginPath(); g.ellipse(c, c, R * 1.22, R * 0.42, T * 0.5 + i * 1.57, T * 2.6, T * 2.6 + 1.5); g.stroke(); }
      if (on("search")) for (let i = 0; i < 3; i++) { const p = (T * 0.8 + i / 3) % 1, a = T * 1.1; g.strokeStyle = ink((1 - p) * 0.8 * on("search")); g.beginPath(); g.arc(c, c, R * (1.04 + p * 0.4), a - 0.7, a + 0.7); g.stroke(); }
      if (on("tools")) for (let i = 0; i < 4; i++) { const a = T * 2.2 + (i * Math.PI) / 2; g.fillStyle = ink(on("tools")); g.beginPath(); g.arc(c + Math.cos(a) * R * 1.24, c + Math.sin(a) * R * 1.24, line * 2.2, 0, 7); g.fill(); }
      if (on("validate")) { const y = c + Math.sin(T * 3) * R * 0.85, w = Math.sqrt(Math.max(0, R * R - (y - c) ** 2)); g.strokeStyle = `rgba(${paint.hi.join(",")},${0.95 * on("validate")})`; g.beginPath(); g.moveTo(c - w, y); g.lineTo(c + w, y); g.stroke(); }
      if (on("speaking")) { g.strokeStyle = ink(0.85 * on("speaking")); g.beginPath(); for (let i = 0; i <= 80; i++) { const a = (i / 80) * Math.PI * 2, r = R * (1.18 + 0.05 * Math.sin(a * 8 + T * 9) * Math.sin(T * 5 + a)); g[i ? "lineTo" : "moveTo"](c + Math.cos(a) * r, c + Math.sin(a) * r); } g.stroke(); }
      if (on("success")) { const p = (T * 0.7) % 1; g.strokeStyle = ink((1 - p) * on("success")); g.beginPath(); g.arc(c, c, R * (1 + p * 0.5), 0, 7); g.stroke(); }
      if (!still && !document.hidden && shown) frame = requestAnimationFrame(draw);
    };
    const wake = () => { if (!document.hidden && shown && !still) { cancelAnimationFrame(frame); last = performance.now(); frame = requestAnimationFrame(draw); } };
    draw(last + 16); // paints at once, then schedules itself unless motion is reduced
    const seen = new IntersectionObserver(([e]) => { const was = shown; shown = e.isIntersecting; if (shown && !was) wake(); });
    seen.observe(canvas);
    if (still) redraw.current = () => draw(performance.now());
    document.addEventListener("visibilitychange", wake);
    return () => { seen.disconnect(); redraw.current = null; cancelAnimationFrame(frame); document.removeEventListener("visibilitychange", wake); };
  }, [size, calm, theme]);

  return <canvas data-orb ref={ref} style={{ width: size, height: size }} role="img" aria-label={`Genie is ${state === "tools" ? "using tools" : state === "search" ? "searching menus" : state === "validate" ? "checking your rules" : state === "success" ? "done, order placed" : state === "confirm" ? "waiting for your approval" : state}`} />;
}
