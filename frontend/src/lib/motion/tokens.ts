import { create } from "zustand";

/** Genie Motion: one timing scale and three springs. Components never hard-code a duration. */
const SECONDS = { tap: 0.1, micro: 0.18, component: 0.3, shared: 0.44, signature: 0.6 };
const SPRINGS = { snappy: { visualDuration: 0.2, bounce: 0.18 }, settle: { visualDuration: 0.34, bounce: 0.14 }, travel: { visualDuration: 0.5, bounce: 0.08 } };

/** Tuning used by the Motion Lab. Ordinary sessions keep the defaults. */
export const useTuning = create<{ speed: number; spring: number; calm: boolean; set: (p: { speed?: number; spring?: number; calm?: boolean }) => void }>((set) => ({
  speed: 1, spring: 1, calm: false, set: (p) => set(p) }));

export const ease = (kind: keyof typeof SECONDS, delay = 0) => {
  const { speed } = useTuning.getState();
  return { duration: SECONDS[kind] / speed, ease: [0.22, 1, 0.36, 1] as [number, number, number, number], delay: delay / speed };
};
export const spring = (kind: keyof typeof SPRINGS) => {
  const { speed, spring: k } = useTuning.getState(), s = SPRINGS[kind];
  return { type: "spring" as const, visualDuration: s.visualDuration / speed, bounce: Math.min(0.7, s.bounce * k) };
};
/** Staggers stop growing after six items, so a long list never keeps anyone waiting. */
export const stagger = (i: number) => Math.min(i, 6) * 0.035;

/** Holding is a safety gesture, so its length is fixed and the Lab cannot shorten it. */
export const HOLD_SECONDS = 1.2;
