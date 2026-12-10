"use client";
// Run lists: a compact table on wide screens, stacked cards on phones.
import { ChevronRight, FolderGit2, Globe } from "lucide-react";
import Link from "next/link";
import { FINISHED, type RunRecord } from "@/lib/types";
import { ago, Badge, pct } from "./ui";

export function RunTable({ runs, showProgress = true }: { runs: RunRecord[]; showProgress?: boolean }) {
  return (
    <>
      <div className="hidden overflow-x-auto rounded-panel border border-line md:block">
        <table className="w-full text-sm">
          <caption className="sr-only">Evaluations</caption>
          <thead className="bg-lab-panel text-left">
            <tr className="eyebrow text-faint">
              <th scope="col" className="px-4 py-3 font-normal">Target</th>
              <th scope="col" className="px-3 py-3 font-normal">Status</th>
              <th scope="col" className="px-3 py-3 font-normal">Verdict</th>
              <th scope="col" className="px-3 py-3 text-right font-normal">Score</th>
              <th scope="col" className="px-3 py-3 font-normal">Type / models</th>
              <th scope="col" className="px-4 py-3 text-right font-normal">Started</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {runs.map((r) => (
              <tr key={r.run_id} className="group transition hover:bg-lab-panel/60">
                <td className="px-4 py-3">
                  <Link href={`/runs/${r.run_id}`} className="inline-flex items-center gap-1.5 font-semibold text-ink underline-offset-4 group-hover:underline">
                    {r.kind === "repo" && <FolderGit2 size={14} className="text-amber" aria-label="Repo scan" />}{r.kind === "website" && <Globe size={14} className="text-amber" aria-label="Website check" />}{r.target_name}
                  </Link>
                  <div className="max-w-xs truncate font-mono text-[11px] text-faint">{r.target_url}</div>
                </td>
                <td className="px-3 py-3">
                  <Badge value={r.status} />
                  {showProgress && !FINISHED.includes(r.status) && <div className="mt-1 text-xs text-amber">{r.progress.stage_label}</div>}
                </td>
                <td className="px-3 py-3">{r.overall_verdict ? <Badge value={r.overall_verdict} /> : <span className="text-faint">–</span>}</td>
                <td className="px-3 py-3 text-right font-mono tabular-nums">{pct(r.overall_score)}</td>
                <td className="px-3 py-3 font-mono text-[11px] text-mist">
                  {r.kind === "repo" ? `repo scan${r.generator_provider !== "none" ? ` + ${r.generator_provider} review` : ""}` : r.kind === "website" ? "website check" : `${r.generator_provider} / ${r.judge_provider}`}
                </td>
                <td className="px-4 py-3 text-right text-mist" title={r.created_at}>{ago(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="space-y-2 md:hidden">
        {runs.map((r) => (
          <li key={r.run_id}>
            <Link href={`/runs/${r.run_id}`} className="flex items-center gap-3 rounded-panel border border-line bg-lab-panel p-3.5">
              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-1.5 truncate font-semibold">
                  {r.kind === "repo" && <FolderGit2 size={14} className="shrink-0 text-amber" aria-label="Repo scan" />}{r.kind === "website" && <Globe size={14} className="shrink-0 text-amber" aria-label="Website check" />}{r.target_name}
                </p>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                  <Badge value={r.status} />
                  {r.overall_verdict && <Badge value={r.overall_verdict} />}
                  <span className="font-mono text-xs text-mist">{pct(r.overall_score)}</span>
                  <span className="text-xs text-faint">· {ago(r.created_at)}</span>
                </div>
              </div>
              <ChevronRight size={18} className="text-faint" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
