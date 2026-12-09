"use client";
// A single robot on a plinth, lazy-loaded. Falls back to a still blueprint card.
import dynamic from "next/dynamic";
import { AGENT_BY_ID, type AgentId, type RobotState } from "@/lib/agents";

const PortraitCanvas = dynamic(() => import("../three/Canvases").then((m) => m.PortraitCanvas), {
  ssr: false,
  loading: () => <div className="lab-grid h-full w-full" />,
});

export function Portrait({ kind, state, className = "h-72" }: { kind: AgentId; state: RobotState; className?: string }) {
  const name = AGENT_BY_ID[kind].name;
  const fallback = (
    <div className="lab-grid grid h-full w-full place-items-center">
      <div className="text-center">
        <div className="mx-auto h-16 w-16 rotate-45 border border-line-strong bg-lab-raised" aria-hidden />
        <p className="eyebrow mt-6 text-mist">{name} · {state}</p>
      </div>
    </div>
  );
  return (
    <div className={`relative ${className}`}>
      <PortraitCanvas kind={kind} state={state} fallback={fallback} label={`${name} robot, ${state}`} className="h-full w-full" />
    </div>
  );
}
