// Floor plan of the Agent Arena, in scene units (pure numbers, no three.js), shared by
// the 3D scene and the 2D blueprint fallback so both always agree.
import type { AgentId } from "./agents";

export type V3 = [number, number, number];

export const RING: AgentId[] = ["profiler", "planner", "generator", "executor", "judge", "adaptive", "reviewer", "reporter"];
export const RADIUS = 4.5;
export const PLINTH = 0.14;

export const HOMES: Record<AgentId, V3> = (() => {
  const out = {} as Record<AgentId, V3>;
  RING.forEach((id, i) => {
    const a = ((200 - (i * 220) / (RING.length - 1)) * Math.PI) / 180;
    out[id] = [+(RADIUS * Math.cos(a)).toFixed(6), PLINTH, +(-RADIUS * Math.sin(a)).toFixed(6)];
  });
  out.supervisor = [0, 2.5, -6.6];
  out.target = [0, 0.32, 0];
  return out;
})();
