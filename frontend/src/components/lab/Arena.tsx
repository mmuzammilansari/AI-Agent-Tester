"use client";
// The Agent Arena as a page component: lazy-loads the WebGL scene in the browser only,
// shows a blueprint placeholder while it loads, and adds camera buttons, a 2D/3D switch
// and a LIVE / DEMO / REPLAY badge so a demonstration is never mistaken for a real run.
import { Box, Map as MapIcon, RotateCcw, RotateCw, ZoomIn, ZoomOut, Crosshair } from "lucide-react";
import dynamic from "next/dynamic";
import { useState } from "react";
import type { AgentId, ArenaState } from "@/lib/agents";
import type { CameraCommand } from "../three/ArenaScene";
import { Blueprint } from "./Blueprint";

const ArenaCanvas = dynamic(() => import("../three/Canvases").then((m) => m.ArenaCanvas), {
  ssr: false,
  loading: () => <ArenaPlaceholder />,
});

export function ArenaPlaceholder() {
  return (
    <div className="lab-grid grid h-full w-full place-items-center bg-lab-deep">
      <span className="eyebrow text-faint">Assembling the laboratory…</span>
    </div>
  );
}

export type ArenaMode = "live" | "demo" | "replay" | "idle";

const MODE_TEXT: Record<ArenaMode, string> = {
  live: "Live: synced to this run",
  demo: "Demonstration: not a real evaluation",
  replay: "Final state of this run",
  idle: "Standing by",
};

export function Arena({
  arena, mode, label, className = "h-[420px]", selected, onSelect, labels = true, controls = true, compact = false,
}: {
  arena: ArenaState;
  mode: ArenaMode;
  label: string;
  className?: string;
  selected?: AgentId | null;
  onSelect?: (id: AgentId) => void;
  labels?: boolean | "active";
  controls?: boolean;
  compact?: boolean;
}) {
  const [flat, setFlat] = useState(false);
  const [command, setCommand] = useState<CameraCommand>(null);
  const send = (kind: NonNullable<CameraCommand>["kind"]) => setCommand({ kind, n: Date.now() });
  const fallback = <Blueprint arena={arena} selected={selected} onSelect={onSelect} />;

  return (
    <div className={`relative overflow-hidden rounded-panel border border-line bg-lab-deep ${className}`}>
      {flat ? (
        <div className="h-full w-full">{fallback}</div>
      ) : (
        <ArenaCanvas
          arena={arena}
          fallback={fallback}
          label={label}
          className="h-full w-full"
          selected={selected}
          onSelect={onSelect}
          labels={labels}
          controls={controls}
          command={command}
          compact={compact}
        />
      )}

      <div className="pointer-events-none absolute left-3 top-3 flex items-center gap-2">
        <span
          className={`eyebrow inline-flex items-center gap-1.5 rounded-sm px-2 py-1 ${
            mode === "live" ? "bg-amber text-amber-ink" : mode === "demo" ? "bg-paper text-paper-ink" : "bg-lab-panel text-mist"
          }`}
        >
          {mode === "live" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber-ink" aria-hidden />}
          {MODE_TEXT[mode]}
        </span>
      </div>

      {controls && (
        <div className="no-print absolute bottom-3 right-3 flex gap-1 rounded-tile border border-line bg-lab-deep/85 p-1 backdrop-blur-sm">
          {!flat && (
            <>
              <CtlButton label="Rotate left" onClick={() => send("left")}><RotateCcw size={15} /></CtlButton>
              <CtlButton label="Rotate right" onClick={() => send("right")}><RotateCw size={15} /></CtlButton>
              <CtlButton label="Zoom in" onClick={() => send("in")}><ZoomIn size={15} /></CtlButton>
              <CtlButton label="Zoom out" onClick={() => send("out")}><ZoomOut size={15} /></CtlButton>
              <CtlButton label="Reset camera" onClick={() => send("reset")}><Crosshair size={15} /></CtlButton>
              <span className="mx-0.5 w-px bg-line" aria-hidden />
            </>
          )}
          <CtlButton label={flat ? "Show 3D view" : "Show 2D plan"} onClick={() => setFlat(!flat)}>
            {flat ? <Box size={15} /> : <MapIcon size={15} />}
          </CtlButton>
        </div>
      )}
    </div>
  );
}

function CtlButton({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="grid h-8 w-8 place-items-center rounded-sm text-mist transition hover:bg-lab-raised hover:text-ink"
    >
      {children}
    </button>
  );
}
