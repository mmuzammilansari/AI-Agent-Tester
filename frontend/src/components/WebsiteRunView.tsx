"use client";
// A website run (Chunk 14): live stage list while it runs, then the WebsiteReport.
// The parent page polls GET /runs/{id}; this view loads the report once the run is done.
import { ArrowLeft, Download, Globe, Printer, RotateCcw, Square, Trash2 } from "lucide-react";
import { motion } from "motion/react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { WebsiteReportView } from "@/components/WebsiteReportView";
import { Alert, Badge, Button, Card, LinkButton, SectionTitle, when } from "@/components/ui";
import { api, ApiError, download, errorMessage } from "@/lib/api";
import { FINISHED, WEBSITE_STAGES, type RunRecord, type WebsiteReport } from "@/lib/types";

interface Props {
  run: RunRecord;
  error: string | null;
  busy: boolean;
  onCancel: () => void;
  onRerun: () => void;
  onDelete: () => void;
  onError: (e: string) => void;
}

export function WebsiteRunView({ run, error, busy, onCancel, onRerun, onDelete, onError }: Props) {
  const [report, setReport] = useState<WebsiteReport | null>(null);
  const running = !FINISHED.includes(run.status);

  useEffect(() => {
    if (running || report) return;
    api<WebsiteReport>(`/runs/${run.run_id}/website-report`).then(setReport).catch((e) => {
      if (!(e instanceof ApiError && e.status === 409)) onError(errorMessage(e));   // 409 = no report
    });
  }, [running, report, run.run_id, onError]);

  const stages = WEBSITE_STAGES;
  const done = new Set(run.progress.steps_done ?? []);
  const nowIdx = stages.findIndex(([s]) => s === run.stage);
  const frac = running ? Math.max(0.05, (Math.max(0, nowIdx) + 0.5) / stages.length) : 1;

  return (
    <div className="space-y-6">
      <header className="space-y-4 border-b border-line pb-5">
        <Link href="/runs" className="no-print inline-flex items-center gap-1.5 text-sm text-mist hover:text-ink"><ArrowLeft size={14} aria-hidden /> History</Link>
        <div className="flex flex-wrap items-start gap-4">
          <div className="min-w-0 flex-1">
            <p className="eyebrow flex items-center gap-1.5 text-faint"><Globe size={13} aria-hidden /> {running ? "Checking website" : "Website check"}</p>
            <h1 className="mt-1 flex flex-wrap items-center gap-3 font-display text-2xl font-semibold tracking-tight sm:text-3xl">
              {run.target_name} <Badge value={run.status} />
            </h1>
            <p className="mt-1.5 break-all font-mono text-xs text-faint">{run.target_url}</p>
            <p className="mt-1 text-sm text-mist">Started {when(run.created_at)} · no API key used</p>
          </div>
          <div className="no-print flex flex-wrap gap-2">
            {running && <Button variant="danger" onClick={onCancel} disabled={busy}><Square size={14} aria-hidden /> Stop</Button>}
            {report && (
              <>
                <Button variant="secondary" onClick={() => download(`/runs/${run.run_id}/report.md`, `website-report-${run.run_id}.md`).catch((e) => onError(errorMessage(e)))}>
                  <Download size={15} aria-hidden /> Markdown
                </Button>
                <Button variant="secondary" onClick={() => window.print()}><Printer size={15} aria-hidden /> Print / PDF</Button>
              </>
            )}
            {!running && <Button variant="secondary" onClick={onRerun} disabled={busy}><RotateCcw size={15} aria-hidden /> {busy ? "Starting…" : "Scan again"}</Button>}
            {!running && <LinkButton href="/runs/new?mode=website" variant="ghost">New check</LinkButton>}
            {!running && <Button variant="ghost" onClick={onDelete} aria-label="Delete website check"><Trash2 size={15} aria-hidden /></Button>}
          </div>
        </div>
      </header>

      {error && <Alert>{error}</Alert>}

      {running && (
        <Card>
          <SectionTitle aside={run.progress.stage_label ?? "Working"}>Scan pipeline</SectionTitle>
          <div className="mb-4 h-1.5 overflow-hidden rounded-full bg-lab-raised" role="progressbar" aria-label="Scan progress"
            aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(frac * 100)}>
            <motion.div className="h-full bg-amber" animate={{ width: `${frac * 100}%` }} transition={{ duration: 0.6 }} />
          </div>
          <ol className="grid gap-1 sm:grid-cols-2">
            {stages.map(([s, label]) => {
              const isNow = run.stage === s;
              const isDone = done.has(s) && !isNow;
              return (
                <li key={s} className={`flex items-center gap-2.5 rounded-tile px-2.5 py-2 text-sm ${isNow ? "bg-amber/10 text-amber" : isDone ? "text-mist" : "text-faint"}`}>
                  <span className="w-4 text-center font-mono" aria-hidden>{isDone ? "✓" : isNow ? "●" : "○"}</span>
                  <span className="flex-1">{label}</span>
                  <span className="sr-only">{isDone ? "done" : isNow ? "in progress" : "waiting or skipped"}</span>
                </li>
              );
            })}
          </ol>
          <p className="mt-4 text-xs text-faint">Most sites take 15 to 60 seconds. Steps that don&apos;t apply (no browser, quick scan) are skipped. You can leave this page.</p>
        </Card>
      )}

      {!running && run.error && <Alert kind={run.status === "CANCELLED" ? "info" : "error"}>{run.error}</Alert>}
      {report && <WebsiteReportView report={report} />}
    </div>
  );
}
