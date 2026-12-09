"use client";
// The Live Agent Arena: a miniature architectural laboratory. The target bot stands on the
// central dais, eight agent stations ring it in pipeline order, and the supervisor watches
// from an elevated tower. Everything the robots do comes from `arena` (lib/agents.ts),
// which is derived from the run's real stage and progress.
import { Html, OrbitControls, QuadraticBezierLine } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { AGENT_BY_ID, type AgentId, type ArenaState } from "@/lib/agents";
import { getKit, PALETTE } from "./kit";
import { P, Robot } from "./Robot";

import { HOMES, PLINTH, RADIUS, RING, type V3 } from "@/lib/arenaLayout";

const SPAWN: V3 = [0, 0.02, 4.2];

/** Where a robot should stand: its station, or part of the way to the target. */
function goalFor(id: AgentId, approach = 0): V3 {
  const h = HOMES[id];
  if (!approach) return h;
  const k = approach * 0.62;
  return [h[0] * (1 - k), 0.02, h[2] * (1 - k)];
}

function anchor(id: AgentId): THREE.Vector3 {
  const h = HOMES[id];
  const lift = id === "target" ? 1.5 : id === "supervisor" ? 1.7 : 1.05;
  return new THREE.Vector3(h[0], h[1] + lift, h[2]);
}

export type CameraCommand = { kind: "in" | "out" | "left" | "right" | "reset"; n: number } | null;

interface Props {
  arena: ArenaState;
  still: boolean;
  lowPower: boolean;
  selected?: AgentId | null;
  onSelect?: (id: AgentId) => void;
  labels?: boolean | "active";
  controls?: boolean;
  command?: CameraCommand;
}

export function ArenaScene({ arena, still, lowPower, selected, onSelect, labels = true, controls = true, command }: Props) {
  const invalidate = useThree((s) => s.invalidate);
  const narrow = useThree((s) => s.size.width < 560);
  useEffect(() => {
    invalidate();
  }, [arena, selected, invalidate]);
  const allLabels = labels === true && !narrow;   // phones: only the active, selected and target labels

  return (
    <>
      <LabLights lowPower={lowPower} />
      <fog attach="fog" args={[PALETTE.deep, 15, 30]} />
      <LabFloor activeId={arena.active} />

      {(Object.keys(HOMES) as AgentId[]).map((id, i) => (
        <group key={id}>
          <Robot
            kind={id}
            state={arena.states[id]}
            goal={goalFor(id, arena.approach[id])}
            spawn={id === "target" ? SPAWN : undefined}
            face={[0, id === "supervisor" ? 0 : 0.4]}
            still={still}
            phase={i * 0.9}
            selected={selected === id}
            onSelect={onSelect}
            scale={id === "supervisor" ? 1.1 : id === "target" ? 1.15 : 1}
          />
          <Html
            position={[HOMES[id][0], HOMES[id][1] + (id === "target" ? 2.75 : id === "supervisor" ? 2.6 : 2.1), HOMES[id][2]]}
            center
            distanceFactor={11}
            zIndexRange={[20, 0]}
            style={{
              pointerEvents: "none",
              // Labels stay mounted and are hidden with CSS: mounting/unmounting drei <Html>
              // races React's DOM removal and triggers a synchronous unmount error.
              visibility: labels && arena.states[id] !== "absent" && (allLabels || arena.active === id || selected === id || id === "target") ? "visible" : "hidden",
            }}
          >
            <span
              aria-hidden
              className={`whitespace-nowrap rounded-sm px-2 py-0.5 font-mono text-[11px] tracking-wide ${
                arena.active === id ? "bg-amber text-amber-ink" : selected === id ? "bg-paper text-paper-ink" : "bg-lab-deep/80 text-mist"
              }`}
            >
              {AGENT_BY_ID[id].name}
            </span>
          </Html>
        </group>
      ))}

      {arena.flows.map(([a, b]) => (
        <Packets key={`${a}-${b}`} from={anchor(a)} to={anchor(b)} still={still} />
      ))}

      <ResponsiveFov />
      {controls && <CameraRig command={command ?? null} />}
    </>
  );
}

/* ----------------------------------------------------------------- environment */

export function LabLights({ lowPower }: { lowPower: boolean }) {
  return (
    <>
      <hemisphereLight args={[PALETTE.mint, PALETTE.deep, 0.75]} />
      <directionalLight
        position={[5, 10, 6]}
        intensity={2.1}
        color="#fff6e8"
        castShadow={!lowPower}
        shadow-mapSize={[1024, 1024]}
        shadow-camera-left={-9}
        shadow-camera-right={9}
        shadow-camera-top={9}
        shadow-camera-bottom={-9}
        shadow-bias={-0.0004}
      />
      <directionalLight position={[-6, 4, -8]} intensity={0.9} color={PALETTE.mint} />
      <pointLight position={[0, 3.2, 0]} intensity={6} distance={7} color={PALETTE.amber} />
    </>
  );
}

function LabFloor({ activeId }: { activeId: AgentId | null }) {
  const k = getKit();
  const sup = anchor("supervisor");
  return (
    <group>
      <mesh geometry={k.geo.cyl} material={k.mat.floor} scale={[9, 0.1, 9]} position={[0, -0.05, -1]} receiveShadow />
      {/* concentric inlays */}
      {[1.55, RADIUS, 6.9].map((rad) => (
        <mesh key={rad} geometry={k.geo.ring} material={k.mat.inlay} scale={[rad, rad, 1]} position={[0, 0.006, 0]} rotation={[-Math.PI / 2, 0, 0]} />
      ))}
      {/* central dais */}
      <P g="cyl8" m="teal" s={[1.25, 0.22, 1.25]} p={[0, 0.11, 0]} />
      <P g="cyl8" s={[1.12, 0.1, 1.12]} p={[0, 0.27, 0]} />
      {/* scanning pylons around the dais */}
      {[45, 135, 225, 315].map((deg) => {
        const a = THREE.MathUtils.degToRad(deg);
        return (
          <group key={deg} position={[Math.cos(a) * 1.75, 0, Math.sin(a) * 1.75]}>
            <P g="box" m="metal" s={[0.08, 0.9, 0.08]} p={[0, 0.45, 0]} />
            <P g="sphere" m="mint" s={0.06} p={[0, 0.94, 0]} shadow={false} />
          </group>
        );
      })}
      {/* stations and their conduits to the dais */}
      {RING.map((id) => {
        const [x, , z] = HOMES[id];
        const len = Math.hypot(x, z) - 1.9;
        const ang = Math.atan2(x, z);
        const on = activeId === id;
        return (
          <group key={id}>
            <P g="cyl8" m="teal" s={[0.72, PLINTH, 0.72]} p={[x, PLINTH / 2, z]} />
            <P g="ring" m={on ? "amber" : "inlay"} s={[0.78, 0.78, 1]} p={[x, 0.01, z]} r={[-Math.PI / 2, 0, 0]} shadow={false} />
            <mesh
              geometry={k.geo.box}
              material={on ? k.mat.amber : k.mat.inlay}
              scale={[0.05, 0.01, len]}
              position={[Math.sin(ang) * (1.9 + len / 2) * 0.98, 0.008, Math.cos(ang) * (1.9 + len / 2) * 0.98]}
              rotation={[0, ang, 0]}
            />
          </group>
        );
      })}
      {/* supervisor tower */}
      <P g="rbox" m="teal" s={[1.5, 2.5, 1.5]} p={[0, 1.25, -6.6]} />
      <P g="rbox" s={[1.6, 0.1, 1.6]} p={[0, 2.5, -6.6]} />
      <P g="box" m="mint" s={[1.52, 0.04, 0.02]} p={[0, 1.6, -5.84]} shadow={false} />
      <P g="box" m="mint" s={[1.52, 0.04, 0.02]} p={[0, 0.9, -5.84]} shadow={false} />
      {/* supervisor links to every station */}
      {RING.map((id) => (
        <QuadraticBezierLine
          key={id}
          start={sup}
          end={anchor(id)}
          mid={[(sup.x + HOMES[id][0]) / 2, 3.4, (sup.z + HOMES[id][2]) / 2]}
          color={activeId === id ? PALETTE.amber : PALETTE.mint}
          lineWidth={activeId === id ? 1.8 : 0.8}
          transparent
          opacity={activeId === id ? 0.95 : 0.22}
        />
      ))}
    </group>
  );
}

/* ----------------------------------------------------------------- data packets */

const PACKETS = 6;

function Packets({ from, to, still }: { from: THREE.Vector3; to: THREE.Vector3; still: boolean }) {
  const k = getKit();
  const ref = useRef<THREE.InstancedMesh>(null);
  const curve = useMemo(() => {
    const mid = from.clone().lerp(to, 0.5);
    mid.y += 1.2 + from.distanceTo(to) * 0.12;
    return new THREE.QuadraticBezierCurve3(from, mid, to);
  }, [from, to]);
  const m = useMemo(() => new THREE.Object3D(), []);

  useFrame((st) => {
    const mesh = ref.current;
    if (!mesh) return;
    const t = still ? 0.37 : st.clock.elapsedTime * 0.45;
    for (let i = 0; i < PACKETS; i++) {
      const u = (t + i / PACKETS) % 1;
      m.position.copy(curve.getPoint(u));
      m.rotation.set(u * 6, u * 4, 0);
      const s = 0.11 * Math.sin(Math.PI * u) + 0.02;
      m.scale.set(s, s, s);
      m.updateMatrix();
      mesh.setMatrixAt(i, m.matrix);
    }
    mesh.instanceMatrix.needsUpdate = true;
  });

  return <instancedMesh ref={ref} args={[k.geo.rbox, k.mat.amber, PACKETS]} frustumCulled={false} />;
}

/* ----------------------------------------------------------------- camera */

function CameraRig({ command }: { command: CameraCommand }) {
  const ctl = useRef<OrbitControlsImpl>(null);
  const { camera, invalidate } = useThree();
  const fine = useMemo(() => typeof window !== "undefined" && window.matchMedia("(pointer: fine)").matches, []);

  useEffect(() => {
    const c = ctl.current;
    if (!command || !c) return;
    const off = camera.position.clone().sub(c.target);
    if (command.kind === "reset") {
      c.reset();
    } else if (command.kind === "in" || command.kind === "out") {
      const len = THREE.MathUtils.clamp(off.length() * (command.kind === "in" ? 0.82 : 1.22), 6, 20);
      camera.position.copy(c.target).add(off.setLength(len));
    } else {
      off.applyAxisAngle(new THREE.Vector3(0, 1, 0), command.kind === "left" ? 0.35 : -0.35);
      camera.position.copy(c.target).add(off);
    }
    c.update();
    invalidate();
  }, [command, camera, invalidate]);

  return (
    <OrbitControls
      ref={ctl}
      makeDefault
      target={[0, 0.6, -1.6]}
      enabled={fine}
      enableZoom={false}
      enablePan={false}
      minPolarAngle={0.45}
      maxPolarAngle={1.3}
      minAzimuthAngle={-1.1}
      maxAzimuthAngle={1.1}
      enableDamping
    />
  );
}

/** Keep the whole floor in view on tall, narrow canvases by widening the vertical FOV. */
export function ResponsiveFov({ reference = 1.35 }: { reference?: number }) {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const aspect = useThree((s) => s.size.width / Math.max(1, s.size.height));
  const base = useRef(camera.fov);
  useEffect(() => {
    const ref = reference;   // the aspect the base FOV was tuned for
    if (aspect >= ref) camera.fov = base.current;
    else {
      const half = THREE.MathUtils.degToRad(base.current / 2);
      camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan((Math.tan(half) * ref) / aspect));
    }
    camera.updateProjectionMatrix();
  }, [aspect, camera, reference]);
  return null;
}
