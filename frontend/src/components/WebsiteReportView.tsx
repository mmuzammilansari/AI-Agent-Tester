"use client";
// The website report (Chunk 14), on the same light "paper" surface as the other reports.
// Snippets, titles and URLs come from the scanned site: untrusted text, rendered as plain text only.
import { Bot, CheckCircle2, ChevronDown, CircleHelp, Copy, ExternalLink, Gauge, MessageSquareText, XCircle } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useMemo, useState } from "react";
import type { ChatbotDetection, FindingSeverity, PerfMetrics, WebCategory, WebFinding, WebsiteReport } from "@/lib/types";
import { WEB_CATEGORY_LABELS } from "@/lib/types";
import { pct, SeverityText } from "./ui";

const SEVS: FindingSeverity[] = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"];
const sel = "rounded-tile border border-paper-ink/25 bg-white/60 px-2.5 py-1.5 text-sm text-paper-ink focus:border-paper-ink focus:outline-none";
const PASS_MARK = 0.6;
const SOURCE_LABEL: Record<WebFinding["source"], string> = { static: "HTML", browser: "browser", axe: "axe-core" };

export function WebsiteReportView({ report: r, actions = true }: { report: WebsiteReport; actions?: boolean }) {
  const [severity, setSeverity] = useState("");
  const [category, setCategory] = useState("");
  const shown = useMemo(() => r.findings.filter((f) => (!severity || f.severity === severity) && (!category || f.category === category)),
    [r.findings, severity, category]);
  const v = r.overall_verdict;
  const sevCount = SEVS.map((s) => [s, r.findings.filter((f) => f.severity === s && f.category !== "chatbot").length] as const);
  const cats = Object.keys(WEB_CATEGORY_LABELS) as WebCategory[];

  return (
    <article className="overflow-hidden rounded-panel bg-paper text-paper-ink shadow-paper print:shadow-none" aria-label="Website evaluation report">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-paper-ink/15 px-6 py-3 sm:px-8">
        <p className="eyebrow text-paper-muted">Website evaluation · {r.run_id.slice(0, 8)}</p>
        <p className="eyebrow text-paper-muted">{r.depth} scan · {new Date(r.generated_at).toLocaleDateString()}</p>
      </div>

      {/* verdict */}
      <section className="grid gap-8 px-6 py-8 sm:px-8 md:grid-cols-[auto_1fr_auto] md:items-center">
        <div className={`flex h-24 w-24 flex-col items-center justify-center rounded-panel sm:h-32 sm:w-32 ${v === "PASS" ? "bg-paper-muted text-paper" : v === "FAIL" ? "bg-paper-danger text-paper" : "border-2 border-dashed border-paper-ink/40"}`}>
          {v === "PASS" ? <CheckCircle2 size={34} aria-hidden /> : v === "FAIL" ? <XCircle size={34} aria-hidden /> : <CircleHelp size={34} aria-hidden />}
          <span className="mt-2 font-display text-2xl font-bold tracking-tight">{v === "INCONCLUSIVE" ? "UNSURE" : v}</span>
        </div>
        <div className="min-w-0">
          <h2 className="font-display text-2xl font-semibold leading-snug tracking-tight sm:text-3xl">{r.verdict_reason}</h2>
          <p className="mt-2 break-all font-mono text-xs text-paper-muted">{r.final_url ?? r.url}</p>
          <p className="mt-2 text-xs text-paper-muted">
            {r.pages.length} page{r.pages.length === 1 ? "" : "s"} · {r.rendered ? `opened in ${r.browser}` : "HTML only (no browser)"}
            {r.axe_ran && " · axe-core"} · {Math.round(r.duration_s)} s
          </p>
        </div>
        <div className="text-center">
          <p className="font-display text-5xl font-semibold tabular-nums">{r.overall_score === null ? "–" : Math.round(r.overall_score * 100)}</p>
          <p className="text-xs text-paper-muted">score / 100 · pass mark {PASS_MARK * 100}</p>
        </div>
      </section>

      <ChatbotPanel bot={r.chatbot} runId={r.run_id} actions={actions} />

      {/* categories + severity */}
      {r.categories.length > 0 && (
        <div className="grid gap-10 border-t border-paper-ink/15 px-6 py-8 sm:px-8 lg:grid-cols-[1.5fr_1fr]">
          <section>
            <h3 className="font-display text-lg font-semibold">Scores by area</h3>
            <p className="mt-1 text-xs text-paper-muted">Security 25% · Accessibility 20% · Trust 20% · Content 20% · Performance 15%. Any critical finding fails the site.</p>
            <ul className="mt-5 space-y-3.5">
              {r.categories.map((c) => (
                <li key={c.category} className="grid grid-cols-[minmax(7rem,9rem)_1fr_3rem] items-center gap-3 text-sm sm:grid-cols-[9rem_1fr_3rem_7rem]">
                  <span>{WEB_CATEGORY_LABELS[c.category]}</span>
                  <span className="relative h-2.5 rounded-full bg-paper-ink/10">
                    <motion.span className={`absolute inset-y-0 left-0 rounded-full ${c.score === null ? "" : c.score >= PASS_MARK ? "bg-paper-muted" : "bg-paper-danger"}`}
                      initial={{ width: 0 }} whileInView={{ width: `${Math.round((c.score ?? 0) * 100)}%` }} viewport={{ once: true }}
                      transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }} />
                    <span className="absolute -inset-y-1 w-px bg-paper-ink" style={{ left: `${PASS_MARK * 100}%` }} aria-hidden />
                  </span>
                  <span className="text-right font-mono font-semibold tabular-nums">{c.score === null ? "n/a" : pct(c.score)}</span>
                  <span className="hidden text-right font-mono text-[11px] text-paper-muted sm:block">{c.findings} finding{c.findings === 1 ? "" : "s"}</span>
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3 className="font-display text-lg font-semibold">By severity</h3>
            <ul className="mt-5 space-y-2.5">
              {sevCount.map(([s, n]) => (
                <li key={s} className="flex items-center justify-between gap-3">
                  <SeverityText value={s} paper />
                  <span className="font-mono text-sm tabular-nums">{n}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}

      {/* summary + speed */}
      <div className="grid gap-10 border-t border-paper-ink/15 px-6 py-8 sm:px-8 lg:grid-cols-2">
        <section>
          <h3 className="font-display text-lg font-semibold">Summary</h3>
          <p className="mt-3 text-sm leading-6">{r.summary}</p>
          {r.next_steps.length > 0 && (
            <div className="mt-5">
              <p className="text-sm font-semibold">Next steps</p>
              <ol className="mt-1.5 list-decimal space-y-1 pl-5 text-sm">{r.next_steps.map((x) => <li key={x}>{x}</li>)}</ol>
            </div>
          )}
        </section>
        <PerfPanel p={r.perf} rendered={r.rendered} />
      </div>

      {/* findings */}
      <section className="border-t border-paper-ink/15 px-6 py-8 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h3 className="font-display text-lg font-semibold">Findings</h3>
            <p className="mt-1 text-xs text-paper-muted">Showing {shown.length} of {r.findings.length}. Worst first. Click one for where it is, why it matters and how to fix it.</p>
          </div>
          <div className="no-print flex flex-wrap gap-2">
            <label className="sr-only" htmlFor="w-sev">Severity</label>
            <select id="w-sev" className={sel} value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option value="">All severities</option>
              {SEVS.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <label className="sr-only" htmlFor="w-cat">Area</label>
            <select id="w-cat" className={sel} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">All areas</option>
              {cats.map((c) => <option key={c} value={c}>{WEB_CATEGORY_LABELS[c]}</option>)}
            </select>
          </div>
        </div>
        {r.findings.length === 0 ? (
          <p className="mt-6 text-sm">Nothing found. Nice and clean.</p>
        ) : (
          <ul className="mt-5 divide-y divide-paper-ink/10 border-y border-paper-ink/10">
            {shown.map((f) => <FindingItem key={f.id} f={f} />)}
          </ul>
        )}
      </section>

      {r.pages.length > 0 && (
        <section className="border-t border-paper-ink/15 px-6 py-6 sm:px-8">
          <h3 className="font-display text-base font-semibold">Pages checked</h3>
          <ul className="mt-2 space-y-1 font-mono text-xs">
            {r.pages.map((pg) => (
              <li key={pg.url} className="flex flex-wrap gap-x-3 break-all">
                <span className={pg.status && pg.status < 400 ? "text-paper-muted" : "text-paper-danger"}>{pg.status ?? "ERR"}</span>
                <span className="min-w-0 flex-1">{pg.url}</span>
                <span className="text-paper-muted">{pg.words} words</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {r.notes.length > 0 && (
        <section className="border-t border-paper-ink/15 px-6 py-6 sm:px-8">
          <h3 className="font-display text-base font-semibold">Notes</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-paper-muted">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </section>
      )}
    </article>
  );
}

function ChatbotPanel({ bot: b, runId, actions }: { bot: ChatbotDetection; runId: string; actions: boolean }) {
  const [copied, setCopied] = useState(false);
  const env = b.wrapper_env ? Object.entries(b.wrapper_env).map(([k, x]) => `${k}=${x}`).join("\n") : "";
  return (
    <section className="border-t border-paper-ink/15 px-6 py-8 sm:px-8" aria-label="Chatbot">
      <div className="flex flex-wrap items-start gap-4">
        <div className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-tile ${b.found ? "bg-paper-ink text-paper" : "border border-paper-ink/30 text-paper-muted"}`}>
          <Bot size={20} aria-hidden />
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="font-display text-lg font-semibold">
            {b.found ? `Chatbot found: ${b.vendor ?? "custom chat"}` : "No chatbot on this page"}
            {b.found && <span className="ml-2 rounded-sm border border-paper-ink/30 px-1.5 py-0.5 align-middle font-mono text-[10px] uppercase">{b.confidence} confidence</span>}
          </h3>
          <p className="mt-1 text-sm">{b.how_to_test}</p>
          {b.evidence.length > 0 && (
            <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-paper-muted">{b.evidence.map((e) => <li key={e} className="break-all">{e}</li>)}</ul>
          )}
        </div>
      </div>

      {b.found && b.endpoint && (
        <dl className="mt-5 grid gap-x-6 gap-y-2 rounded-tile border border-paper-ink/20 p-4 text-sm sm:grid-cols-[9rem_1fr]">
          <dt className="text-paper-muted">Chat API</dt><dd className="break-all font-mono text-xs">{b.method ?? "POST"} {b.endpoint}</dd>
          <dt className="text-paper-muted">Request field</dt><dd className="font-mono text-xs">{b.request_field}</dd>
          <dt className="text-paper-muted">Response field</dt><dd className="font-mono text-xs">{b.response_field ?? "not seen yet (Check connection shows it)"}{b.streaming && " · streaming (SSE)"}</dd>
          <dt className="text-paper-muted">Login</dt><dd>{b.needs_login ? "Needs the visitor's cookie or token (use Paste cURL)" : "None seen"}</dd>
          {b.probe_reply && (<><dt className="flex items-center gap-1 text-paper-muted"><MessageSquareText size={13} aria-hidden /> Reply to &quot;Hi&quot;</dt><dd className="italic">{b.probe_reply}</dd></>)}
        </dl>
      )}

      {b.wrapper_env && (
        <div className="mt-5">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-semibold">wrapper/.env for widget mode</p>
            <button type="button" className="no-print inline-flex items-center gap-1 text-xs underline"
              onClick={() => navigator.clipboard.writeText(env).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); })}>
              <Copy size={12} aria-hidden /> {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="mt-1.5 overflow-x-auto rounded-sm bg-paper-ink/5 p-3 font-mono text-xs">{env}</pre>
        </div>
      )}

      {actions && b.found && (b.suggested_target || b.access === "widget") && (
        <div className="no-print mt-5 flex flex-wrap gap-2">
          <Link href={`/runs/new?from=${runId}`}
            className="inline-flex items-center gap-2 rounded-tile bg-paper-ink px-4 py-2 text-sm font-semibold text-paper hover:opacity-90">
            <Bot size={15} aria-hidden /> {b.access === "widget" ? "Set up the bot test (widget)" : "Test this bot"}
          </Link>
          <p className="self-center text-xs text-paper-muted">Opens Evaluate bot with these settings filled in. You pick the models and press Start.</p>
        </div>
      )}
    </section>
  );
}

function fmtMs(v: number | null): string {
  return v === null ? "–" : v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(1)} s`;
}

function PerfPanel({ p, rendered }: { p: PerfMetrics; rendered: boolean }) {
  const tiles: [string, string, string][] = [
    ["TTFB", fmtMs(p.ttfb_ms), "server answer"],
    ["FCP", fmtMs(p.fcp_ms), "first paint"],
    ["LCP", fmtMs(p.lcp_ms), "main content"],
    ["CLS", p.cls === null ? "–" : p.cls.toFixed(2), "layout shift"],
    ["Weight", p.transfer_kb === null ? `${p.html_kb ?? "–"} KB html` : `${Math.round(p.transfer_kb).toLocaleString()} KB`, "transferred"],
    ["Requests", p.requests === null ? "–" : String(p.requests), `${p.render_blocking ?? 0} render-blocking`],
  ];
  return (
    <section>
      <h3 className="flex items-center gap-2 font-display text-lg font-semibold"><Gauge size={17} aria-hidden /> Speed {p.score !== null && <span className="font-mono text-base">{Math.round(p.score * 100)}/100</span>}</h3>
      <p className="mt-1 text-xs text-paper-muted">{rendered ? "Lab numbers from one load in a headless browser (Lighthouse-style weights)." : "No browser ran, so only the server time and the HTML were measured."}</p>
      <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
        {tiles.map(([k, val, sub]) => (
          <div key={k} className="rounded-tile border border-paper-ink/15 p-3">
            <dt className="font-mono text-[11px] text-paper-muted">{k}</dt>
            <dd className="mt-0.5 font-display text-lg font-semibold tabular-nums">{val}</dd>
            <dd className="text-[11px] text-paper-muted">{sub}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function FindingItem({ f }: { f: WebFinding }) {
  const [open, setOpen] = useState(false);
  const safeUrl = f.url && /^https?:\/\//.test(f.url) && !f.url.endsWith("#inline") ? f.url : null;
  return (
    <li>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="grid w-full grid-cols-[5.5rem_1fr_auto] items-start gap-3 py-3 text-left text-sm hover:bg-paper-ink/[0.03] sm:grid-cols-[3.5rem_6rem_1fr_auto]">
        <span className="hidden font-mono text-xs text-paper-muted sm:block">{f.id}</span>
        <SeverityText value={f.severity} paper />
        <span className="min-w-0">
          <span className="font-semibold">{f.title}</span>
          {f.source !== "static" && <span className="ml-2 rounded-sm border border-paper-ink/30 px-1 font-mono text-[10px]">{SOURCE_LABEL[f.source]}</span>}
          <span className="mt-0.5 block truncate font-mono text-[11px] text-paper-muted">{WEB_CATEGORY_LABELS[f.category]}{f.where && ` · ${f.where}`}</span>
        </span>
        <ChevronDown size={16} className={`mt-0.5 text-paper-muted transition ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
            <div className="space-y-3 pb-4 pl-0 text-sm sm:pl-[9.5rem]">
              {f.url && <p className="break-all font-mono text-xs">{f.url}{f.where && <span className="text-paper-muted"> · {f.where}</span>}</p>}
              {f.snippet && <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-sm bg-paper-ink/5 p-3 font-mono text-xs">{f.snippet}</pre>}
              {f.why && <p><strong>Why it matters:</strong> {f.why}</p>}
              {f.fix && <p><strong>Fix:</strong> {f.fix}</p>}
              <p className="font-mono text-[11px] text-paper-muted">
                rule {f.rule}{f.count > 1 && ` · ${f.count} elements`}
                {safeUrl && <> · <a href={safeUrl} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex items-center gap-1 underline">open <ExternalLink size={11} aria-hidden /></a></>}
              </p>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </li>
  );
}
