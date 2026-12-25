import { useEffect, useRef } from "react";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { blend, sculpt, token, type Rgb } from "../lib/clay";
import { useGenie, type OrbState } from "../lib/store";

interface Look { turn: number; twist: number; depth: number; squash: number; slump: number; knead: number; facet: number; glaze: number; coat: Coat; beat: number }
type Coat = "--glaze-cream" | "--glaze-olive" | "--glaze-honey" | "--glaze-oxblood";
const REST: Look = { turn: 0.07, twist: 0.7, depth: 0.55, squash: 1, slump: 0, knead: 0, facet: 0, glaze: 0, coat: "--glaze-cream", beat: 1 };
/** How the clay behaves while each thing is really happening. Nothing here decides when: the store does, from server events. */
const LOOK: Record<OrbState, Look> = {
  idle: REST,
  typing: { ...REST, turn: 0.03, twist: 0.35, depth: 0.45, squash: 0.95 },                               // leans in to read
  listening: { ...REST, turn: 0.02, twist: 0.1, depth: 0.38, squash: 0.87, beat: 0.6 },                  // opens like a bowl
  speech: { ...REST, turn: 0.05, twist: 0.1, depth: 0.65, squash: 0.9 },                                 // rings with the voice
  processing: { ...REST, turn: 0.35, twist: 1.5, depth: 0.6, knead: 1 },                                 // kneads the words
  search: { ...REST, turn: 1.5, twist: 0.25, depth: 0.7, squash: 1.04 },                                 // spins like a wheel
  optimize: { ...REST, turn: 0.5, twist: 2, depth: 0.85, facet: 1, squash: 1.05 },                       // cut finer and finer
  tools: { ...REST, turn: 0.5, twist: 1, depth: 0.7, squash: 0.94 },                                     // pressing into shape
  validate: { ...REST, turn: 0.1, twist: 0.5, depth: 0.35, glaze: 0.55 },                                // glaze runs over it
  speaking: { ...REST, turn: 0.14, twist: 0.8, depth: 0.6 },
  confirm: { ...REST, turn: 0, twist: 0.4, depth: 0.42, glaze: 1, coat: "--glaze-honey", beat: 2.4 },          // finished, still, waiting
  success: { ...REST, turn: 0.25, twist: 0.7, depth: 0.5, glaze: 1, coat: "--glaze-olive", squash: 1.03 },
  unmet: { ...REST, turn: 0.02, twist: -0.5, depth: 0.45, squash: 0.92, slump: 0.4, glaze: 0.4, coat: "--glaze-cream" },
  error: { ...REST, turn: 0, twist: 0.15, depth: 0.3, squash: 0.78, slump: 1, glaze: 0.75, coat: "--glaze-oxblood", beat: 0.4 },
};
const SAYS: Record<OrbState, string> = { idle: "ready", typing: "reading as you type", listening: "listening", speech: "hearing you", processing: "understanding you", search: "searching menus",
  optimize: "comparing meals", tools: "updating your cart", validate: "checking your rules", speaking: "speaking", confirm: "waiting for your approval", success: "done, order placed", unmet: "unable to meet every limit", error: "unable to finish that" };
const KEYS = ["turn", "twist", "depth", "squash", "slump", "knead", "facet", "beat"] as const;

/** Real steps can finish in 40 ms, too fast to see. Each one that happened is shown for at least this long, in order; the
 *  reply itself never waits for it. */
const DWELL = 260;

export function Orb({ state, size, level = 0 }: { state: OrbState; size: number; level?: number }) {
  const ref = useRef<HTMLCanvasElement>(null), queue = useRef<OrbState[]>([state]);
  const live = useRef({ level });
  live.current.level = level;
  const redraw = useRef<(() => void) | null>(null), calm = useReducedMotion(), theme = useGenie((x) => x.theme);
  useEffect(() => {
    const q = queue.current;
    if (q.at(-1) !== state) { q.push(state); if (q.length > 7) q.splice(1, q.length - 7); }
    redraw.current?.(); // without motion the Genie still changes with the state, in one step
  }, [state]);

  useEffect(() => {
    const canvas = ref.current!, g = canvas.getContext("2d")!, still = calm, small = size < 80;
    const dpr = Math.min(2, devicePixelRatio || 1);
    canvas.width = canvas.height = size * dpr;
    const paint = Object.fromEntries(["--clay", "--clay-hi", "--clay-lo", "--cast", "--glaze-cream", "--glaze-olive", "--glaze-honey", "--glaze-oxblood"].map((k) => [k, token(k)])) as Record<string, Rgb>;
    const now = { ...REST, level: 0, tint: paint["--glaze-cream"], gx: 0, gy: 0, hop: 0 };
    let frame = 0, t = 1, last = performance.now(), turn = 0, shown = true, since = last, sung = 0, bloom = 9;
    const look = { x: 0, y: 0 };
    const watch = (e: PointerEvent) => { const r = canvas.getBoundingClientRect(); look.x = Math.max(-1, Math.min(1, (e.clientX - r.x - r.width / 2) / 700)); look.y = Math.max(-1, Math.min(1, (e.clientY - r.y - r.height / 2) / 500)); };

    const draw = (time: number) => {
      const dt = Math.min(0.05, (time - last) / 1000), q = queue.current, was = q[0];
      last = time;
      if (still) q.splice(0, q.length - 1);
      else if (q.length > 1 && time - since > DWELL) { q.shift(); since = time; }
      const mood = q[0], want = LOOK[mood], ease = (rate: number) => (still ? 1 : 1 - Math.exp(-dt * rate));
      if (mood !== was && mood === "success") bloom = 0;
      bloom += dt;
      for (const k of KEYS) now[k] += (want[k] - now[k]) * ease(k === "slump" || k === "squash" ? 5 : 7);
      // Checking runs the glaze down and up for as long as the check lasts; every other state settles at its own level.
      const coat = mood === "validate" && !still ? 0.5 + 0.42 * Math.sin(t * 5) : want.glaze;
      now.glaze += (coat - now.glaze) * ease(mood === "validate" ? 12 : 5);
      if (now.glaze < 0.004) now.glaze = 0;
      if (want.glaze) now.tint = blend(now.tint, paint[want.coat], now.glaze < 0.05 ? 1 : ease(8));
      const stroke = useGenie.getState().stroke, tap = mood === "typing" ? Math.max(0, 1 - (time - stroke) / 260) * 0.55 : 0;
      now.level += (Math.max(live.current.level, tap) - now.level) * ease(14);
      // It looks at the words being typed, otherwise a little towards the pointer.
      const reading = mood === "typing" ? document.activeElement?.getBoundingClientRect() : null, box = reading && canvas.getBoundingClientRect();
      const to = box ? { x: Math.sign(reading!.x + reading!.width / 2 - box.x - box.width / 2) * 0.5, y: Math.sign(reading!.y - box.y - box.height / 2) * 0.35 } : small ? { x: 0, y: 0 } : { x: look.x * 0.45, y: look.y * 0.2 };
      now.gx += (to.x - now.gx) * ease(3); now.gy += (to.y - now.gy) * ease(3);
      t += dt; turn += dt * now.turn; sung += dt * now.beat;
      const c = (size * dpr) / 2, breath = Math.sin(sung * 1.1) * (mood === "confirm" ? 0.02 : 0.012), jump = still ? 0 : Math.exp(-bloom * 5) * Math.sin(bloom * 14) * 0.12;
      const R = c * ((small ? 0.78 : 0.69) + breath + now.level * 0.05 + jump * 0.3), squash = now.squash + breath * 0.6 + jump;
      g.clearRect(0, 0, c * 2, c * 2);
      if (!small) { // it rests on the page: a soft cast shadow, never a glow
        const wide = R * (0.95 + (1 - squash) * 0.5 + now.slump * 0.25), shade = paint["--cast"].join(",");
        g.save(); g.translate(c * 1.03, c + R * 0.98); g.scale(1, 0.15);
        const cast = g.createRadialGradient(0, 0, 0, 0, 0, wide);
        cast.addColorStop(0, `rgba(${shade},.36)`); cast.addColorStop(0.55, `rgba(${shade},.15)`); cast.addColorStop(1, `rgba(${shade},0)`);
        g.fillStyle = cast; g.beginPath(); g.arc(0, 0, wide, 0, 7); g.fill(); g.restore();
      }
      sculpt(g, c, R, { base: paint["--clay"], light: paint["--clay-hi"], deep: paint["--clay-lo"], coat: now.tint, turn, twist: now.twist, depth: now.depth, wobble: small ? 0.6 : 1, level: now.level, time: t, flutes: small ? 7 : 11,
        squash, slump: now.slump, knead: now.knead, facet: now.facet, glaze: now.glaze, gx: now.gx, gy: now.gy });
      if (!still && !document.hidden && shown) frame = requestAnimationFrame(draw);
    };
    const wake = () => { if (!document.hidden && shown && !still) { cancelAnimationFrame(frame); last = performance.now(); frame = requestAnimationFrame(draw); } };
    draw(last + 16); // paints at once, then schedules itself unless motion is reduced
    const seen = new IntersectionObserver(([e]) => { const was = shown; shown = e.isIntersecting; if (shown && !was) wake(); });
    seen.observe(canvas);
    if (still) redraw.current = () => draw(performance.now());
    if (!small && !still && matchMedia("(hover: hover)").matches) addEventListener("pointermove", watch, { passive: true });
    document.addEventListener("visibilitychange", wake);
    return () => { seen.disconnect(); redraw.current = null; cancelAnimationFrame(frame); removeEventListener("pointermove", watch); document.removeEventListener("visibilitychange", wake); };
  }, [size, calm, theme]);

  return <canvas data-orb data-state={state} ref={ref} style={{ width: size, height: size }} role="img" aria-label={`Genie is ${SAYS[state]}`} />;
}
