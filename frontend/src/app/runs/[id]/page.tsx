"use client";
// One evaluation. While it runs: the live Agent Arena, synced to GET /runs/{id} every 2 s
// (stage, steps_done and counters are the backend's real values), an agent inspector, the
// pipeline timeline and an activity log of the changes this page observed. When it ends:
// the report, with the final arena state available on demand.
import {
  Activity, AlertTriangle, ArrowLeft, Box, Download, Printer, RotateCcw, Square, Trash2,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Arena } from "@/components/lab/Arena";
import { RepoRunView } from "@/components/RepoRunView";
import { WebsiteRunView } from "@/components/WebsiteRunView";
import { ReportView } from "@/components/ReportView";
import { Alert, Badge, Button, Card, LinkButton, PageLoading, SectionTitle, useConfirm, when } from "@/components/ui";
import { AGENT_BY_ID, agentForStage, arenaState, STAGE_ORDER, STAGE_TEXT, type AgentId } from "@/lib/agents";
import { api, ApiError, del, download, errorMessage, post } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { FINISHED, type EvaluationReport, type RunRecord } from "@/lib/types";

interface LogLine { at: string; text: string; tone: "info" | "warn" | "done" }

export default function RunPage() {
  const { user } = useRequireAuth();
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const confirm = useConfirm();
  const [run, setRun] = useState<RunRecord | null>(null);
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<AgentId | null>(null);
  const [showArena, setShowArena] = useState(false);
  const [log, setLog] = useState<LogLine[]>([]);
  const last = useRef<{ stage: string | null; errors: number; status: string } | null>(null);

  const note = useCallback((r: RunRecord) => {
    const prev = last.current;
    const now = new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const lines: LogLine[] = [];
    if (!prev || prev.stage !== r.stage) {
      if (r.stage && !FINISHED.includes(r.status)) lines.push({ at: now, text: `${AGENT_BY_ID[agentForStage(r.stage)].name}: ${STAGE_TEXT[r.stage] ?? r.stage}`, tone: "info" });
    }
    const errs = r.progress.errors ?? 0;
    if (prev && errs > prev.errors) lines.push({ at: now, text: `${errs - prev.errors} new error${errs - prev.errors > 1 ? "s" : ""} (timeouts or rate limits are retried)`, tone: "warn" });
    if (prev && prev.status !== r.status && FINISHED.includes(r.status)) lines.push({ at: now, text: `Run ${r.status.toLowerCase()}`, tone: "done" });
    last.current = { stage: r.stage, errors: errs, status: r.status };
    if (lines.length) setLog((l) => [...lines.reverse(), ...l].slice(0, 40));
  }, []);

  const load = useCallback(async () => {
    try {
      const r = await api<RunRecord>(`/runs/${id}`);
      setRun(r);
      note(r);
      if (FINISHED.includes(r.status) && r.kind === "bot") {   // repo/website runs: their view loads the report
        try {
          setReport(await api<EvaluationReport>(`/runs/${id}/report`));
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 409)) throw e;   // 409 = no report (cancelled/failed)
        }
      }
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [id, note]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  const running = run !== null && !FINISHED.includes(run.status);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [running, load]);

  const arena = useMemo(
    () => run ? arenaState({ stage: run.stage, status: run.status, stepsDone: run.progress.steps_done ?? [], verdict: run.overall_verdict === "INCONCLUSIVE" ? null : run.overall_verdict }) : null,
    [run],
  );

  async function cancel() {
    if (!(await confirm({ title: "Stop this evaluation?", body: "The crew stops after the current step. No report is written for a stopped run.", confirm: "Stop evaluation", danger: true }))) return;
    setBusy(true);
    try {
      setRun(await post<RunRecord>(`/runs/${id}/cancel`));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  // Same settings, bot token and custom headers as this run (the server keeps them encrypted).
  async function runAgain() {
    setBusy(true);
    setError(null);
    try {
      const next = await post<RunRecord>(`/runs/${id}/rerun`);
      router.push(`/runs/${next.run_id}`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  async function remove() {
    if (!(await confirm({ title: "Delete this evaluation?", body: "The run and its report are removed from your history.", confirm: "Delete", danger: true }))) return;
    try {
      await del(`/runs/${id}`);
      router.push("/runs");
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  if (error && !run) return <Alert>{error}</Alert>;
  if (!run || !arena) return <PageLoading label="Loading evaluation" />;
  if (run.kind === "repo") {
    return <RepoRunView run={run} error={error} busy={busy} onCancel={cancel} onRerun={runAgain} onDelete={remove} onError={setError} />;
  }
  if (run.kind === "website") {
    return <WebsiteRunView run={run} error={error} busy={busy} onCancel={cancel} onRerun={runAgain} onDelete={remove} onError={setError} />;
  }
  const p = run.progress;
  const done = new Set(p.steps_done ?? []);
  const focus: AgentId = selected ?? arena.active ?? "supervisor";
  const fa = AGENT_BY_ID[focus];
  const stageIdx = STAGE_ORDER.findIndex((s) => s === run.stage);
  const frac = running ? Math.max(0.04, (STAGE_ORDER.filter((s) => done.has(s) && s !== run.stage).length + 0.5) / STAGE_ORDER.length) : 1;
  const rateLimited = /rate.?limit|429|quota/i.test(run.error ?? "");

  return (
    <div className="space-y-6">
      <header className="space-y-4 border-b border-line pb-5">
        <Link href="/runs" className="no-print inline-flex items-center gap-1.5 text-sm text-mist hover:text-ink"><ArrowLeft size={14} aria-hidden /> History</Link>
        <div className="flex flex-wrap items-start gap-4">
          <div className="min-w-0 flex-1">
            <p className="eyebrow text-faint">{running ? "Live evaluation" : "Evaluation"}</p>
            <h1 className="mt-1 flex flex-wrap items-center gap-3 font-display text-2xl font-semibold tracking-tight sm:text-3xl">
              {run.target_name} <Badge value={run.status} />
            </h1>
            <p className="mt-1.5 break-all font-mono text-xs text-faint">{run.target_url}</p>
            <p className="mt-1 text-sm text-mist">Started {when(run.created_at)} · {run.generator_provider} writes · {run.judge_provider} judges</p>
          </div>
          <div className="no-print flex flex-wrap gap-2">
            {running && <Button variant="danger" onClick={cancel} disabled={busy}><Square size={14} aria-hidden /> Stop</Button>}
            {report && (
              <>
                <Button variant="secondary" onClick={() => download(`/runs/${id}/report.md`, `report-${id}.md`).catch((e) => setError(errorMessage(e)))}>
                  <Download size={15} aria-hidden /> Markdown
                </Button>
                <Button variant="secondary" onClick={() => window.print()}><Printer size={15} aria-hidden /> Print / PDF</Button>
              </>
            )}
            {!running && <Button variant="secondary" onClick={runAgain} disabled={busy}><RotateCcw size={15} aria-hidden /> {busy ? "Starting…" : "Run again"}</Button>}
            {!running && <LinkButton href="/runs/new" variant="ghost">New setup</LinkButton>}
            {!running && <Button variant="ghost" onClick={remove} aria-label="Delete evaluation"><Trash2 size={15} aria-hidden /></Button>}
          </div>
        </div>
      </header>

      {error && <Alert>{error}</Alert>}

      {running && (
        <>
          <div className="h-1.5 overflow-hidden rounded-full bg-lab-raised" role="progressbar" aria-label="Pipeline progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(frac * 100)}>
            <motion.div className="h-full bg-amber" animate={{ width: `${frac * 100}%` }} transition={{ duration: 0.6 }} />
          </div>

          <div className="grid gap-6 [&>*]:min-w-0 xl:grid-cols-[1.6fr_1fr]">
            <Arena
              arena={arena}
              mode="live"
              label={`Live agent arena. ${fa.name} selected. Current step: ${p.stage_label ?? "working"}`}
              className="h-[380px] sm:h-[480px] xl:h-[560px]"
              selected={selected}
              onSelect={(a) => setSelected(a === selected ? null : a)}
            />

            <div className="space-y-4">
              <Card>
                <p className="eyebrow text-faint">{selected ? "Inspecting" : "Active agent"}</p>
                <AnimatePresence mode="wait">
                  <motion.div key={focus} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.16 }}>
                    <h2 className="mt-1 font-display text-xl font-semibold">{fa.name}</h2>
                    <p className="text-sm text-mist">{fa.role} · <span className="font-mono text-xs">{fa.node}</span></p>
                    <p className="mt-3 inline-flex items-center gap-2 rounded-sm bg-lab-raised px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-ink">
                      <Activity size={12} className={arena.states[focus] === "idle" ? "" : "text-amber"} aria-hidden /> {arena.states[focus]}
                    </p>
                    <p className="mt-3 text-sm text-mist">{fa.does}</p>
                  </motion.div>
                </AnimatePresence>
                {selected && <button onClick={() => setSelected(null)} className="mt-3 text-xs font-semibold text-amber hover:underline">Follow the active agent</button>}
              </Card>

              <Card>
                <SectionTitle aside="from the backend">Counters</SectionTitle>
                <dl className="grid grid-cols-3 gap-x-3 gap-y-4">
                  {([
                    ["Questions", p.cases], ["Asked", p.asked], ["Judged", p.judged], ["Reviewed", p.reviewed],
                    ["Follow-up round", p.adaptive_round], ["LLM calls", p.llm_calls], ["Bot requests", p.target_requests], ["Errors", p.errors],
                  ] as [string, number | undefined][]).map(([k, v]) => (
                    <div key={k}>
                      <dt className="text-[11px] text-faint">{k}</dt>
                      <dd className={`font-display text-xl font-semibold tabular-nums ${k === "Errors" && v ? "text-danger-text" : ""}`}>{v ?? 0}</dd>
                    </div>
                  ))}
                </dl>
              </Card>
            </div>
          </div>

          <div className="grid gap-6 [&>*]:min-w-0 lg:grid-cols-[1fr_1fr]">
            <Card>
              <SectionTitle aside={`step ${Math.max(1, stageIdx + 1)} of ${STAGE_ORDER.length}`}>Pipeline</SectionTitle>
              <ol className="grid gap-1 sm:grid-cols-2">
                {STAGE_ORDER.map((s) => {
                  const isNow = run.stage === s;
                  const isDone = done.has(s) && !isNow;
                  const agent = agentForStage(s);
                  return (
                    <li key={s}>
                      <button
                        type="button"
                        onClick={() => setSelected(agent)}
                        className={`flex w-full items-center gap-2.5 rounded-tile px-2.5 py-2 text-left text-sm transition ${isNow ? "bg-amber/10 text-amber" : isDone ? "text-mist hover:bg-lab-raised" : "text-faint hover:bg-lab-raised"}`}
                      >
                        <span className="w-4 text-center font-mono" aria-hidden>{isDone ? "✓" : isNow ? "●" : "○"}</span>
                        <span className="flex-1">{STAGE_TEXT[s]}</span>
                        <span className="sr-only">{isDone ? "done" : isNow ? "in progress" : "waiting"}</span>
                      </button>
                    </li>
                  );
                })}
              </ol>
              <p className="mt-4 text-xs text-faint">
                Questions and replies appear in the report when the run finishes: the backend reports counts while it runs, not individual messages.
                Usually 1 to 3 minutes; you can leave this page.
              </p>
            </Card>
            <Card>
              <SectionTitle aside="observed by this page">Activity log</SectionTitle>
              {(p.errors ?? 0) > 0 && (
                <div className="mb-3"><Alert kind="warning">{p.errors} error{p.errors === 1 ? "" : "s"} so far. Usually a slow bot or a provider rate limit; failed calls are retried and unanswered questions are marked as errors, not failures.</Alert></div>
              )}
              {log.length === 0 ? <p className="text-sm text-faint">Waiting for the first update…</p> : (
                <ol className="max-h-64 space-y-1.5 overflow-auto font-mono text-xs" aria-live="polite">
                  {log.map((l, i) => (
                    <li key={`${l.at}${i}`} className="flex gap-3">
                      <span className="shrink-0 text-faint">{l.at}</span>
                      <span className={l.tone === "warn" ? "text-amber" : l.tone === "done" ? "text-mist" : "text-ink"}>{l.text}</span>
                    </li>
                  ))}
                </ol>
              )}
            </Card>
          </div>
        </>
      )}

      {!running && run.error && (
        <Alert kind={run.status === "CANCELLED" ? "info" : rateLimited ? "warning" : "error"}>
          {rateLimited && <strong className="mr-1">Rate limit reached.</strong>}
          {run.error}
          {rateLimited && " Wait a minute, or switch the question writer or judge to another provider, then run again."}
        </Alert>
      )}

      {!running && (
        <div className="no-print">
          <button onClick={() => setShowArena(!showArena)} aria-expanded={showArena} className="inline-flex items-center gap-2 text-sm font-semibold text-mist hover:text-ink">
            <Box size={15} aria-hidden /> {showArena ? "Hide" : "Show"} the final arena state
          </button>
          <AnimatePresence>
            {showArena && (
              <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                <div className="pt-4">
                  <Arena arena={arena} mode="replay" label={`Final state of the arena: ${run.status}`} className="h-[360px]" selected={selected} onSelect={setSelected} />
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      )}

      {report && <ReportView report={report} />}
      {!running && !report && !run.error && (
        <Alert kind="info"><AlertTriangle size={14} className="mr-1 inline" aria-hidden />This run ended without a report.</Alert>
      )}
    </div>
  );
}
