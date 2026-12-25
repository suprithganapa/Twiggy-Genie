import { AnimatePresence, LayoutGroup, motion, MotionConfig } from "framer-motion";
import { lazy, Suspense, useEffect } from "react";
import { CartFlights, CartPanel, CartSheet } from "./components/CartPanel";
import { Stage, Wave } from "./components/Genie";
import { Onboarding } from "./components/Onboarding";
import { MobileBar, Rail } from "./components/Rail";
import { Ribbon } from "./components/Ribbon";
import { Voice } from "./components/Voice";
import { useReducedMotion } from "./hooks/useReducedMotion";
import { useTuning } from "./lib/motion/tokens";
import { useGenie } from "./lib/store";

const Explore = lazy(() => import("./components/Explore"));
const Together = lazy(() => import("./components/Together"));
const Mission = lazy(() => import("./components/Mission"));
const Orders = lazy(() => import("./components/Orders"));
const Lab = lazy(() => import("./components/Lab"));
const Profile = lazy(() => import("./components/Profile"));

export function App() {
  const { me, view, boot, messages, voice, onboarding, cart, order } = useGenie(), calm = useReducedMotion();
  useTuning(); // the Motion Lab's settings re-render everything below
  useEffect(() => { void boot(); }, [boot]);
  if (me === undefined) return <div className="h-full grid place-items-center text-soft">Lighting the coals</div>;

  const joining = view === "together" && location.hash.length > 1; // an invited friend needs no account
  const shown = me || joining || view === "lab" ? view : "genie", fresh = shown === "genie" && !messages.length, filled = !!cart?.items.length;
  const showCart = !!me && (shown === "genie" || shown === "orders") && (filled || (!!order && shown === "genie" && !fresh));
  const showRibbon = !!me && (shown === "explore" || (shown === "genie" && (!fresh || filled)));
  return (
    <MotionConfig reducedMotion={calm ? "always" : "user"}><LayoutGroup>
      <div className="h-full flex">
        {me && <Rail />}
        <main className={`flex-1 min-w-0 flex flex-col ${me ? "pb-14 lg:pb-0" : ""}`}>
          {showRibbon && <Ribbon />}
          <motion.div layoutScroll className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden relative" id="scroll">
            <Suspense fallback={<div className="p-8 space-y-3" aria-label="Loading"><div className="skeleton h-8 w-60" /><div className="skeleton h-40" /></div>}>
              {shown === "genie" && <Stage />}{shown === "explore" && <Explore />}{shown === "together" && <Together />}{shown === "orders" && <Orders />}
              {shown === "mission" && <Mission />}{shown === "profile" && <Profile />}{shown === "lab" && <Lab />}
            </Suspense>
          </motion.div>
        </main>
        <AnimatePresence initial={false}>{showCart && <CartPanel key="cart" />}</AnimatePresence>
        {me && <><MobileBar /><CartSheet /><CartFlights /></>}
        <Wave />
      </div>
      <AnimatePresence>{onboarding !== null && !me && <Onboarding key="rules" />}{voice && <Voice key="voice" />}</AnimatePresence>
    </LayoutGroup></MotionConfig>
  );
}
