"use client";
// "Meet the crew": the whole robot family, click one to read what that agent does.
import dynamic from "next/dynamic";
import type { AgentId } from "@/lib/agents";

const CrewCanvas = dynamic(() => import("../three/Canvases").then((m) => m.CrewCanvas), {
  ssr: false,
  loading: () => <div className="lab-grid h-full w-full" />,
});

export function Crew({ selected, onSelect, className = "h-80" }: { selected: AgentId | null; onSelect: (id: AgentId) => void; className?: string }) {
  return (
    <div className={`relative ${className}`}>
      <CrewCanvas selected={selected} onSelect={onSelect} fallback={<div className="lab-grid h-full w-full" />} className="h-full w-full" />
    </div>
  );
}
