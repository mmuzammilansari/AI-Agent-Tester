"use client";
// Drives the clearly labelled demonstration on the landing page: it steps through the real
// stage order on a timer. It never produces scores or verdicts.
import { useReducedMotion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { arenaState, STAGE_ORDER, type ArenaState } from "./agents";

export function useDemoArena(stepMs = 2800): { arena: ArenaState; stage: string } {
  const reduced = useReducedMotion();
  const [i, setI] = useState(4);   // start on "executor": the most legible moment
  useEffect(() => {
    if (reduced) return;
    const t = setInterval(() => setI((x) => (x + 1) % STAGE_ORDER.length), stepMs);
    return () => clearInterval(t);
  }, [reduced, stepMs]);
  const stage = STAGE_ORDER[i];
  const arena = useMemo(() => arenaState({ stage, status: "DEMO", stepsDone: STAGE_ORDER.slice(0, i) }), [stage, i]);
  return { stage, arena };
}
