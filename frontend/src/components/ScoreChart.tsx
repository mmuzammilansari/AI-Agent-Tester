"use client";
// Score per finished run, oldest to newest. Bars carry a PASS/FAIL glyph so the chart
// still reads without colour, and a visually hidden list gives screen readers the numbers.
import Link from "next/link";
import type { RunRecord } from "@/lib/types";

export function ScoreChart({ runs }: { runs: RunRecord[] }) {
  const pts = runs.filter((r) => r.overall_score !== null).slice(0, 12).reverse();
  if (pts.length === 0) return <p className="py-10 text-center text-sm text-faint">Scores appear here after your first finished evaluation.</p>;
  return (
    <figure>
      <div className="relative flex h-44 items-end gap-2 border-b border-l border-line pl-2" aria-hidden>
        {[0.25, 0.5, 0.75, 1].map((g) => (
          <div key={g} className="pointer-events-none absolute left-0 right-0 border-t border-dashed border-line" style={{ bottom: `${g * 100}%` }}>
            <span className="absolute -left-9 -top-2 w-7 text-right font-mono text-[10px] text-faint">{g * 100}</span>
          </div>
        ))}
        {pts.map((r) => {
          const fail = r.overall_verdict === "FAIL";
          return (
            <Link key={r.run_id} href={`/runs/${r.run_id}`} title={`${r.target_name}: ${Math.round((r.overall_score ?? 0) * 100)}% ${r.overall_verdict ?? ""}`} className="group relative flex h-full flex-1 flex-col justify-end">
              <span className="mb-1 text-center font-mono text-[10px] text-mist opacity-0 transition group-hover:opacity-100">{Math.round((r.overall_score ?? 0) * 100)}</span>
              <span
                className={`block min-h-1 rounded-t-[2px] transition group-hover:brightness-110 ${fail ? "bg-danger" : r.overall_verdict === "PASS" ? "bg-mist" : "bg-faint"}`}
                style={{ height: `${(r.overall_score ?? 0) * 100}%` }}
              />
              <span className="mt-1 text-center font-mono text-[10px] text-faint">{fail ? "✗" : r.overall_verdict === "PASS" ? "✓" : "·"}</span>
            </Link>
          );
        })}
      </div>
      <figcaption className="mt-3 flex gap-4 text-xs text-mist">
        <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 bg-mist" aria-hidden />✓ PASS</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 bg-danger" aria-hidden />✗ FAIL</span>
      </figcaption>
      <ul className="sr-only">
        {pts.map((r) => <li key={r.run_id}>{r.target_name}: score {Math.round((r.overall_score ?? 0) * 100)}%, {r.overall_verdict ?? "no verdict"}</li>)}
      </ul>
    </figure>
  );
}
