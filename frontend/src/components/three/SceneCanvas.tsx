"use client";
// One wrapper for every WebGL scene. It:
//  - renders only while the canvas is on screen and the tab is visible (otherwise "demand"),
//  - renders a single still frame for people who prefer reduced motion,
//  - caps the pixel ratio and drops shadows on low-power devices,
//  - falls back to `fallback` (a 2D drawing) if WebGL is missing, crashes or loses its context.
import { Canvas, useThree } from "@react-three/fiber";
import { useReducedMotion } from "motion/react";
import { Component, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { isLowPower, PALETTE, webglAvailable } from "./kit";

export interface SceneOptions {
  still: boolean;
  lowPower: boolean;
}

interface Props {
  children: (opts: SceneOptions) => ReactNode;
  fallback: ReactNode;
  camera: { position: [number, number, number]; fov?: number; lookAt?: [number, number, number] };
  className?: string;
  label: string;
  onPointerMissed?: () => void;
}

class GLBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(err: unknown) {
    console.warn("3D scene failed, showing the 2D view instead:", err);
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

export default function SceneCanvas({ children, fallback, camera, className = "", label, onPointerMissed }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion() ?? false;
  const [supported, setSupported] = useState<boolean | null>(null);
  const [lost, setLost] = useState(false);
  const [onScreen, setOnScreen] = useState(true);
  const [tabVisible, setTabVisible] = useState(true);
  const [lowPower, setLowPower] = useState(false);

  useEffect(() => {
    setSupported(webglAvailable());
    setLowPower(isLowPower());
    const onVis = () => setTabVisible(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setOnScreen(e.isIntersecting), { rootMargin: "120px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  // drei <Html> portals a div into the canvas parent; during concurrent-mode unmount the
  // parent may already have lost the child, triggering a benign NotFoundError.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const orig = el.removeChild.bind(el);
    el.removeChild = function <T extends Node>(child: T): T {
      try { return orig(child); } catch { return child; }
    };
  }, []);

  const live = onScreen && tabVisible && !reduced;

  return (
    <div ref={box} className={`relative ${className}`} role="img" aria-label={label}>
      {supported === null ? null : !supported || lost ? (
        fallback
      ) : (
        <GLBoundary fallback={fallback}>
          <Canvas
            frameloop={live ? "always" : "demand"}
            dpr={lowPower ? [1, 1.25] : [1, 1.75]}
            shadows={!lowPower}
            camera={{ position: camera.position, fov: camera.fov ?? 38, near: 0.1, far: 80 }}
            gl={{ antialias: !lowPower, powerPreference: "high-performance", alpha: false }}
            onCreated={({ gl }) => {
              gl.setClearColor(PALETTE.deep);
              gl.domElement.addEventListener("webglcontextlost", (e) => {
                e.preventDefault();
                setLost(true);
              });
            }}
            onPointerMissed={onPointerMissed}
            style={{ touchAction: "pan-y" }}
          >
            {camera.lookAt && <LookAt at={camera.lookAt} />}
            {children({ still: reduced, lowPower })}
          </Canvas>
        </GLBoundary>
      )}
    </div>
  );
}

function LookAt({ at }: { at: [number, number, number] }) {
  const camera = useThree((s) => s.camera);
  const invalidate = useThree((s) => s.invalidate);
  useLayoutEffect(() => {
    camera.lookAt(...at);
    invalidate();
  }, [camera, at, invalidate]);
  return null;
}
