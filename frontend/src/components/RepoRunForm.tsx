"use client";
// "Evaluate repo": scan a GitHub/GitLab/Bitbucket repo or an uploaded ZIP (Chunk 13).
// No LLM key and no bot token are needed. A token is only for private repos, and the ZIP
// option needs no token at all. The server checks everything again.
import { FileArchive, FolderGit2, GitBranch, KeyRound, Rocket, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Alert, Button, Card, Field, inputClass, PageHeader } from "@/components/ui";
import { api, errorMessage, post, postForm } from "@/lib/api";
import type { ProviderId, ProviderInfo, RepoRunConfig, RunRecord, StoredKey } from "@/lib/types";

const REPO_URL = /^https:\/\/(github\.com|gitlab\.com|bitbucket\.org)\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+?(\.git)?\/?$/;
const MAX_ZIP_MB = 200;

const CHECKS: [string, string][] = [
  ["Security", "Leaked API keys and passwords, eval/exec, SQL injection, shell=True, TLS off, user text in the system prompt, LLM keys in the browser."],
  ["Code quality", "Complex and very long functions, swallowed errors, dead code, TODOs, debug prints."],
  ["Dependencies", "Exact versions from lock files checked against the osv.dev vulnerability database (deep scan)."],
  ["Project setup", "README, tests, CI, Dockerfile, .env.example, and chat endpoints you can then test live."],
];

export function RepoRunForm() {
  const router = useRouter();
  const [source, setSource] = useState<"github" | "upload">("github");
  const [url, setUrl] = useState("");
  const [branch, setBranch] = useState("");
  const [token, setToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [depth, setDepth] = useState<"quick" | "deep">("deep");
  const [review, setReview] = useState<ProviderId | "">("");
  const [authorized, setAuthorized] = useState(false);
  const [keys, setKeys] = useState<StoredKey[]>([]);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);

  useEffect(() => {
    Promise.all([api<StoredKey[]>("/keys"), api<ProviderInfo[]>("/providers", {}, false)])
      .then(([k, p]) => { setKeys(k); setProviders(p); })
      .catch(() => { /* keys are optional here */ });
  }, []);

  const nameOf = (id: string) => providers.find((p) => p.id === id)?.name ?? id;
  const urlOk = REPO_URL.test(url.trim());
  const fileOk = file !== null && file.name.toLowerCase().endsWith(".zip") && file.size <= MAX_ZIP_MB * 1024 * 1024;
  const ready = authorized && (source === "github" ? urlOk : fileOk) && !busy;

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      let run: RunRecord;
      if (source === "github") {
        const body: RepoRunConfig = {
          repo_url: url.trim(), branch: branch.trim() || null, github_token: token.trim() || null,
          depth, review_provider: depth === "deep" ? review || null : null, authorized,
        };
        run = await post<RunRecord>("/repo-runs", body);
      } else {
        const form = new FormData();
        form.append("file", file as File);
        form.append("depth", depth);
        form.append("review_provider", depth === "deep" ? review : "");
        form.append("authorized", String(authorized));
        run = await postForm<RunRecord>("/repo-runs/upload", form);
      }
      router.push(`/runs/${run.run_id}`);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="New evaluation"
        title="Evaluate a code repository"
        intro="Paste a repo link (or upload a ZIP). The code is scanned, scored and deleted. No API key or bot login is needed."
      />

      <div className="grid gap-6 lg:grid-cols-[1.5fr_1fr]">
        <form onSubmit={start} className="min-w-0 space-y-4">
          <Card className="space-y-5">
            <div role="radiogroup" aria-label="Where is the code?" className="grid grid-cols-2 gap-2">
              {([["github", "Repo link", <FolderGit2 key="g" size={16} aria-hidden />], ["upload", "Upload ZIP", <FileArchive key="z" size={16} aria-hidden />]] as const).map(([v, label, icon]) => (
                <button key={v} type="button" role="radio" aria-checked={source === v} onClick={() => setSource(v)}
                  className={`flex items-center justify-center gap-2 rounded-tile border px-3 py-2.5 text-sm font-semibold transition ${source === v ? "border-amber bg-amber/10 text-amber" : "border-line-strong text-mist hover:text-ink"}`}>
                  {icon} {label}
                </button>
              ))}
            </div>

            {source === "github" ? (
              <>
                <Field label="Repository link" hint="Public repos need nothing else. GitHub, GitLab or Bitbucket."
                  error={touched && !urlOk ? "Use a link like https://github.com/owner/repo" : null}>
                  <input className={`${inputClass} font-mono`} value={url} onChange={(e) => setUrl(e.target.value)}
                    placeholder="https://github.com/owner/repo" autoComplete="off" spellCheck={false} />
                </Field>
                <div className="grid gap-4 md:grid-cols-2">
                  <Field label="Branch" hint="Empty = the default branch.">
                    <div className="relative">
                      <GitBranch size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
                      <input className={`${inputClass} pl-8 font-mono`} value={branch} maxLength={100} onChange={(e) => setBranch(e.target.value)} placeholder="main" />
                    </div>
                  </Field>
                  <div>
                    {!showToken ? (
                      <button type="button" onClick={() => setShowToken(true)} className="mt-7 inline-flex items-center gap-1.5 text-sm font-semibold text-amber hover:underline">
                        <KeyRound size={14} aria-hidden /> Private repo? Add a token
                      </button>
                    ) : (
                      <Field label="Access token (private repos only)" hint="Read-only, this repo only. Saved encrypted for Run again; deleted with the run.">
                        <input type="password" autoComplete="off" className={`${inputClass} font-mono`} value={token} onChange={(e) => setToken(e.target.value)} placeholder="github_pat_…" />
                      </Field>
                    )}
                  </div>
                </div>
                {showToken && (
                  <p className="rounded-tile border border-line bg-lab-deep/60 p-3 text-xs text-mist">
                    GitHub: Settings → Developer settings → Fine-grained tokens → Generate. Repository access: <em>Only select repositories</em> (this one),
                    permission <strong className="text-ink">Contents: Read-only</strong>, short expiry. Don&apos;t want to share any token?{" "}
                    <button type="button" className="font-semibold text-amber underline" onClick={() => setSource("upload")}>Upload a ZIP instead</button>.
                  </p>
                )}
              </>
            ) : (
              <Field label="ZIP of the source code" hint={`Up to ${MAX_ZIP_MB} MB. Leave out node_modules, .venv and build output. On GitHub: Code → Download ZIP.`}
                error={touched && !fileOk ? (file ? "Choose a .zip file under the size limit." : "Choose a .zip file.") : null}>
                <input type="file" accept=".zip,application/zip" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className={`${inputClass} file:mr-3 file:rounded-sm file:border-0 file:bg-lab-raised file:px-3 file:py-1 file:text-ink`} />
              </Field>
            )}

            <fieldset>
              <legend className="mb-1.5 text-sm font-semibold text-ink">Scan depth</legend>
              <div className="grid gap-2 md:grid-cols-2">
                {([["quick", "Quick", "Secrets, security and quality. No network, about 10 s."],
                   ["deep", "Deep", "Adds known-vulnerability lookup for dependencies and the optional AI review."]] as const).map(([v, label, text]) => (
                  <label key={v} className={`flex cursor-pointer gap-3 rounded-tile border p-3 text-sm transition ${depth === v ? "border-amber bg-amber/5" : "border-line-strong hover:border-mist/60"}`}>
                    <input type="radio" name="depth" value={v} checked={depth === v} onChange={() => setDepth(v)} className="mt-0.5 accent-[var(--lab-amber)]" />
                    <span><strong className="text-ink">{label}</strong><span className="mt-0.5 block text-xs text-mist">{text}</span></span>
                  </label>
                ))}
              </div>
            </fieldset>

            <Field label="AI code review (optional)" hint={keys.length
              ? "Uses one of your saved keys to summarise the project and comment on key files. Every comment must quote real code, or it is dropped. It never changes the score."
              : <>Off. To get AI comments, <Link href="/keys" className="underline">save a key</Link> first. The scan works without it.</>}>
              <select className={inputClass} value={review} onChange={(e) => setReview(e.target.value as ProviderId | "")} disabled={depth === "quick" || keys.length === 0}>
                <option value="">Off (static checks only, no key used)</option>
                {keys.map((k) => <option key={k.provider} value={k.provider}>{nameOf(k.provider)} · {k.model}</option>)}
              </select>
            </Field>

            <label className="flex items-start gap-3 rounded-tile border border-amber/40 bg-amber/5 p-4 text-sm">
              <input type="checkbox" checked={authorized} onChange={(e) => setAuthorized(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[var(--lab-amber)]" />
              <span className="text-mist"><strong className="text-ink">I own this code or may scan it.</strong> The code is copied to the server only for the scan and deleted right after.</span>
            </label>

            {error && <Alert>{error}</Alert>}
          </Card>
          <div className="flex justify-end">
            <Button type="submit" disabled={!ready}>
              <Rocket size={15} aria-hidden /> {busy ? (source === "upload" ? "Uploading…" : "Starting…") : "Start the scan"}
            </Button>
          </div>
        </form>

        <aside className="space-y-4 lg:sticky lg:top-6 lg:self-start">
          <Card>
            <p className="eyebrow mb-3 text-faint">What gets checked</p>
            <dl className="space-y-3 text-sm">
              {CHECKS.map(([k, v]) => (
                <div key={k}><dt className="font-semibold text-ink">{k}</dt><dd className="mt-0.5 text-xs text-mist">{v}</dd></div>
              ))}
            </dl>
          </Card>
          <Card>
            <p className="eyebrow mb-2 flex items-center gap-1.5 text-faint"><ShieldCheck size={13} aria-hidden /> Privacy</p>
            <ul className="list-disc space-y-1.5 pl-4 text-xs text-mist">
              <li>No LLM key and no bot token needed for the scan.</li>
              <li>Found secrets are masked in the report (first 4 characters only).</li>
              <li>The code is deleted after the scan, also if it fails.</li>
              <li>Only package names and versions go to osv.dev, never code.</li>
            </ul>
          </Card>
        </aside>
      </div>
    </div>
  );
}
