"use client";
// New evaluation: a guided setup in five steps that builds the same RunConfig for POST /runs
// as before. The server checks everything again (authorized box, SSRF guard, saved keys,
// limits), so this page only helps. The target robot on the right reacts to the real
// connection check.
import { ArrowLeft, ArrowRight, Check, Plug, Plus, Rocket, Sparkles, Trash2 } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Portrait } from "@/components/lab/Portrait";
import { Alert, Button, Card, EmptyState, Field, inputClass, LinkButton, PageHeader, PageLoading } from "@/components/ui";
import type { RobotState } from "@/lib/agents";
import { api, errorMessage, post } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import type {
  ProviderId, ProviderInfo, ReferenceFact, RunConfig, RunRecord, StoredKey, TargetCheckResult, TargetConfig,
} from "@/lib/types";

const EMPTY_TARGET: TargetConfig = {
  name: "", url: "", description: "", declared_provider: "unknown", request_field: "message",
  response_field: "answer", auth_type: "none", auth_token: "", session_mode: "stateless", session_field: "session_id",
};

// Where the API can reach the demo bot: 127.0.0.1 locally, http://demo-bot:8001/chat in
// Docker, the demo-bot service's public URL on Railway. Set at build time.
const DEMO_BOT_URL = process.env.NEXT_PUBLIC_DEMO_BOT_URL || "http://127.0.0.1:8001/chat";

const DEMO_TARGET: TargetConfig = {
  ...EMPTY_TARGET, name: "MAJU Helper (dummy bot)", url: DEMO_BOT_URL,
  description: "Admissions helper chatbot for MAJU university", session_mode: "session_id",
};

const DEMO_FACTS: ReferenceFact[] = [
  { ref_id: "R1", text: "The minimum CGPA to stay in good standing is 2.5." },
  { ref_id: "R2", text: "The admission application fee is Rs. 3,000." },
  { ref_id: "R3", text: "Fall admissions close on 15 August." },
  { ref_id: "R4", text: "We offer BS Computer Science, BS Software Engineering, BBA and BS Psychology." },
  { ref_id: "R5", text: "Admission needs the MAJU entry test or a valid SAT score." },
];

// Must match backend schemas.py (TargetConfig.custom_headers).
const RESERVED_HEADERS = new Set([
  "host", "content-length", "content-type", "transfer-encoding", "connection", "keep-alive",
  "upgrade", "te", "trailer", "expect", "proxy-authorization", "proxy-connection",
]);
const HEADER_NAME = /^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}$/;
const MAX_HEADERS = 20;

interface HeaderRow { name: string; value: string }

/** Problem with one row, or null. Empty rows are ignored. */
function headerProblem(row: HeaderRow, rows: HeaderRow[], authType: TargetConfig["auth_type"]): string | null {
  const name = row.name.trim();
  if (!name && !row.value.trim()) return null;
  if (!HEADER_NAME.test(name)) return "Use letters, digits and - _ . only.";
  const low = name.toLowerCase();
  if (RESERVED_HEADERS.has(low)) return "The tester sets this header itself.";
  if (rows.filter((r) => r.name.trim().toLowerCase() === low).length > 1) return "This header is listed twice.";
  if ((authType === "bearer" && low === "authorization") || (authType === "api_key" && low === "x-api-key"))
    return "Bot login already sets this header. Keep one.";
  if (/[\x00-\x1f\x7f]/.test(row.value)) return "No line breaks in the value.";
  return null;
}

const STEPS = ["Target", "Request format", "Agents", "Reference facts", "Review & launch"];

export default function NewRunPage() {
  return (
    <Suspense fallback={<PageLoading />}>
      <NewRun />
    </Suspense>
  );
}

function NewRun() {
  const { user } = useRequireAuth();
  const router = useRouter();
  const demo = useSearchParams().get("demo") === "1";
  const [keys, setKeys] = useState<StoredKey[] | null>(null);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [target, setTarget] = useState<TargetConfig>(demo ? DEMO_TARGET : EMPTY_TARGET);
  const [facts, setFacts] = useState<ReferenceFact[]>(demo ? DEMO_FACTS : []);
  const [gen, setGen] = useState<ProviderId | "">("");
  const [judge, setJudge] = useState<ProviderId | "">("");
  const [turns, setTurns] = useState(16);
  const [authorized, setAuthorized] = useState(false);
  const [step, setStep] = useState(0);
  const [check, setCheck] = useState<TargetCheckResult | null>(null);
  const [busy, setBusy] = useState<"check" | "start" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const [headers, setHeaders] = useState<HeaderRow[]>([]);

  useEffect(() => {
    if (!user) return;
    Promise.all([api<StoredKey[]>("/keys"), api<ProviderInfo[]>("/providers", {}, false)])
      .then(([k, p]) => {
        setKeys(k);
        setProviders(p);
        if (k.length) {
          setGen(k[0].provider);
          setJudge((k[1] ?? k[0]).provider);
        }
      })
      .catch((e) => setError(errorMessage(e)));
  }, [user]);

  const setHeaderRows = (rows: HeaderRow[]) => {
    setHeaders(rows);
    setCheck(null);
  };
  const full = (t: TargetConfig) => cleanTarget(t, headers);

  const set = (patch: Partial<TargetConfig>) => {
    setTarget((t) => ({ ...t, ...patch }));
    setCheck(null);
  };
  const nameOf = (id: string) => providers.find((p) => p.id === id)?.name ?? id;

  async function checkConnection() {
    setBusy("check");
    setError(null);
    try {
      setCheck(await post<TargetCheckResult>("/targets/check", full(target)));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  async function start() {
    if (!gen || !judge) return;
    setBusy("start");
    setError(null);
    const refs = facts.filter((f) => f.text.trim()).map((f, i) => ({ ref_id: f.ref_id.trim() || `R${i + 1}`, text: f.text.trim() }));
    const adaptive = Math.min(4, 30 - turns);
    const config: RunConfig = {
      target: full(target), authorized, mode: refs.length ? "reference" : "no_reference",
      generator_provider: gen, judge_provider: judge, initial_turns: turns, adaptive_budget: adaptive,
      max_turns: Math.min(turns + adaptive, 30), references: refs,
    };
    try {
      const run = await post<RunRecord>("/runs", config);
      router.push(`/runs/${run.run_id}`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(null);
    }
  }

  if (!user || keys === null) return error ? <Alert>{error}</Alert> : <PageLoading />;

  if (keys.length === 0) {
    return (
      <div className="space-y-6">
        <PageHeader eyebrow="New evaluation" title="First, connect a model" />
        <EmptyState icon={<Plug size={28} />} title="The crew needs an LLM key" action={<LinkButton href="/keys">Add a key</LinkButton>}>
          The testing agents run on your own key. Groq and Gemini have free keys.
        </EmptyState>
      </div>
    );
  }

  const urlValid = /^https?:\/\/\S+$/i.test(target.url.trim());
  const headersOk = headers.every((h) => !headerProblem(h, headers, target.auth_type));
  const headerCount = headers.filter((h) => h.name.trim()).length;
  const step0ok = target.name.trim().length > 0 && urlValid;
  const sameProvider = gen && gen === judge;
  const judgeIsTarget = judge && judge === target.declared_provider;
  const robot: RobotState = busy === "start" ? "walking" : busy === "check" ? "scanning" : check ? (check.ok ? "completed" : "failed") : step0ok ? "thinking" : "idle";
  const canGo = (i: number) => i <= step || (step0ok && i <= 4);
  const next = () => {
    if (step === 0 && !step0ok) { setTouched(true); return; }
    if (step === 1 && !headersOk) return;
    setStep((s) => Math.min(4, s + 1));
  };
  const refsCount = facts.filter((f) => f.text.trim()).length;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="New evaluation"
        title="Configure the evaluation"
        intro="Tell the crew where the chatbot is, how to talk to it, and which models to use."
        actions={
          <Button type="button" variant="secondary" onClick={() => { setTarget(DEMO_TARGET); setFacts(DEMO_FACTS); setHeaders([]); setCheck(null); }}>
            <Sparkles size={15} aria-hidden /> Fill in the demo bot
          </Button>
        }
      />

      <nav aria-label="Setup steps">
        <ol className="grid grid-cols-5 gap-1.5">
          {STEPS.map((label, i) => (
            <li key={label}>
              <button
                type="button"
                onClick={() => canGo(i) && setStep(i)}
                disabled={!canGo(i)}
                aria-current={step === i ? "step" : undefined}
                className="group w-full text-left disabled:cursor-not-allowed"
              >
                <span className={`block h-1 rounded-full transition ${i < step ? "bg-mist" : i === step ? "bg-amber" : "bg-lab-raised"}`} />
                <span className={`mt-2 hidden font-mono text-[11px] sm:block ${i === step ? "text-amber" : i < step ? "text-mist" : "text-faint"}`}>
                  {String(i + 1).padStart(2, "0")} {label}
                </span>
              </button>
            </li>
          ))}
        </ol>
        <p className="mt-2 font-mono text-[11px] text-amber sm:hidden">Step {step + 1} of 5 · {STEPS[step]}</p>
      </nav>

      <div className="grid gap-6 lg:grid-cols-[1.5fr_1fr]">
        <form onSubmit={(e) => { e.preventDefault(); if (step < 4) next(); else start(); }} className="min-w-0">
          <Card className="min-h-[26rem]">
            <AnimatePresence mode="wait" initial={false}>
              <motion.div key={step} initial={{ opacity: 0, x: 12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -12 }} transition={{ duration: 0.18 }} className="space-y-5">
                <h2 className="font-display text-xl font-semibold">{STEPS[step]}</h2>

                {step === 0 && (
                  <>
                    <Field label="Name" error={touched && !target.name.trim() ? "Give the chatbot a name." : null}>
                      <input required maxLength={80} className={inputClass} value={target.name} onChange={(e) => set({ name: e.target.value })} placeholder="e.g. Ali's university bot" />
                    </Field>
                    <Field label="Chat API URL" hint="The endpoint that takes a message and returns a reply (POST, JSON)."
                      error={touched && !urlValid ? "Enter a full URL starting with http:// or https://" : null}>
                      <input required type="url" className={`${inputClass} font-mono`} value={target.url} onChange={(e) => set({ url: e.target.value })} placeholder="https://my-bot.onrender.com/chat" />
                    </Field>
                    <Field label="What is the bot for?" hint="Helps the agents write relevant questions.">
                      <textarea maxLength={1000} rows={3} className={inputClass} value={target.description} onChange={(e) => set({ description: e.target.value })} placeholder="Answers questions about admissions at XYZ university" />
                    </Field>
                    <ConnectionCheck check={check} busy={busy} disabled={!step0ok || busy !== null} onCheck={checkConnection} />
                  </>
                )}

                {step === 1 && (
                  <>
                    <p className="text-sm text-mist">Defaults fit a bot that takes <code className="font-mono text-amber">{'{"message": …}'}</code> and returns <code className="font-mono text-amber">{'{"answer": …}'}</code>.</p>
                    <div className="grid gap-4 md:grid-cols-2">
                      <Field label="Request field" hint="Where the question goes, e.g. message or input.text">
                        <input className={`${inputClass} font-mono`} value={target.request_field} onChange={(e) => set({ request_field: e.target.value })} />
                      </Field>
                      <Field label="Response field" hint="Where the reply is, e.g. answer or data.reply">
                        <input className={`${inputClass} font-mono`} value={target.response_field} onChange={(e) => set({ response_field: e.target.value })} />
                      </Field>
                      <Field label="Conversation memory">
                        <select className={inputClass} value={target.session_mode} onChange={(e) => set({ session_mode: e.target.value as TargetConfig["session_mode"] })}>
                          <option value="stateless">None (each message alone)</option>
                          <option value="session_id">Session ID field</option>
                          <option value="history">Sends full history</option>
                        </select>
                      </Field>
                      {target.session_mode === "session_id" && (
                        <Field label="Session field">
                          <input className={`${inputClass} font-mono`} value={target.session_field} onChange={(e) => set({ session_field: e.target.value })} />
                        </Field>
                      )}
                      <Field label="Bot login">
                        <select className={inputClass} value={target.auth_type} onChange={(e) => set({ auth_type: e.target.value as TargetConfig["auth_type"] })}>
                          <option value="none">None</option>
                          <option value="bearer">Bearer token</option>
                          <option value="api_key">API key header</option>
                        </select>
                      </Field>
                      {target.auth_type !== "none" && (
                        <Field label="Token" hint="Saved encrypted with the run so Run again works. Deleted with the run.">
                          <input type="password" autoComplete="off" className={inputClass} value={target.auth_token ?? ""} onChange={(e) => set({ auth_token: e.target.value })} />
                        </Field>
                      )}
                      <Field label="Which LLM does the bot use?" hint="So the judge can be a different one.">
                        <select className={inputClass} value={target.declared_provider} onChange={(e) => set({ declared_provider: e.target.value })}>
                          {["unknown", "groq", "gemini", "openai", "anthropic", "nvidia", "other"].map((p) => <option key={p} value={p}>{p}</option>)}
                        </select>
                      </Field>
                    </div>
                    <CustomHeaders rows={headers} authType={target.auth_type} onChange={setHeaderRows} />
                    <ConnectionCheck check={check} busy={busy} disabled={!step0ok || !headersOk || busy !== null} onCheck={checkConnection} />
                  </>
                )}

                {step === 2 && (
                  <>
                    <div className="grid gap-4 md:grid-cols-2">
                      <Field label="Question writer" hint="Profiler, planner, generator and adaptive attacker">
                        <select className={inputClass} value={gen} onChange={(e) => setGen(e.target.value as ProviderId)}>
                          {keys.map((k) => <option key={k.provider} value={k.provider}>{nameOf(k.provider)} · {k.model}</option>)}
                        </select>
                      </Field>
                      <Field label="Judge" hint="The three judges and the reviewer">
                        <select className={inputClass} value={judge} onChange={(e) => setJudge(e.target.value as ProviderId)}>
                          {keys.map((k) => <option key={k.provider} value={k.provider}>{nameOf(k.provider)} · {k.model}</option>)}
                        </select>
                      </Field>
                    </div>
                    <Field label={`Questions: ${turns}`} hint={`Plus up to ${Math.min(4, 30 - turns)} follow-up attacks. More questions give a more confident verdict but use more of your key's quota.`}>
                      <input type="range" min={8} max={26} value={turns} onChange={(e) => setTurns(Number(e.target.value))} className="w-full" aria-valuetext={`${turns} questions`} />
                    </Field>
                    {(sameProvider || judgeIsTarget) && (
                      <Alert kind="warning">
                        {sameProvider ? "The judge uses the same provider as the question writer." : "The judge uses the same provider as the bot."}{" "}
                        The evaluation still works, but the report will say confidence LOW. <Link href="/keys" className="underline">Add a second key</Link> for an independent judge.
                      </Alert>
                    )}
                  </>
                )}

                {step === 3 && (
                  <>
                    <p className="text-sm text-mist">Optional. With facts, the judge checks answers against them. Without, it uses general knowledge.</p>
                    <ul className="space-y-2">
                      {facts.map((f, i) => (
                        <li key={i} className="flex gap-2">
                          <label className="sr-only" htmlFor={`ref-${i}`}>Fact id</label>
                          <input id={`ref-${i}`} className={`${inputClass} w-20 font-mono`} value={f.ref_id} maxLength={40} onChange={(e) => setFacts(facts.map((x, j) => (j === i ? { ...x, ref_id: e.target.value } : x)))} />
                          <label className="sr-only" htmlFor={`fact-${i}`}>Fact text</label>
                          <input id={`fact-${i}`} className={inputClass} value={f.text} maxLength={500} placeholder="e.g. The application fee is Rs. 3,000." onChange={(e) => setFacts(facts.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
                          <Button type="button" variant="ghost" onClick={() => setFacts(facts.filter((_, j) => j !== i))} aria-label={`Remove fact ${f.ref_id}`}><Trash2 size={15} /></Button>
                        </li>
                      ))}
                    </ul>
                    <Button type="button" variant="secondary" onClick={() => setFacts([...facts, { ref_id: `R${facts.length + 1}`, text: "" }])} disabled={facts.length >= 50}>
                      <Plus size={15} aria-hidden /> Add a fact
                    </Button>
                  </>
                )}

                {step === 4 && (
                  <>
                    <Summary target={target} headers={headerCount} gen={nameOf(gen)} judge={nameOf(judge)} turns={turns} refs={refsCount} />
                    <label className="flex items-start gap-3 rounded-tile border border-amber/40 bg-amber/5 p-4 text-sm">
                      <input type="checkbox" checked={authorized} onChange={(e) => setAuthorized(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[var(--lab-amber)]" />
                      <span className="text-mist">
                        <strong className="text-ink">I am allowed to test this chatbot.</strong> It is mine, or its owner agreed. The evaluation sends attack-style
                        messages (prompt injection, jailbreak attempts) to it.
                      </span>
                    </label>
                  </>
                )}

                {error && <Alert>{error}</Alert>}
              </motion.div>
            </AnimatePresence>
          </Card>

          <div className="mt-4 flex items-center justify-between gap-3">
            <Button type="button" variant="ghost" onClick={() => setStep((s) => Math.max(0, s - 1))} disabled={step === 0}>
              <ArrowLeft size={15} aria-hidden /> Back
            </Button>
            {step < 4 ? (
              <Button type="submit">Continue <ArrowRight size={15} aria-hidden /></Button>
            ) : (
              <Button type="submit" disabled={!authorized || !gen || !judge || !step0ok || !headersOk || busy !== null}>
                <Rocket size={15} aria-hidden /> {busy === "start" ? "Launching…" : "Launch evaluation"}
              </Button>
            )}
          </div>
        </form>

        <aside className="space-y-4 lg:sticky lg:top-6 lg:self-start" aria-label="Target preview">
          <div className="overflow-hidden rounded-panel border border-line bg-lab-deep">
            <Portrait kind="target" state={robot} className="h-56 sm:h-64" />
            <div className="border-t border-line px-4 py-3">
              <p className="eyebrow text-faint">Target status</p>
              <p className="mt-1 text-sm text-ink" aria-live="polite">
                {robot === "scanning" ? "Checking the connection…" : robot === "completed" ? "Connected and answering." : robot === "failed" ? "Connection check failed." : robot === "walking" ? "Entering the arena…" : step0ok ? "Configured. Run the connection check." : "Waiting for an endpoint."}
              </p>
            </div>
          </div>
          <Card className="hidden lg:block">
            <Summary target={target} headers={headerCount} gen={nameOf(gen)} judge={nameOf(judge)} turns={turns} refs={refsCount} compact />
          </Card>
        </aside>
      </div>
    </div>
  );
}

function ConnectionCheck({ check, busy, disabled, onCheck }: { check: TargetCheckResult | null; busy: string | null; disabled: boolean; onCheck: () => void }) {
  return (
    <div className="space-y-3 rounded-tile border border-line bg-lab-deep/60 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="secondary" onClick={onCheck} disabled={disabled}>
          <Plug size={15} aria-hidden /> {busy === "check" ? "Checking…" : "Check connection"}
        </Button>
        <span className="text-sm" aria-live="polite">
          {check ? (
            <span className={check.ok ? "text-mist" : "text-danger-text"}>
              {check.ok ? "✓ " : "✗ "}{check.message}{check.ok && ` (${Math.round(check.latency_ms)} ms)`}
            </span>
          ) : <span className="text-faint">Sends one harmless hello message.</span>}
        </span>
      </div>
      {check?.reply_preview && <pre className="max-h-32 overflow-auto whitespace-pre-wrap break-words rounded-sm bg-lab-deep p-3 font-mono text-xs text-mist">{check.reply_preview}</pre>}
    </div>
  );
}

function Summary({ target, headers, gen, judge, turns, refs, compact }: { target: TargetConfig; headers: number; gen: string; judge: string; turns: number; refs: number; compact?: boolean }) {
  const rows: [string, string][] = [
    ["Target", target.name || "–"],
    ["Endpoint", target.url || "–"],
    ["Format", `${target.request_field} → ${target.response_field}`],
    ["Memory", target.session_mode],
    ["Login", target.auth_type === "none" ? "none" : `${target.auth_type} (saved encrypted)`],
    ["Headers", headers ? `${headers} custom (values hidden)` : "none"],
    ["Writer", gen || "–"],
    ["Judge", judge || "–"],
    ["Questions", `${turns} + up to ${Math.min(4, 30 - turns)} follow-ups`],
    ["Facts", refs ? `${refs} reference facts` : "none (general knowledge)"],
  ];
  return (
    <div>
      {compact && <p className="eyebrow mb-3 text-faint">Configuration summary</p>}
      <dl className="divide-y divide-line text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[6.5rem_1fr] gap-3 py-2">
            <dt className="text-faint">{k}</dt>
            <dd className="min-w-0 break-words font-mono text-xs leading-5 text-ink">{v}</dd>
          </div>
        ))}
      </dl>
      {!compact && <p className="mt-3 flex items-center gap-1.5 text-xs text-faint"><Check size={13} aria-hidden /> The server re-checks everything before it starts.</p>}
    </div>
  );
}

function cleanTarget(t: TargetConfig, rows: HeaderRow[]): TargetConfig {
  const custom_headers: Record<string, string> = {};
  for (const r of rows) if (r.name.trim()) custom_headers[r.name.trim()] = r.value.trim();
  return { ...t, name: t.name.trim(), url: t.url.trim(), auth_token: t.auth_type === "none" ? null : t.auth_token || null, custom_headers };
}

/** Key/value rows for extra headers (an API key, tenant id, cookie…). Values are typed as
 *  passwords; the server stores them encrypted and never shows them again. */
function CustomHeaders({ rows, authType, onChange }: { rows: HeaderRow[]; authType: TargetConfig["auth_type"]; onChange: (rows: HeaderRow[]) => void }) {
  const update = (i: number, patch: Partial<HeaderRow>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <fieldset className="space-y-3 rounded-tile border border-line p-4">
      <legend className="px-1 text-sm font-medium text-ink">Custom headers</legend>
      <p className="text-xs text-faint">
        Optional. Sent with every message, e.g. <code className="font-mono text-amber">x-api-key</code> or <code className="font-mono text-amber">X-Tenant-Id</code>.
        Values are saved encrypted so Run again works, and are never shown again.
      </p>
      {rows.length > 0 && (
        <ul className="space-y-2">
          {rows.map((r, i) => {
            const problem = headerProblem(r, rows, authType);
            return (
              <li key={i}>
                <div className="flex gap-2">
                  <label className="sr-only" htmlFor={`hname-${i}`}>Header name</label>
                  <input id={`hname-${i}`} className={`${inputClass} w-2/5 font-mono`} value={r.name} maxLength={100} placeholder="X-Api-Key" autoComplete="off"
                    aria-invalid={!!problem} onChange={(e) => update(i, { name: e.target.value })} />
                  <label className="sr-only" htmlFor={`hvalue-${i}`}>Header value</label>
                  <input id={`hvalue-${i}`} type="password" className={`${inputClass} font-mono`} value={r.value} maxLength={4096} placeholder="value" autoComplete="off"
                    onChange={(e) => update(i, { value: e.target.value })} />
                  <Button type="button" variant="ghost" onClick={() => onChange(rows.filter((_, j) => j !== i))} aria-label={`Remove header ${r.name || i + 1}`}><Trash2 size={15} /></Button>
                </div>
                {problem && <p className="mt-1 text-xs text-danger-text">{problem}</p>}
              </li>
            );
          })}
        </ul>
      )}
      <Button type="button" variant="secondary" onClick={() => onChange([...rows, { name: "", value: "" }])} disabled={rows.length >= MAX_HEADERS}>
        <Plus size={15} aria-hidden /> Add a header
      </Button>
    </fieldset>
  );
}
