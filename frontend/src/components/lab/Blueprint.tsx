"use client";
// The arena as a flat architectural plan (SVG). Used when WebGL is unavailable, when the
// user picks the 2D view, and as the scroll-story diagram on the landing page. It draws
// exactly the same state as the 3D scene, and every station is a keyboard-focusable button.
import { Check, X } from "lucide-react";
import { AGENT_BY_ID, type AgentId, type ArenaState } from "@/lib/agents";
import { HOMES, RADIUS } from "@/lib/arenaLayout";

const ORDER = Object.keys(HOMES) as AgentId[];

export function Blueprint({
  arena, selected, onSelect, className = "",
}: { arena: ArenaState; selected?: AgentId | null; onSelect?: (id: AgentId) => void; className?: string }) {
  const pt = (id: AgentId): [number, number] => [HOMES[id][0], id === "supervisor" ? -7.2 : HOMES[id][2]];
  return (
    <svg viewBox="-8.2 -8.9 16.4 12.9" className={`h-full w-full ${className}`} role="group" aria-label="Arena plan">
      <rect x="-20" y="-20" width="40" height="40" fill="var(--lab-deep)" />
      <g stroke="var(--lab-line)" strokeWidth="0.02" fill="none">
        {[1.55, RADIUS, 6.9].map((r) => <circle key={r} r={r} />)}
        {Array.from({ length: 17 }, (_, i) => <line key={`v${i}`} x1={-8 + i} y1={-8} x2={-8 + i} y2={4} />)}
        {Array.from({ length: 12 }, (_, i) => <line key={`h${i}`} x1={-8.2} y1={-8 + i} x2={8.2} y2={-8 + i} />)}
      </g>
      {ORDER.filter((id) => id !== "target" && id !== "supervisor").map((id) => {
        const [x, y] = pt(id);
        const [sx, sy] = pt("supervisor");
        return <line key={`l${id}`} x1={sx} y1={sy} x2={x} y2={y} stroke={arena.active === id ? "var(--lab-amber)" : "var(--lab-line-strong)"} strokeWidth={arena.active === id ? 0.06 : 0.025} />;
      })}
      {arena.flows.map(([a, b]) => {
        const [x1, y1] = pt(a);
        const [x2, y2] = pt(b);
        return <line key={`${a}${b}`} x1={x1} y1={y1} x2={x2} y2={y2} stroke="var(--lab-amber)" strokeWidth="0.09" className="lab-dash" />;
      })}
      {ORDER.map((id) => {
        const [x, y] = pt(id);
        const st = arena.states[id];
        const active = arena.active === id;
        const fill = active ? "var(--lab-amber)" : st === "failed" ? "var(--lab-danger)" : st === "completed" ? "var(--lab-mist)" : "var(--lab-raised)";
        const ink = active || st === "completed" || st === "failed" ? "var(--lab-deep)" : "var(--lab-mist)";
        const r = id === "target" ? 1.05 : id === "supervisor" ? 0.85 : 0.62;
        const name = AGENT_BY_ID[id].name;
        return (
          <g
            key={id}
            transform={`translate(${x} ${y})`}
            role={onSelect ? "button" : undefined}
            tabIndex={onSelect ? 0 : undefined}
            aria-label={onSelect ? `${name}: ${st}` : undefined}
            aria-pressed={onSelect ? selected === id : undefined}
            onClick={onSelect ? () => onSelect(id) : undefined}
            onKeyDown={onSelect ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(id); } } : undefined}
            style={{ cursor: onSelect ? "pointer" : undefined, opacity: st === "absent" ? 0.3 : 1 }}
          >
            {selected === id && <circle r={r + 0.22} fill="none" stroke="var(--lab-paper)" strokeWidth="0.06" />}
            <polygon
              points={Array.from({ length: 8 }, (_, i) => {
                const a = (Math.PI / 8) * (2 * i + 1);
                return `${(Math.cos(a) * r).toFixed(3)},${(Math.sin(a) * r).toFixed(3)}`;
              }).join(" ")}
              fill={fill}
              stroke="var(--lab-line-strong)"
              strokeWidth="0.03"
            />
            {st === "completed" && !active && <Check x={-0.3} y={-0.3} width={0.6} height={0.6} color={ink} strokeWidth={3} />}
            {st === "failed" && <X x={-0.3} y={-0.3} width={0.6} height={0.6} color={ink} strokeWidth={3} />}
            {active && <circle r={0.16} fill="var(--lab-deep)" />}
            <text y={id === "supervisor" ? -r - 0.22 : r + 0.5} textAnchor="middle" fontSize="0.42" fill={active ? "var(--lab-amber)" : "var(--lab-mist)"} fontFamily="var(--font-plex-mono)">
              {name}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
