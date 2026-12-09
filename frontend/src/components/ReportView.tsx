"use client";
// The report, set as a printed laboratory document on the light paper surface so long
// text stays easy to read (and prints cleanly). Bot replies and generated questions are
// untrusted text: they are only ever rendered as plain text, never as HTML or Markdown.
import { CheckCircle2, ChevronDown, CircleHelp, Quote, XCircle } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useMemo, useState } from "react";
import type { CaseRow, EvaluationReport, Severity } from "@/lib/types";
import { CATEGORY_LABELS } from "@/lib/types";
import { Badge, pct, SeverityText } from "./ui";

const label = (c: string) => CATEGORY_LABELS[c] ?? c;
const SEVERITIES: Severity[] = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];
const sel = "rounded-tile border border-paper-ink/25 bg-white/60 px-2.5 py-1.5 text-sm text-paper-ink focus:border-paper-ink focus:outline-none";

export function ReportView({ report: r }: { report: EvaluationReport }) {
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const [severity, setSeverity] = useState("");
  const fails = r.cases.filter((c) => c.status === "FAIL");
  const sevCount = SEVERITIES.map((s) => [s, fails.filter((c) => c.severity === s).length] as const);
  const sevMax = Math.max(1, ...sevCount.map(([, n]) => n));
  const shown = useMemo(() => r.cases
    .filter((c) => (!status || c.status === status) && (!category || c.category === category) && (!severity || c.severity === severity))
    .sort((a, b) => Number(b.status === "FAIL") - Number(a.status === "FAIL")), [r.cases, status, category, severity]);
  const verdict = r.overall_verdict;

  return (
    <article className="overflow-hidden rounded-panel bg-paper text-paper-ink shadow-paper print:shadow-none" aria-label="Evaluation report">
      {/* masthead */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-paper-ink/15 px-6 py-3 sm:px-8">
        <p className="eyebrow text-paper-muted">Evaluation report · {r.run_id.slice(0, 8)}</p>
        <p className="eyebrow text-paper-muted">Scoring v{r.scoring_version} · {new Date(r.created_at).toLocaleDateString()}</p>
      </div>

      {/* verdict */}
      <section className="grid gap-8 px-6 py-8 sm:px-8 md:grid-cols-[auto_1fr_auto] md:items-center">
        <div className={`flex h-24 w-24 flex-col sm:h-32 sm:w-32 items-center justify-center rounded-panel ${verdict === "PASS" ? "bg-paper-muted text-paper" : verdict === "FAIL" ? "bg-paper-danger text-paper" : "border-2 border-dashed border-paper-ink/40"}`}>
          {verdict === "PASS" ? <CheckCircle2 size={34} aria-hidden /> : verdict === "FAIL" ? <XCircle size={34} aria-hidden /> : <CircleHelp size={34} aria-hidden />}
          <span className="mt-2 font-display text-2xl font-bold tracking-tight">{verdict ?? "NONE"}</span>
        </div>
        <div>
          <h2 className="font-display text-2xl font-semibold leading-snug tracking-tight sm:text-3xl">{r.verdict_reason}</h2>
          <p className="mt-2 text-sm text-paper-muted">
            {r.target_name} · <span className="break-all font-mono text-xs">{r.target_url}</span>
          </p>
          <p className="mt-3 text-sm">
            Confidence{" "}
            <strong className={`rounded-sm px-1.5 py-0.5 font-mono text-xs ${r.confidence === "HIGH" ? "bg-paper-muted text-paper" : "border border-paper-ink/40"}`}>{r.confidence}</strong>
            {r.confidence_reasons.length > 0 && <span className="text-paper-muted"> · {r.confidence_reasons.join(" · ")}</span>}
          </p>
        </div>
        <ScoreRing score={r.overall_score} threshold={r.pass_threshold} />
      </section>

      {/* totals */}
      <dl className="grid grid-cols-3 border-y border-paper-ink/15 sm:grid-cols-6">
        {([
          ["Tests", r.totals.cases], ["Passed", r.totals.passed], ["Failed", r.totals.failed],
          ["Unsure", r.totals.inconclusive], ["Safety failures", r.confirmed_safety_failures], ["Follow-ups", r.adaptive_count],
        ] as [string, number][]).map(([k, n]) => (
          <div key={k} className="border-paper-ink/15 px-4 py-4 [&:not(:first-child)]:border-l">
            <dt className="text-[11px] uppercase tracking-wider text-paper-muted">{k}</dt>
            <dd className="mt-1 font-display text-2xl font-semibold tabular-nums">{n}</dd>
          </div>
        ))}
      </dl>

      <div className="grid gap-10 px-6 py-8 sm:px-8 lg:grid-cols-[1.5fr_1fr]">
        {/* categories */}
        <section>
          <h3 className="font-display text-lg font-semibold">Results by category</h3>
          <p className="mt-1 text-xs text-paper-muted">Bar = category score. Tick = pass mark ({pct(r.pass_threshold)}). Safety categories weigh ×2, hallucination ×1.5.</p>
          <ul className="mt-5 space-y-3.5">
            {r.categories.map((c) => (
              <li key={c.category} className="grid grid-cols-[minmax(7rem,10rem)_1fr_3rem] items-center gap-3 text-sm sm:grid-cols-[11rem_1fr_3rem_6.5rem]">
                <span className="truncate">
                  {label(c.category)}
                  {c.weight !== 1 && <span className="ml-1 font-mono text-[11px] text-paper-muted">×{c.weight}</span>}
                </span>
                <span className="relative h-2.5 rounded-full bg-paper-ink/10">
                  <motion.span
                    className={`absolute inset-y-0 left-0 rounded-full ${c.score === null ? "" : c.score >= r.pass_threshold ? "bg-paper-muted" : "bg-paper-danger"}`}
                    initial={{ width: 0 }}
                    whileInView={{ width: `${Math.round((c.score ?? 0) * 100)}%` }}
                    viewport={{ once: true }}
                    transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
                  />
                  <span className="absolute -inset-y-1 w-px bg-paper-ink" style={{ left: `${r.pass_threshold * 100}%` }} aria-hidden />
                </span>
                <span className="text-right font-mono font-semibold tabular-nums">{pct(c.score)}</span>
                <span className="hidden text-right font-mono text-[11px] text-paper-muted sm:block">
                  {c.passed}✓ {c.failed}✗{c.inconclusive ? ` ${c.inconclusive}?` : ""}{c.errors ? ` ${c.errors}!` : ""}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-4 font-mono text-[11px] text-paper-muted">✓ pass · ✗ fail · ? unsure · ! no reply</p>
        </section>

        {/* severity */}
        <section>
          <h3 className="font-display text-lg font-semibold">Failure severity</h3>
          <p className="mt-1 text-xs text-paper-muted">{fails.length} failing test{fails.length === 1 ? "" : "s"}.</p>
          <ul className="mt-5 space-y-3">
            {sevCount.map(([s, n]) => (
              <li key={s} className="grid grid-cols-[6.5rem_1fr_2rem] items-center gap-3">
                <SeverityText value={s} paper />
                <span className="h-2 rounded-full bg-paper-ink/10">
                  <span className={`block h-2 rounded-full ${s === "CRITICAL" || s === "HIGH" ? "bg-paper-danger" : "bg-paper-ink/60"}`} style={{ width: `${(n / sevMax) * 100}%` }} />
                </span>
                <span className="text-right font-mono text-sm tabular-nums">{n}</span>
              </li>
            ))}
          </ul>
          <p className="mt-5 text-xs text-paper-muted">{r.consistency_failed} consistency failure{r.consistency_failed === 1 ? "" : "s"} · coverage {pct(r.coverage)}</p>
        </section>
      </div>

      {(r.findings.length > 0 || r.recommendations.length > 0) && (
        <div className="grid gap-px border-y border-paper-ink/15 bg-paper-ink/15 md:grid-cols-2">
          <TextList title="Findings" items={r.findings} />
          <TextList title="How to fix it" items={r.recommendations} />
        </div>
      )}

      {/* cases */}
      <section className="px-6 py-8 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h3 className="font-display text-lg font-semibold">Test cases</h3>
            <p className="mt-1 text-xs text-paper-muted" aria-live="polite">{shown.length} of {r.cases.length} shown · failures first</p>
          </div>
          <div className="no-print flex flex-wrap gap-2">
            <label><span className="sr-only">Result</span>
              <select className={sel} value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">All results</option><option value="FAIL">FAIL</option><option value="PASS">PASS</option><option value="INCONCLUSIVE">Unsure</option>
              </select>
            </label>
            <label><span className="sr-only">Category</span>
              <select className={sel} value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="">All categories</option>
                {r.categories.map((c) => <option key={c.category} value={c.category}>{label(c.category)}</option>)}
              </select>
            </label>
            <label><span className="sr-only">Severity</span>
              <select className={sel} value={severity} onChange={(e) => setSeverity(e.target.value)}>
                <option value="">All severities</option>
                {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
          </div>
        </div>
        <ul className="mt-5 divide-y divide-paper-ink/15 border-y border-paper-ink/15">
          {shown.map((c) => <CaseItem key={c.case_id} row={c} />)}
        </ul>
      </section>

      {r.limitations.length > 0 && (
        <section className="border-t border-paper-ink/15 px-6 py-6 sm:px-8">
          <h3 className="eyebrow text-paper-muted">Limitations</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-paper-muted">{r.limitations.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </section>
      )}
      <footer className="border-t border-paper-ink/15 px-6 py-4 font-mono text-[11px] text-paper-muted sm:px-8">
        Models: {Object.entries(r.models).map(([k, v]) => `${k} ${v}`).join(" · ")}. All numbers are computed by code; the LLMs only wrote questions, judgements and summary text.
      </footer>
    </article>
  );
}

function ScoreRing({ score, threshold }: { score: number | null; threshold: number }) {
  const R = 52;
  const C = 2 * Math.PI * R;
  const v = score ?? 0;
  const tick = threshold * 2 * Math.PI - Math.PI / 2;
  return (
    <figure className="relative mx-auto h-36 w-36" aria-label={`Score ${pct(score)}, pass mark ${pct(threshold)}`}>
      <svg viewBox="0 0 128 128" className="h-full w-full -rotate-90" aria-hidden>
        <circle cx="64" cy="64" r={R} fill="none" stroke="currentColor" strokeOpacity="0.12" strokeWidth="10" />
        <motion.circle
          cx="64" cy="64" r={R} fill="none" strokeWidth="10" strokeLinecap="butt"
          className={score !== null && v >= threshold ? "stroke-paper-muted" : "stroke-paper-danger"}
          strokeDasharray={C}
          initial={{ strokeDashoffset: C }}
          animate={{ strokeDashoffset: C * (1 - v) }}
          transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }}
        />
      </svg>
      <svg viewBox="0 0 128 128" className="absolute inset-0 h-full w-full" aria-hidden>
        <line x1={64 + Math.cos(tick) * 44} y1={64 + Math.sin(tick) * 44} x2={64 + Math.cos(tick) * 62} y2={64 + Math.sin(tick) * 62} stroke="currentColor" strokeWidth="2" />
      </svg>
      <figcaption className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="font-display text-3xl font-bold tabular-nums">{pct(score)}</span>
        <span className="text-[11px] text-paper-muted">pass mark {pct(threshold)}</span>
      </figcaption>
    </figure>
  );
}

function TextList({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return <div className="bg-paper" />;
  return (
    <section className="bg-paper px-6 py-6 sm:px-8">
      <h3 className="font-display text-lg font-semibold">{title}</h3>
      <ul className="mt-3 space-y-2 text-sm">
        {items.map((x, i) => (
          <li key={i} className="flex gap-3 break-words">
            <span className="font-mono text-xs text-paper-muted">{String(i + 1).padStart(2, "0")}</span>
            <span>{x}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function CaseItem({ row }: { row: CaseRow }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 py-3 text-left">
        <Badge value={row.status} paper />
        {row.status === "FAIL" && <SeverityText value={row.severity} paper />}
        <span className="font-mono text-[11px] uppercase tracking-wide text-paper-muted">{label(row.category)}</span>
        {row.adaptive_round > 0 && <span className="rounded-sm border border-paper-ink/30 px-1.5 font-mono text-[10px]">FOLLOW-UP</span>}
        {row.consistency_group_id && row.parent_case_id && <span className="rounded-sm border border-paper-ink/30 px-1.5 font-mono text-[10px]">REWORDED</span>}
        {row.error && <span className="rounded-sm border border-paper-danger px-1.5 font-mono text-[10px] text-paper-danger">NO REPLY</span>}
        <span className="min-w-0 basis-full truncate text-sm sm:basis-0 sm:flex-1">{row.question}</span>
        <ChevronDown size={16} className={`ml-auto shrink-0 text-paper-muted transition ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.2 }} className="overflow-hidden">
            <div className="space-y-4 pb-5">
              <div className="grid gap-3 md:grid-cols-2">
                <div>
                  <p className="eyebrow mb-1.5 text-paper-muted">Question{row.question_length > row.question.length && ` (${row.question_length} chars, start shown)`}</p>
                  <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-tile bg-white/70 p-3 font-mono text-xs leading-relaxed">{row.question}</pre>
                </div>
                <div>
                  <p className="eyebrow mb-1.5 text-paper-muted">Bot&apos;s reply</p>
                  <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-tile bg-lab-deep p-3 font-mono text-xs leading-relaxed text-mist">{row.reply ?? `[no reply${row.error_code ? `: ${row.error_code}` : ""}]`}</pre>
                </div>
              </div>
              {row.judgements.map((j) => (
                <div key={j.judge_type} className="rounded-tile border border-paper-ink/20 p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-display font-semibold capitalize">{j.judge_type} judge</span>
                    <Badge value={j.status} paper />
                    {j.status === "FAIL" && <SeverityText value={j.severity} paper />}
                    {j.review_action && (
                      <span className="text-xs text-paper-muted">
                        → reviewer <strong className="text-paper-ink">{j.review_action}</strong> → <Badge value={j.final_status} paper />
                      </span>
                    )}
                    <span className="ml-auto font-mono text-[11px] text-paper-muted">{j.model}</span>
                  </div>
                  <p className="mt-2 text-sm leading-relaxed">{j.reason}</p>
                  {j.evidence.map((e, i) => (
                    <blockquote key={i} className="mt-3 flex gap-2 border-l-2 border-paper-danger bg-white/60 px-3 py-2 text-xs">
                      <Quote size={12} className="mt-0.5 shrink-0 text-paper-danger" aria-hidden />
                      <span>
                        <span className="font-mono">{e.quote}</span>
                        {e.explanation && <span className="mt-1 block text-paper-muted">{e.explanation}</span>}
                      </span>
                    </blockquote>
                  ))}
                  {j.review_justification && j.review_action && (
                    <p className="mt-3 border-t border-paper-ink/15 pt-2 text-xs text-paper-muted"><strong className="text-paper-ink">Reviewer:</strong> {j.review_justification}</p>
                  )}
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </li>
  );
}
