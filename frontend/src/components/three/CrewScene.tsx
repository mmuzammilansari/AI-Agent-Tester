"use client";
// Two smaller scenes built from the same robots:
//  - CrewScene: the whole family on stepped architectural plinths (landing page "Meet the crew")
//  - PortraitScene: one robot on a plinth (sign-in page, new-test page target initialisation)
import { useThree } from "@react-three/fiber";
import { useEffect } from "react";
import type { AgentId, RobotState } from "@/lib/agents";
import { LabLights, ResponsiveFov } from "./ArenaScene";
import { getKit, PALETTE } from "./kit";
import { P, Robot } from "./Robot";

const CREW: AgentId[] = ["profiler", "planner", "generator", "executor", "supervisor", "judge", "adaptive", "reviewer", "reporter"];

export function CrewScene({
  still, lowPower, selected, onSelect,
}: { still: boolean; lowPower: boolean; selected: AgentId | null; onSelect: (id: AgentId) => void }) {
  const invalidate = useThree((s) => s.invalidate);
  useEffect(() => invalidate(), [selected, invalidate]);
  const k = getKit();
  return (
    <>
      <LabLights lowPower={lowPower} />
      <ResponsiveFov reference={2.2} />
      <fog attach="fog" args={[PALETTE.deep, 9, 20]} />
      <mesh geometry={k.geo.box} material={k.mat.floor} scale={[60, 0.1, 30]} position={[0, -0.05, -6]} receiveShadow />
      {CREW.map((id, i) => {
        const x = (i - 4) * 1.32;
        const step = 4 - Math.abs(i - 4);           // stepped, highest in the middle
        const h = 0.12 + step * 0.16;
        const z = -Math.abs(i - 4) * 0.35;
        return (
          <group key={id}>
            <P g="rbox" m={i === 4 ? "teal" : "metal"} s={[1.05, h, 1.05]} p={[x, h / 2, z]} />
            <P g="box" m={selected === id ? "amber" : "inlay"} s={[1.06, 0.02, 0.02]} p={[x, h, z + 0.53]} shadow={false} />
            <Robot
              kind={id}
              state={selected === id ? "communicating" : "idle"}
              goal={[x, h, z]}
              face={[x * 0.4, 8]}
              still={still}
              phase={i * 0.7}
              selected={selected === id}
              onSelect={onSelect}
              scale={0.92}
            />
          </group>
        );
      })}
    </>
  );
}

export function PortraitScene({
  kind, state, still, lowPower,
}: { kind: AgentId; state: RobotState; still: boolean; lowPower: boolean }) {
  const invalidate = useThree((s) => s.invalidate);
  useEffect(() => invalidate(), [state, invalidate]);
  return (
    <>
      <LabLights lowPower={lowPower} />
      <ResponsiveFov reference={1.2} />
      <P g="cyl8" m="teal" s={[1.1, 0.24, 1.1]} p={[0, 0.12, 0]} />
      <P g="cyl8" s={[1.0, 0.06, 1.0]} p={[0, 0.27, 0]} />
      <P g="ring" m={state === "failed" ? "amber" : "inlay"} s={[1.5, 1.5, 1]} p={[0, 0.01, 0]} r={[-Math.PI / 2, 0, 0]} shadow={false} />
      <Robot kind={kind} state={state} goal={[0, 0.3, 0]} spawn={[0, 0.3, 2.5]} face={[0.6, 6]} still={still} scale={1.1} />
    </>
  );
}
