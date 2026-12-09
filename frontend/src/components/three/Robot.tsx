"use client";
// The robot crew, built procedurally from a few shared shapes (see kit.ts): ivory ceramic
// shells, deep-teal mechanics, mint details and one amber/red status light each.
// Every robot has its own silhouette and role equipment, and one animation system that
// reads its `state` (idle, thinking, scanning, executing, failed, ...).
import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef, type ReactNode, type RefObject } from "react";
import * as THREE from "three";
import type { AgentId, RobotState } from "@/lib/agents";
import { getKit, indicatorColor, PALETTE, type GeoName, type MatName } from "./kit";

type V3 = [number, number, number];

interface PartProps {
  g: GeoName;
  m?: MatName;
  mat?: THREE.Material;
  s?: V3 | number;
  p?: V3;
  r?: V3;
  shadow?: boolean;
}

/** One mesh made from the shared kit. */
export function P({ g, m = "ceramic", mat, s = 1, p = [0, 0, 0], r = [0, 0, 0], shadow = true }: PartProps) {
  const k = getKit();
  return (
    <mesh
      geometry={k.geo[g]}
      material={mat ?? k.mat[m]}
      scale={typeof s === "number" ? [s, s, s] : s}
      position={p}
      rotation={r}
      castShadow={shadow}
      receiveShadow
    />
  );
}

interface Rig {
  body: RefObject<THREE.Group | null>;
  head: RefObject<THREE.Group | null>;
  armL: RefObject<THREE.Group | null>;
  armR: RefObject<THREE.Group | null>;
  spin: RefObject<THREE.Group | null>;
  fx: RefObject<THREE.Group | null>;
  ind: THREE.MeshStandardMaterial;
}

export interface RobotProps {
  kind: AgentId;
  state: RobotState;
  goal: V3;
  spawn?: V3;
  face?: [number, number];
  still?: boolean;
  selected?: boolean;
  scale?: number;
  phase?: number;
  onSelect?: (id: AgentId) => void;
}

const HOVERS: AgentId[] = ["supervisor", "target"];

export function Robot({ kind, state, goal, spawn, face, still, selected, scale = 1, phase = 0, onSelect }: RobotProps) {
  const root = useRef<THREE.Group>(null);
  const rig: Rig = {
    body: useRef<THREE.Group>(null),
    head: useRef<THREE.Group>(null),
    armL: useRef<THREE.Group>(null),
    armR: useRef<THREE.Group>(null),
    spin: useRef<THREE.Group>(null),
    fx: useRef<THREE.Group>(null),
    ind: useMemo(
      () => new THREE.MeshStandardMaterial({ color: PALETTE.mint, emissive: PALETTE.mint, emissiveIntensity: 1, roughness: 0.3 }),
      [],
    ),
  };
  const ind = rig.ind;
  useEffect(() => () => ind.dispose(), [ind]);

  const pos = useRef(new THREE.Vector3(...(state === "absent" || state === "walking" ? (spawn ?? goal) : goal)));
  const goalV = useMemo(() => new THREE.Vector3(...goal), [goal]);
  const hidden = useMemo(() => new THREE.Vector3(...(spawn ?? goal)).setY(-3), [spawn, goal]);

  useFrame((st, dt) => {
    const g = root.current;
    if (!g) return;
    const t = still ? 1.2 + phase : st.clock.elapsedTime + phase;
    const want = state === "absent" ? hidden : goalV;
    if (still) pos.current.copy(want);
    else pos.current.lerp(want, 1 - Math.exp(-Math.min(dt, 0.05) * 1.4));
    const moving = !still && pos.current.distanceTo(want) > 0.06;
    g.position.copy(pos.current);
    g.visible = !(state === "absent" && pos.current.y < -2.5);

    if (face) {
      const yaw = Math.atan2(face[0] - pos.current.x, face[1] - pos.current.z);
      let d = yaw - g.rotation.y;
      d = Math.atan2(Math.sin(d), Math.cos(d));
      g.rotation.y += still ? d : d * (1 - Math.exp(-Math.min(dt, 0.05) * 4));
    }

    let bob = 0, tiltX = 0, tiltZ = 0, hx = 0, hy = 0, hz = 0, arm = 0, spin = 0.35, glow = 1;
    const s1 = Math.sin(t * 1.4);
    switch (state) {
      case "idle": bob = s1 * 0.025; hy = Math.sin(t * 0.45) * 0.2; glow = 0.55; break;
      case "walking": glow = 0.8; break;
      case "thinking": bob = s1 * 0.02; hz = 0.16; hx = -0.08 + Math.sin(t * 0.8) * 0.05; glow = 0.5 + 0.5 * Math.abs(Math.sin(t * 2.2)); spin = 1.2; break;
      case "scanning": hy = Math.sin(t * 1.8) * 0.55; hx = 0.08; glow = 1.4; spin = 2; break;
      case "communicating": bob = Math.abs(Math.sin(t * 3)) * 0.04; glow = Math.sin(t * 9) > 0 ? 1.6 : 0.4; spin = 1.6; hy = Math.sin(t * 1.1) * 0.12; break;
      case "executing": bob = Math.abs(Math.sin(t * 5)) * 0.05; arm = Math.sin(t * 5) * 0.7; glow = 1.4; spin = 2.6; break;
      case "reviewing": hy = Math.sin(t * 1.1) * 0.42; tiltX = 0.1; hx = 0.15; glow = 1; spin = 0.9; break;
      case "warning": tiltX = 0.12 + Math.sin(t * 14) * 0.015; glow = Math.sin(t * 7) > 0 ? 2 : 0.3; arm = -0.9 + Math.sin(t * 4) * 0.3; spin = 3; break;
      case "completed": bob = s1 * 0.02; glow = 1.1; spin = 0.5; break;
      case "failed": tiltX = 0.32; tiltZ = 0.12; hx = 0.45; glow = 0.9; spin = 0; break;
      default: break;
    }
    if (moving) {
      bob += Math.abs(Math.sin(t * 7)) * 0.06;
      arm = Math.sin(t * 7) * 0.5;
    }
    if (HOVERS.includes(kind) && state !== "failed") bob += 0.08 + Math.sin(t * 1.1) * 0.05;

    const ease = still ? 1 : 1 - Math.exp(-Math.min(dt, 0.05) * 6);
    const b = rig.body.current;
    if (b) {
      b.position.y = bob;
      b.rotation.x += (tiltX - b.rotation.x) * ease;
      b.rotation.z += (tiltZ - b.rotation.z) * ease;
    }
    const h = rig.head.current;
    if (h) {
      h.rotation.x += (hx - h.rotation.x) * ease;
      h.rotation.y += (hy - h.rotation.y) * ease;
      h.rotation.z += (hz - h.rotation.z) * ease;
    }
    if (rig.armL.current) rig.armL.current.rotation.x = arm;
    if (rig.armR.current) rig.armR.current.rotation.x = -arm;
    if (rig.spin.current && !still) rig.spin.current.rotation.y += Math.min(dt, 0.05) * spin;
    if (rig.fx.current) {
      rig.fx.current.visible = state === "scanning";
      rig.fx.current.rotation.z = Math.sin(t * 2.4) * 0.25;
    }
    ind.color.set(indicatorColor(state));
    ind.emissive.set(indicatorColor(state));
    ind.emissiveIntensity = glow;
  });

  return (
    <group
      ref={root}
      scale={scale}
      onClick={onSelect ? (e) => { e.stopPropagation(); onSelect(kind); } : undefined}
      onPointerOver={onSelect ? (e) => { e.stopPropagation(); document.body.style.cursor = "pointer"; } : undefined}
      onPointerOut={onSelect ? () => { document.body.style.cursor = ""; } : undefined}
    >
      {selected && <P g="ring" m="amber" s={[0.85, 0.85, 1]} p={[0, 0.02, 0]} r={[-Math.PI / 2, 0, 0]} shadow={false} />}
      <group ref={rig.body}>{BODIES[kind](rig)}</group>
    </group>
  );
}

/* --------------------------------------------------------------------------- bodies */

const BODIES: Record<AgentId, (r: Rig) => ReactNode> = {
  // Tall hovering column with a wide visor disc and an orbiting halo: the one who directs.
  supervisor: (r) => (
    <>
      <P g="torus" m="metal" s={[0.42, 0.42, 1.6]} p={[0, 0.16, 0]} r={[Math.PI / 2, 0, 0]} />
      <P g="cyl" m="mint" s={[0.26, 0.04, 0.26]} p={[0, 0.12, 0]} />
      <P g="capsule" s={[0.27, 0.36, 0.27]} p={[0, 0.86, 0]} />
      <P g="box" m="metal" s={[0.04, 0.5, 0.26]} p={[0.3, 0.9, 0]} />
      <P g="box" m="metal" s={[0.04, 0.5, 0.26]} p={[-0.3, 0.9, 0]} />
      <P g="cyl" m="metal" s={[0.28, 0.08, 0.28]} p={[0, 1.42, 0]} />
      <group ref={r.head} position={[0, 1.6, 0]}>
        <P g="cyl" s={[0.44, 0.16, 0.44]} />
        <P g="cyl" m="glass" s={[0.45, 0.06, 0.45]} />
        <P g="sphere" mat={r.ind} s={0.055} p={[0, 0, 0.44]} shadow={false} />
      </group>
      <group ref={r.spin} position={[0, 1.95, 0]}>
        <P g="torus" m="teal" s={[0.5, 0.5, 1.4]} r={[Math.PI / 2, 0, 0]} />
        <P g="sphere" mat={r.ind} s={0.05} p={[0.5, 0, 0]} shadow={false} />
      </group>
    </>
  ),

  // Single-wheel scout with a big scanner lens and a sweeping scan cone.
  profiler: (r) => (
    <>
      <P g="cyl" m="metal" s={[0.26, 0.14, 0.26]} p={[0, 0.26, 0]} r={[0, 0, Math.PI / 2]} />
      <P g="rbox" m="teal" s={[0.36, 0.26, 0.16]} p={[0, 0.5, 0]} />
      <P g="sphere" s={[0.36, 0.42, 0.36]} p={[0, 0.95, 0]} />
      <P g="cyl" m="metal" s={[0.05, 0.24, 0.05]} p={[0, 1.42, 0]} />
      <group ref={r.head} position={[0, 1.62, 0]}>
        <P g="rbox" s={[0.46, 0.3, 0.34]} />
        <P g="cyl" m="glass" s={[0.13, 0.16, 0.13]} p={[0, 0, 0.22]} r={[Math.PI / 2, 0, 0]} />
        <P g="torus" m="mint" s={[0.14, 0.14, 0.6]} p={[0, 0, 0.3]} />
        <P g="sphere" mat={r.ind} s={0.05} p={[0, 0, 0.31]} shadow={false} />
        <group ref={r.fx} position={[0, 0, 0.32]}>
          <P g="cone" m="scan" s={[0.9, 2.2, 0.9]} p={[0, 0, 1.1]} r={[-Math.PI / 2, 0, 0]} shadow={false} />
        </group>
      </group>
    </>
  ),

  // Boxy draughtsman holding a drafting board with the plan on it.
  planner: (r) => (
    <>
      <P g="cyl" m="metal" s={[0.07, 0.5, 0.07]} p={[0.16, 0.25, 0]} />
      <P g="cyl" m="metal" s={[0.07, 0.5, 0.07]} p={[-0.16, 0.25, 0]} />
      <P g="rbox" m="teal" s={[0.2, 0.08, 0.28]} p={[0.16, 0.04, 0.04]} />
      <P g="rbox" m="teal" s={[0.2, 0.08, 0.28]} p={[-0.16, 0.04, 0.04]} />
      <P g="rbox" s={[0.62, 0.7, 0.42]} p={[0, 0.88, 0]} />
      <P g="sphere" mat={r.ind} s={0.05} p={[0, 1.02, 0.22]} shadow={false} />
      <group ref={r.head} position={[0, 1.42, 0]}>
        <P g="rbox" s={[0.42, 0.3, 0.32]} />
        <P g="box" m="glass" s={[0.32, 0.08, 0.02]} p={[0, 0.02, 0.165]} />
        <P g="cyl" m="metal" s={[0.012, 0.3, 0.012]} p={[0.13, 0.28, 0]} />
        <P g="cyl" m="metal" s={[0.012, 0.3, 0.012]} p={[-0.13, 0.28, 0]} />
        <P g="sphere" m="mint" s={0.035} p={[0.13, 0.44, 0]} />
        <P g="sphere" m="mint" s={0.035} p={[-0.13, 0.44, 0]} />
      </group>
      <group ref={r.armL} position={[0, 1.0, 0.3]}>
        <group rotation={[-0.65, 0, 0]}>
          <P g="box" m="teal" s={[0.72, 0.5, 0.03]} p={[0, 0, 0.1]} />
          <P g="box" m="mint" s={[0.5, 0.02, 0.01]} p={[0, 0.12, 0.12]} shadow={false} />
          <P g="box" m="mint" s={[0.36, 0.02, 0.01]} p={[-0.07, 0.02, 0.12]} shadow={false} />
          <P g="box" m="mint" s={[0.44, 0.02, 0.01]} p={[-0.03, -0.08, 0.12]} shadow={false} />
        </group>
      </group>
    </>
  ),

  // Squat fabricator with an intake hopper and a front dispensing chute.
  generator: (r) => (
    <>
      <P g="cyl8" m="metal" s={[0.5, 0.26, 0.5]} p={[0, 0.13, 0]} />
      <P g="rbox" s={[0.92, 0.7, 0.72]} p={[0, 0.66, 0]} />
      <P g="box" m="glass" s={[0.34, 0.14, 0.3]} p={[0, 0.5, 0.26]} />
      <P g="box" m="amber" s={[0.12, 0.08, 0.06]} p={[0, 0.5, 0.42]} shadow={false} />
      <group ref={r.head} position={[0, 0.84, 0.36]}>
        <P g="sphere" m="glass" s={0.07} p={[0.16, 0, 0]} />
        <P g="sphere" m="glass" s={0.07} p={[-0.16, 0, 0]} />
      </group>
      <group ref={r.spin} position={[0, 1.18, 0]}>
        <P g="frustum" m="teal" s={[0.38, 0.34, 0.38]} />
        <P g="torus" m="mint" s={[0.38, 0.38, 0.8]} p={[0, 0.17, 0]} r={[Math.PI / 2, 0, 0]} />
      </group>
      <P g="sphere" mat={r.ind} s={0.06} p={[0.36, 1.06, 0.3]} shadow={false} />
      <group ref={r.armL} position={[0.5, 0.75, 0]}>
        <P g="rbox" m="teal" s={[0.12, 0.34, 0.16]} p={[0.04, -0.12, 0]} />
      </group>
      <group ref={r.armR} position={[-0.5, 0.75, 0]}>
        <P g="rbox" m="teal" s={[0.12, 0.34, 0.16]} p={[-0.04, -0.12, 0]} />
      </group>
    </>
  ),

  // Tracked courier with one long manipulator arm carrying a question packet.
  executor: (r) => (
    <>
      <P g="rbox" m="metal" s={[0.2, 0.22, 0.72]} p={[0.28, 0.11, 0]} />
      <P g="rbox" m="metal" s={[0.2, 0.22, 0.72]} p={[-0.28, 0.11, 0]} />
      <P g="box" m="teal" s={[0.48, 0.12, 0.5]} p={[0, 0.28, 0]} />
      <P g="rbox" s={[0.5, 0.58, 0.42]} p={[0, 0.66, 0]} />
      <group ref={r.head} position={[0, 1.12, 0]}>
        <P g="sphere" s={0.21} />
        <P g="cyl" m="glass" s={[0.215, 0.07, 0.215]} />
        <P g="sphere" mat={r.ind} s={0.045} p={[0, 0.21, 0]} shadow={false} />
      </group>
      <group ref={r.armR} position={[0.3, 0.86, 0]}>
        <P g="sphere" m="metal" s={0.08} />
        <group rotation={[-1.0, 0, 0]}>
          <P g="cyl" m="metal" s={[0.045, 0.5, 0.045]} p={[0, 0.25, 0]} />
          <group position={[0, 0.5, 0]} rotation={[0.9, 0, 0]}>
            <P g="cyl" m="teal" s={[0.04, 0.38, 0.04]} p={[0, 0.19, 0]} />
            <P g="rbox" m="amber" s={[0.16, 0.16, 0.16]} p={[0, 0.44, 0]} />
          </group>
        </group>
      </group>
    </>
  ),

  // Three-eyed adjudicator (one eye per judge) with a balance beam over its head.
  judge: (r) => (
    <>
      <P g="cyl" m="metal" s={[0.34, 0.06, 0.34]} p={[0, 0.03, 0]} />
      <P g="frustum" m="teal" s={[0.2, 0.5, 0.2]} p={[0, 0.3, 0]} />
      <P g="capsule" s={[0.3, 0.22, 0.3]} p={[0, 0.95, 0]} />
      <group ref={r.head} position={[0, 1.55, 0]}>
        <P g="rbox" s={[0.64, 0.32, 0.34]} />
        <P g="box" m="glass" s={[0.5, 0.12, 0.02]} p={[0, 0.01, 0.17]} />
        <P g="sphere" mat={r.ind} s={0.04} p={[-0.15, 0.01, 0.185]} shadow={false} />
        <P g="sphere" mat={r.ind} s={0.04} p={[0, 0.01, 0.185]} shadow={false} />
        <P g="sphere" mat={r.ind} s={0.04} p={[0.15, 0.01, 0.185]} shadow={false} />
        <group ref={r.armL} position={[0, 0.34, 0]}>
          <P g="cyl" m="metal" s={[0.02, 0.18, 0.02]} p={[0, -0.09, 0]} />
          <P g="box" m="metal" s={[0.92, 0.03, 0.03]} />
          <P g="cyl" m="mint" s={[0.1, 0.02, 0.1]} p={[0.44, -0.1, 0]} />
          <P g="cyl" m="mint" s={[0.1, 0.02, 0.1]} p={[-0.44, -0.1, 0]} />
        </group>
      </group>
    </>
  ),

  // Angular, forward-leaning attacker with shoulder fins and a probe lance.
  adaptive: (r) => (
    <>
      <P g="box" m="metal" s={[0.1, 0.62, 0.14]} p={[0.17, 0.3, -0.04]} r={[0.18, 0, 0]} />
      <P g="box" m="metal" s={[0.1, 0.62, 0.14]} p={[-0.17, 0.3, -0.04]} r={[0.18, 0, 0]} />
      <P g="octa" s={[0.42, 0.5, 0.34]} p={[0, 1.0, 0]} />
      <P g="box" m="teal" s={[0.08, 0.32, 0.36]} p={[0.42, 1.2, 0]} r={[0, 0, -0.5]} />
      <P g="box" m="teal" s={[0.08, 0.32, 0.36]} p={[-0.42, 1.2, 0]} r={[0, 0, 0.5]} />
      <group ref={r.head} position={[0, 1.6, 0.04]}>
        <P g="octa" m="metal" s={[0.22, 0.2, 0.22]} />
        <P g="box" mat={r.ind} s={[0.24, 0.035, 0.05]} p={[0, 0.01, 0.15]} shadow={false} />
      </group>
      <group ref={r.armR} position={[0.32, 1.0, 0.1]}>
        <group rotation={[1.25, 0, 0]}>
          <P g="cyl" m="metal" s={[0.03, 0.7, 0.03]} p={[0, 0.35, 0]} />
          <P g="sphere" m="amber" s={0.045} p={[0, 0.72, 0]} shadow={false} />
        </group>
      </group>
    </>
  ),

  // Rounded inspector with a monocle lens and a clipboard.
  reviewer: (r) => (
    <>
      <P g="sphere" m="teal" s={[0.42, 0.26, 0.42]} p={[0, 0.2, 0]} />
      <P g="capsule" s={[0.29, 0.16, 0.29]} p={[0, 0.82, 0]} />
      <P g="sphere" mat={r.ind} s={0.045} p={[0, 0.88, 0.29]} shadow={false} />
      <group ref={r.head} position={[0, 1.42, 0]}>
        <P g="sphere" s={0.27} />
        <P g="torus" m="metal" s={[0.13, 0.13, 0.8]} p={[0.09, 0.02, 0.26]} />
        <P g="cyl" m="glass" s={[0.12, 0.02, 0.12]} p={[0.09, 0.02, 0.25]} r={[Math.PI / 2, 0, 0]} />
        <P g="cyl" m="metal" s={[0.01, 0.2, 0.01]} p={[0.2, -0.08, 0.24]} r={[0, 0, 0.4]} />
      </group>
      <group ref={r.armL} position={[-0.3, 0.92, 0.12]}>
        <group rotation={[-0.5, 0.3, 0]}>
          <P g="box" m="teal" s={[0.3, 0.4, 0.03]} p={[0, -0.05, 0.1]} />
          <P g="box" m="paper" s={[0.26, 0.32, 0.01]} p={[0, -0.07, 0.12]} shadow={false} />
        </group>
      </group>
    </>
  ),

  // Compact printer-cube that stacks finished report sheets.
  reporter: (r) => (
    <>
      {([[0.26, 0.2], [-0.26, 0.2], [0.26, -0.2], [-0.26, -0.2]] as [number, number][]).map(([x, z]) => (
        <P key={`${x}${z}`} g="cyl" m="metal" s={[0.05, 0.22, 0.05]} p={[x, 0.11, z]} />
      ))}
      <P g="rbox" s={[0.78, 0.6, 0.62]} p={[0, 0.52, 0]} />
      <P g="box" m="glass" s={[0.52, 0.05, 0.1]} p={[0, 0.66, 0.28]} />
      <group ref={r.armL} position={[0, 0.36, 0.42]}>
        <P g="box" m="teal" s={[0.5, 0.03, 0.3]} />
        <P g="box" m="paper" s={[0.4, 0.02, 0.26]} p={[0, 0.025, 0]} />
        <P g="box" m="paper" s={[0.4, 0.02, 0.26]} p={[0.01, 0.05, 0]} />
        <P g="box" m="paper" s={[0.4, 0.02, 0.26]} p={[-0.01, 0.075, 0]} />
      </group>
      <group ref={r.head} position={[0, 0.9, -0.06]}>
        <P g="cyl" m="metal" s={[0.2, 0.14, 0.2]} />
        <P g="sphere" mat={r.ind} s={0.06} p={[0, 0.1, 0]} shadow={false} />
      </group>
    </>
  ),

  // The chatbot under test: a different design language, a screen-faced sphere on a column.
  target: (r) => (
    <>
      <P g="cyl" m="metal" s={[0.42, 0.08, 0.42]} p={[0, 0.04, 0]} />
      <P g="frustum" m="teal" s={[0.2, 0.86, 0.2]} p={[0, 0.5, 0]} />
      <group ref={r.head} position={[0, 1.42, 0]}>
        <P g="sphere" s={0.6} />
        <P g="cyl" m="glass" s={[0.42, 0.06, 0.42]} p={[0, 0, 0.53]} r={[Math.PI / 2, 0, 0]} />
        <P g="capsule" mat={r.ind} s={[0.045, 0.05, 0.045]} p={[0.14, 0.06, 0.57]} shadow={false} />
        <P g="capsule" mat={r.ind} s={[0.045, 0.05, 0.045]} p={[-0.14, 0.06, 0.57]} shadow={false} />
        <P g="box" m="mint" s={[0.18, 0.025, 0.01]} p={[0, -0.13, 0.57]} shadow={false} />
        <P g="cyl" m="metal" s={[0.015, 0.25, 0.015]} p={[0, 0.7, 0]} />
        <P g="sphere" mat={r.ind} s={0.05} p={[0, 0.84, 0]} shadow={false} />
      </group>
      <group ref={r.spin} position={[0, 1.42, 0]}>
        <P g="torus" m="mint" s={[0.86, 0.86, 0.5]} r={[Math.PI / 2 - 0.25, 0, 0]} />
      </group>
    </>
  ),
};
