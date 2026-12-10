"use client";
// The repo scan report (Chunk 13), on the same light "paper" surface as the bot report.
// Code snippets come from the scanned repo: untrusted text, rendered as plain text only.
// Secrets in snippets were already masked by the backend.
import { CheckCircle2, ChevronDown, CircleHelp, ExternalLink, Sparkles, XCircle } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useMemo, useState } from "react";
import type { Finding, FindingSeverity, RepoCategory, RepoReport } from "@/lib/types";
import { REPO_CATEGORY_LABELS } from "@/lib/types";
import { pct, SeverityText } from "./ui";

const SEVS: FindingSeverity[] = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"];
const sel = "rounded-tile border border-paper-ink/25 bg-white/60 px-2.5 py-1.5 text-sm text-paper-ink focus:border-paper-ink focus:outline-none";
const PASS_MARK = 0.6;

/** Link to the exact line on GitHub/GitLab/Bitbucket, pinned to the scanned commit. */
function sourceLink(r: RepoReport, f: Finding): string | null {
  if (r.source !== "github" || !f.file) return null;
  const ref = r.commit ?? r.branch ?? "HEAD";
  const line = f.line ? `#L${f.line}` : "";
  if (r.repo_url.includes("gitlab.com")) return `${r.repo_url}/-/blob/${ref}/${f.file}${line}`;
  if (r.repo_url.includes("bitbucket.org")) return `${r.repo_url}/src/${ref}/${f.file}${f.line ? `#lines-${f.line}` : ""}`;
  return `${r.repo_url}/blob/${ref}/${f.file}${line}`;
}

export function RepoReportView({ report: r }: { report: RepoReport }) {
  const [severity, setSeverity] = useState("");
  const [category, setCategory] = useState("");
  const [source, setSource] = useState("");
  const shown = useMemo(() => r.findings.filter((f) =>
    (!severity || f.severity === severity) && (!category || f.category === category) && (!source || f.source === source)),
  [r.findings, severity, category, source]);
  const v = r.overall_verdict;
  const p = r.profile;
  const aiCount = r.findings.filter((f) => f.source === "ai").length;
  const sevCount = SEVS.map((s) => [s, r.findings.filter((f) => f.severity === s && f.source === "static").length] as const);

  return (
    <article className="overflow-hidden rounded-panel bg-paper text-paper-ink shadow-paper print:shadow-none" aria-label="Repo evaluation report">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-paper-ink/15 px-6 py-3 sm:px-8">
        <p className="eyebrow text-paper-muted">Repo evaluation · {r.run_id.slice(0, 8)}</p>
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
          <p className="mt-2 break-all text-sm text-paper-muted">
            {r.repo_name} · {r.source === "github" ? <span className="font-mono text-xs">{r.repo_url}</span> : "uploaded ZIP"}
            {r.branch && <> · <span className="font-mono text-xs">{r.branch}</span></>}
            {r.commit && <> · <span className="font-mono text-xs">{r.commit.slice(0, 10)}</span></>}
          </p>
          <p className="mt-2 text-xs text-paper-muted">
            {r.stats.files_scanned} files · {r.stats.lines_scanned.toLocaleString()} lines · {r.stats.dependencies_checked} packages checked · {Math.round(r.duration_s)} s
            {r.review_model && <> · AI review: {r.review_model}</>}
          </p>
        </div>
        <div className="text-center">
          <p className="font-display text-5xl font-semibold tabular-nums">{r.overall_score === null ? "–" : Math.round(r.overall_score * 100)}</p>
          <p className="text-xs text-paper-muted">score / 100 · pass mark {PASS_MARK * 100}</p>
        </div>
      </section>

      {/* categories + severity */}
      <div className="grid gap-10 border-t border-paper-ink/15 px-6 py-8 sm:px-8 lg:grid-cols-[1.5fr_1fr]">
        <section>
          <h3 className="font-display text-lg font-semibold">Scores by area</h3>
          <p className="mt-1 text-xs text-paper-muted">Security 40% · Quality 25% · Dependencies 20% · Setup 15%. Any critical finding fails the repo. AI comments never change the score.</p>
          <ul className="mt-5 space-y-3.5">
            {r.categories.map((c) => (
              <li key={c.category} className="grid grid-cols-[minmax(7rem,9rem)_1fr_3rem] items-center gap-3 text-sm sm:grid-cols-[9rem_1fr_3rem_7rem]">
                <span>{REPO_CATEGORY_LABELS[c.category]}</span>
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
          {aiCount > 0 && <p className="mt-4 text-xs text-paper-muted">+ {aiCount} AI review comment{aiCount === 1 ? "" : "s"}</p>}
        </section>
      </div>

      {/* summary */}
      <div className="grid gap-10 border-t border-paper-ink/15 px-6 py-8 sm:px-8 lg:grid-cols-2">
        <section>
          <h3 className="flex items-center gap-2 font-display text-lg font-semibold">Summary {r.review_model && <Sparkles size={15} aria-label="written by the AI review" />}</h3>
          <p className="mt-3 text-sm leading-6">{r.summary}</p>
          {r.strengths.length > 0 && <List title="Strengths" items={r.strengths} />}
          {r.next_steps.length > 0 && <List title="Next steps" items={r.next_steps} ordered />}
        </section>
        <section>
          <h3 className="font-display text-lg font-semibold">Project profile</h3>
          <dl className="mt-3 divide-y divide-paper-ink/10 text-sm">
            <Row k="Languages" v={p.languages.map((l) => `${l.language} (${l.lines.toLocaleString()} lines)`).join(", ") || "–"} />
            <Row k="Frameworks" v={p.frameworks.join(", ") || "–"} />
            <Row k="Entrypoints" v={p.entrypoints.join(", ") || "–"} mono />
            <Row k="Checklist" v={[["README", p.has_readme], [`Tests${p.has_tests ? ` (${p.test_files})` : ""}`, p.has_tests], ["CI", p.has_ci], ["Docker", p.has_dockerfile], ["License", p.has_license]]
              .map(([k, ok]) => `${ok ? "✓" : "✗"} ${k}`).join("   ")} />
          </dl>
          {p.bot_endpoints.length > 0 && (
            <div className="mt-4 rounded-tile border border-paper-ink/20 p-3">
              <p className="text-sm font-semibold">Chat endpoints found</p>
              <ul className="mt-1.5 space-y-0.5 font-mono text-xs">{p.bot_endpoints.map((e) => <li key={e} className="break-all">{e}</li>)}</ul>
              <p className="mt-2 text-xs text-paper-muted">
                Run the bot and <Link href="/runs/new" className="font-semibold underline">evaluate it live</Link> to see how it actually answers tricky questions.
              </p>
            </div>
          )}
        </section>
      </div>

      {/* findings */}
      <section className="border-t border-paper-ink/15 px-6 py-8 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h3 className="font-display text-lg font-semibold">Findings</h3>
            <p className="mt-1 text-xs text-paper-muted">Showing {shown.length} of {r.findings.length}. Worst first. Click one for why it matters and how to fix it.</p>
          </div>
          <div className="no-print flex flex-wrap gap-2">
            <label className="sr-only" htmlFor="f-sev">Severity</label>
            <select id="f-sev" className={sel} value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option value="">All severities</option>
              {SEVS.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <label className="sr-only" htmlFor="f-cat">Area</label>
            <select id="f-cat" className={sel} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">All areas</option>
              {(Object.keys(REPO_CATEGORY_LABELS) as RepoCategory[]).map((c) => <option key={c} value={c}>{REPO_CATEGORY_LABELS[c]}</option>)}
            </select>
            {aiCount > 0 && (
              <>
                <label className="sr-only" htmlFor="f-src">Source</label>
                <select id="f-src" className={sel} value={source} onChange={(e) => setSource(e.target.value)}>
                  <option value="">Scanner + AI</option>
                  <option value="static">Scanner only</option>
                  <option value="ai">AI review only</option>
                </select>
              </>
            )}
          </div>
        </div>
        {r.findings.length === 0 ? (
          <p className="mt-6 text-sm">Nothing found. Nice and clean.</p>
        ) : (
          <ul className="mt-5 divide-y divide-paper-ink/10 border-y border-paper-ink/10">
            {shown.map((f) => <FindingItem key={f.id} f={f} href={sourceLink(r, f)} />)}
          </ul>
        )}
      </section>

      {r.notes.length > 0 && (
        <section className="border-t border-paper-ink/15 px-6 py-6 sm:px-8">
          <h3 className="font-display text-base font-semibold">Notes</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-paper-muted">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </section>
      )}
    </article>
  );
}

function Row({ k, v, mono }: { k: string; v: string; mono?: boolean }) {
  return (
    <div className="grid grid-cols-[6.5rem_1fr] gap-3 py-2">
      <dt className="text-paper-muted">{k}</dt>
      <dd className={`min-w-0 break-words ${mono ? "font-mono text-xs leading-5" : ""}`}>{v}</dd>
    </div>
  );
}

function List({ title, items, ordered }: { title: string; items: string[]; ordered?: boolean }) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <div className="mt-5">
      <p className="text-sm font-semibold">{title}</p>
      <Tag className={`mt-1.5 space-y-1 pl-5 text-sm ${ordered ? "list-decimal" : "list-disc"}`}>{items.map((x) => <li key={x}>{x}</li>)}</Tag>
    </div>
  );
}

function FindingItem({ f, href }: { f: Finding; href: string | null }) {
  const [open, setOpen] = useState(false);
  const where = f.file ? `${f.file}${f.line ? `:${f.line}` : ""}` : null;
  return (
    <li>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="grid w-full grid-cols-[5.5rem_1fr_auto] items-start gap-3 py-3 text-left text-sm hover:bg-paper-ink/[0.03] sm:grid-cols-[3.5rem_6rem_1fr_auto]">
        <span className="hidden font-mono text-xs text-paper-muted sm:block">{f.id}</span>
        <SeverityText value={f.severity} paper />
        <span className="min-w-0">
          <span className="font-semibold">{f.title}</span>
          {f.source === "ai" && <span className="ml-2 rounded-sm border border-paper-ink/30 px-1 font-mono text-[10px]">AI</span>}
          <span className="mt-0.5 block truncate font-mono text-[11px] text-paper-muted">{REPO_CATEGORY_LABELS[f.category]}{where && ` · ${where}`}</span>
        </span>
        <ChevronDown size={16} className={`mt-0.5 text-paper-muted transition ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
            <div className="space-y-3 pb-4 pl-0 text-sm sm:pl-[9.5rem]">
              {f.snippet && <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-sm bg-paper-ink/5 p-3 font-mono text-xs">{f.snippet}</pre>}
              {f.why && <p><strong>Why it matters:</strong> {f.why}</p>}
              {f.fix && <p><strong>Fix:</strong> {f.fix}</p>}
              <p className="font-mono text-[11px] text-paper-muted">
                rule {f.rule}
                {href && <> · <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 underline">open the line <ExternalLink size={11} aria-hidden /></a></>}
              </p>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </li>
  );
}
