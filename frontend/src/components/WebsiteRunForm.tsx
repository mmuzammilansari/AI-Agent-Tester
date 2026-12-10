"use client";
// "Evaluate website" (Chunk 14): give any URL. The tester looks for a chatbot on the page and
// scores the site on content, trust, accessibility, security and speed. No key, no token.
// The server checks everything again (authorized box, SSRF guard, limits).
import { Bot, Globe, MessageSquareText, Rocket, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Alert, Button, Card, Field, inputClass, PageHeader } from "@/components/ui";
import { ApiError, errorMessage, post } from "@/lib/api";
import type { RunRecord, WebsiteRunConfig } from "@/lib/types";

const CHECKS: [string, string][] = [
  ["Chatbot", "Intercom, Drift, Tidio, Crisp, HubSpot, Zendesk, LiveChat, Botpress, Dialogflow and more, or a home-made chat. If one is found, its API is filled in for a full bot test."],
  ["Content clarity", "Title, description, one clear headline, a call to action, reading level, mobile viewport."],
  ["Trust signals", "HTTPS, contact details, privacy policy, terms, About page, broken links."],
  ["Accessibility", "axe-core rules on the real page: alt text, labels, button names, colour contrast, plus a keyboard Tab test."],
  ["Security surface", "Public .env / .git / backups, directory listings, security headers, cookie flags, mixed content, API keys in the JavaScript."],
  ["Performance", "Lighthouse-style lab numbers: first and largest paint, layout shift, page weight, render-blocking files."],
];

/** Same rules as the backend's normalize_site_url, so the button only lights up for a real address. */
export function siteUrlOk(raw: string): boolean {
  const v = raw.trim();
  if (!v) return false;
  try {
    const u = new URL(v.includes("://") ? v : `https://${v}`);
    return (u.protocol === "https:" || u.protocol === "http:") && !u.username && !u.password &&
      (u.hostname.includes(".") || u.hostname === "localhost");
  } catch {
    return false;
  }
}

export function WebsiteRunForm() {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [depth, setDepth] = useState<"quick" | "deep">("deep");
  const [probe, setProbe] = useState(true);
  const [authorized, setAuthorized] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const urlOk = siteUrlOk(url);
  const ready = authorized && urlOk && !busy;

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      const body: WebsiteRunConfig = { url: url.trim(), depth, chat_probe: depth === "deep" && probe, authorized };
      const run = await post<RunRecord>("/website-runs", body);
      router.push(`/runs/${run.run_id}`);
    } catch (err) {
      // 404 here means the backend is older than this page (no /website-runs yet), not the site
      setError(err instanceof ApiError && err.status === 404
        ? "The backend doesn't have website checks yet (it is running an older version). Redeploy the backend (Railway → backend → Deployments) or restart it locally, then try again."
        : errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="New evaluation"
        title="Evaluate a website"
        intro="Paste any web address. If the site has a chatbot, we find it and set up the bot test for you. Either way you get a PASS/FAIL report on the website itself. No API key or login needed."
      />

      <div className="grid gap-6 lg:grid-cols-[1.5fr_1fr]">
        <form onSubmit={start} className="min-w-0 space-y-4">
          <Card className="space-y-5">
            <Field label="Website address" hint="The page where the chat lives, usually the home page."
              error={touched && !urlOk ? "Use a full address like https://example.com" : null}>
              <div className="relative">
                <Globe size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
                <input className={`${inputClass} pl-9 font-mono`} value={url} onChange={(e) => setUrl(e.target.value)} inputMode="url"
                  placeholder="https://example.com" autoComplete="off" spellCheck={false} />
              </div>
            </Field>

            <fieldset>
              <legend className="mb-1.5 text-sm font-semibold text-ink">Scan depth</legend>
              <div className="grid gap-2 md:grid-cols-2">
                {([["quick", "Quick", "The start page only. About 10-20 s."],
                   ["deep", "Deep", "Up to 8 pages, link check, more exposed-file probes, and the chat probe. About 30-60 s."]] as const).map(([v, label, text]) => (
                  <label key={v} className={`flex cursor-pointer gap-3 rounded-tile border p-3 text-sm transition ${depth === v ? "border-amber bg-amber/5" : "border-line-strong hover:border-mist/60"}`}>
                    <input type="radio" name="depth" value={v} checked={depth === v} onChange={() => setDepth(v)} className="mt-0.5 accent-[var(--lab-amber)]" />
                    <span><strong className="text-ink">{label}</strong><span className="mt-0.5 block text-xs text-mist">{text}</span></span>
                  </label>
                ))}
              </div>
            </fieldset>

            <label className={`flex items-start gap-3 rounded-tile border border-line p-4 text-sm ${depth === "quick" ? "opacity-60" : ""}`}>
              <input type="checkbox" checked={depth === "deep" && probe} disabled={depth === "quick"} onChange={(e) => setProbe(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[var(--lab-amber)]" />
              <span className="text-mist">
                <strong className="flex items-center gap-1.5 text-ink"><MessageSquareText size={14} aria-hidden /> Say &quot;Hi&quot; to the chat</strong>
                If a chat box is found, type one short greeting into it and watch which API it calls. That is how the endpoint and the
                request / response fields get filled in for you. Nothing else is sent.
              </span>
            </label>

            <label className="flex items-start gap-3 rounded-tile border border-amber/40 bg-amber/5 p-4 text-sm">
              <input type="checkbox" checked={authorized} onChange={(e) => setAuthorized(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[var(--lab-amber)]" />
              <span className="text-mist"><strong className="text-ink">I own this website or have permission to test it.</strong> The scan only reads public pages (and sends one chat greeting if allowed above). It never logs in or submits forms.</span>
            </label>

            {error && <Alert>{error}</Alert>}
          </Card>
          <div className="flex justify-end">
            <Button type="submit" disabled={!ready}>
              <Rocket size={15} aria-hidden /> {busy ? "Starting…" : "Check the website"}
            </Button>
          </div>
        </form>

        <aside className="space-y-4 lg:sticky lg:top-6 lg:self-start">
          <Card>
            <p className="eyebrow mb-3 text-faint">What gets checked</p>
            <dl className="space-y-3 text-sm">
              {CHECKS.map(([k, v]) => (
                <div key={k}><dt className="flex items-center gap-1.5 font-semibold text-ink">{k === "Chatbot" && <Bot size={14} aria-hidden />}{k}</dt><dd className="mt-0.5 text-xs text-mist">{v}</dd></div>
              ))}
            </dl>
          </Card>
          <Card>
            <p className="eyebrow mb-2 flex items-center gap-1.5 text-faint"><ShieldCheck size={13} aria-hidden /> Safe by design</p>
            <ul className="list-disc space-y-1.5 pl-4 text-xs text-mist">
              <li>Read-only: GET requests to public pages, no logins, no form posts.</li>
              <li>Private and local addresses are blocked, also after redirects.</li>
              <li>Keys found in the site&apos;s files are masked in the report.</li>
              <li>No LLM key is used. Testing a bot that is found uses your saved keys only when you start that test.</li>
            </ul>
          </Card>
        </aside>
      </div>
    </div>
  );
}
