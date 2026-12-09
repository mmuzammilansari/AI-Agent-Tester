"use client";
// Ready-to-use canvases. This module (and three.js with it) is only ever loaded in the
// browser, through next/dynamic in components/lab/*, so it never runs during SSR.
import type { ReactNode } from "react";
import type { AgentId, ArenaState, RobotState } from "@/lib/agents";
import { ArenaScene, type CameraCommand } from "./ArenaScene";
import { CrewScene, PortraitScene } from "./CrewScene";
import SceneCanvas from "./SceneCanvas";

export function ArenaCanvas(props: {
  arena: ArenaState;
  fallback: ReactNode;
  label: string;
  className?: string;
  selected?: AgentId | null;
  onSelect?: (id: AgentId) => void;
  labels?: boolean | "active";
  controls?: boolean;
  command?: CameraCommand;
  compact?: boolean;
}) {
  return (
    <SceneCanvas
      fallback={props.fallback}
      label={props.label}
      className={props.className}
      camera={{ position: props.compact ? [0, 10.5, 13.5] : [0, 7.6, 14.2], fov: props.compact ? 36 : 38, lookAt: props.controls === false ? [0, 0.6, -1.6] : undefined }}
    >
      {(o) => (
        <ArenaScene
          arena={props.arena}
          still={o.still}
          lowPower={o.lowPower}
          selected={props.selected}
          onSelect={props.onSelect}
          labels={props.labels}
          controls={props.controls}
          command={props.command}
        />
      )}
    </SceneCanvas>
  );
}

export function CrewCanvas(props: {
  selected: AgentId | null;
  onSelect: (id: AgentId) => void;
  fallback: ReactNode;
  className?: string;
}) {
  return (
    <SceneCanvas fallback={props.fallback} label="The robot crew, one robot per agent" className={props.className} camera={{ position: [0, 2.3, 6.6], fov: 40, lookAt: [0, 1.0, -0.6] }}>
      {(o) => <CrewScene still={o.still} lowPower={o.lowPower} selected={props.selected} onSelect={props.onSelect} />}
    </SceneCanvas>
  );
}

export function PortraitCanvas(props: { kind: AgentId; state: RobotState; fallback: ReactNode; label: string; className?: string }) {
  return (
    <SceneCanvas fallback={props.fallback} label={props.label} className={props.className} camera={{ position: [2.4, 2.8, 7.6], fov: 32, lookAt: [0, 1.25, 0] }}>
      {(o) => <PortraitScene kind={props.kind} state={props.state} still={o.still} lowPower={o.lowPower} />}
    </SceneCanvas>
  );
}
