// Shared geometry and materials for every 3D scene. They are created once (lazily, in the
// browser) and reused by every robot and platform, so ten robots cost a handful of GPU
// buffers instead of hundreds. Shapes are unit-sized and scaled per part.
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

export const PALETTE = {
  ivory: "#e8e4e6",
  teal: "#004643",
  deep: "#001e1d",
  tealDark: "#0f3433",
  mint: "#abd1c6",
  amber: "#f9bc60",
  red: "#e16162",
  white: "#fffffe",
} as const;

export type GeoName =
  | "box" | "rbox" | "sphere" | "cyl" | "cyl8" | "frustum" | "capsule" | "torus" | "ring" | "cone" | "octa" | "disc";
export type MatName = "ceramic" | "metal" | "teal" | "mint" | "glass" | "paper" | "floor" | "inlay" | "amber" | "scan";

interface Kit {
  geo: Record<GeoName, THREE.BufferGeometry>;
  mat: Record<MatName, THREE.Material>;
}

let kit: Kit | null = null;

export function getKit(): Kit {
  if (kit) return kit;
  const std = (o: THREE.MeshStandardMaterialParameters) => new THREE.MeshStandardMaterial(o);
  kit = {
    geo: {
      box: new THREE.BoxGeometry(1, 1, 1),
      rbox: new RoundedBoxGeometry(1, 1, 1, 3, 0.14),
      sphere: new THREE.SphereGeometry(1, 32, 20),
      cyl: new THREE.CylinderGeometry(1, 1, 1, 32),
      cyl8: new THREE.CylinderGeometry(1, 1, 1, 8),
      frustum: new THREE.CylinderGeometry(1, 0.62, 1, 28),
      capsule: new THREE.CapsuleGeometry(1, 1, 6, 20),
      torus: new THREE.TorusGeometry(1, 0.05, 10, 56),
      ring: new THREE.RingGeometry(0.92, 1, 64),
      cone: new THREE.ConeGeometry(1, 1, 28, 1, true),
      octa: new THREE.OctahedronGeometry(1, 0),
      disc: new THREE.CircleGeometry(1, 48),
    },
    mat: {
      ceramic: std({ color: PALETTE.ivory, roughness: 0.42, metalness: 0.04 }),
      metal: std({ color: PALETTE.tealDark, roughness: 0.3, metalness: 0.78 }),
      teal: std({ color: PALETTE.teal, roughness: 0.4, metalness: 0.55 }),
      mint: std({ color: PALETTE.mint, roughness: 0.55, metalness: 0.1 }),
      glass: std({ color: PALETTE.deep, roughness: 0.12, metalness: 0.5 }),
      paper: std({ color: PALETTE.white, roughness: 0.8 }),
      floor: std({ color: "#00302e", roughness: 0.85, metalness: 0.15 }),
      inlay: std({ color: PALETTE.mint, roughness: 0.6, transparent: true, opacity: 0.35 }),
      amber: std({ color: PALETTE.amber, emissive: PALETTE.amber, emissiveIntensity: 0.9, roughness: 0.4 }),
      scan: new THREE.MeshBasicMaterial({
        color: PALETTE.mint, transparent: true, opacity: 0.16, side: THREE.DoubleSide, depthWrite: false,
      }),
    },
  };
  return kit;
}

/** Indicator light colour for each robot state. */
export function indicatorColor(state: string): string {
  switch (state) {
    case "warning":
    case "failed":
      return PALETTE.red;
    case "completed":
    case "scanning":
    case "idle":
      return PALETTE.mint;
    default:
      return PALETTE.amber;
  }
}

/** Cheap, synchronous check: can this browser give us a WebGL context at all? */
export function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    return Boolean(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}

/** Rough device class, used to drop shadows and pixel ratio on weaker hardware. */
export function isLowPower(): boolean {
  if (typeof navigator === "undefined") return false;
  const nav = navigator as Navigator & { deviceMemory?: number; connection?: { saveData?: boolean } };
  const cores = nav.hardwareConcurrency ?? 8;
  const mem = nav.deviceMemory ?? 8;
  const small = typeof window !== "undefined" && window.matchMedia("(max-width: 640px)").matches;
  return cores <= 4 || mem <= 4 || Boolean(nav.connection?.saveData) || small;
}
