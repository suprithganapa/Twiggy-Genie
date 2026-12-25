import { useReducedMotion as useSystemPreference } from "framer-motion";
import { useSyncExternalStore } from "react";
import { useTuning } from "../lib/motion/tokens";

/** True when the system asks for less motion, or the Motion Lab is simulating it. */
export const useReducedMotion = () => { const lab = useTuning((s) => s.calm); return !!useSystemPreference() || lab; };

const fine = matchMedia("(hover: hover) and (pointer: fine)");
export const useFinePointer = () => useSyncExternalStore((f) => { fine.addEventListener("change", f); return () => fine.removeEventListener("change", f); }, () => fine.matches);
