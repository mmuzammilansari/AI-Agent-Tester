"use client";
// API keys: the step-by-step "get a key" tutorial for each provider (from GET /providers),
// plus save / test / delete. The key itself never comes back from the server: only "••••abcd".
import { CheckCircle2, ChevronDown, ExternalLink, Lightbulb, ShieldCheck } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Field, inputClass, PageHeader, PageLoading, useConfirm, when } from "@/components/ui";
import { api, del, errorMessage, post, put } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import type { KeyCheck, ProviderId, ProviderInfo, StoredKey } from "@/lib/types";

export default function KeysPage() {
  const { user } = useRequireAuth();
  const [providers, setProviders] = useState<ProviderInfo[] | null>(null);
  const [keys, setKeys] = useState<StoredKey[]>([]);
  const [open, setOpen] = useState<ProviderId | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [p, k] = await Promise.all([api<ProviderInfo[]>("/providers", {}, false), api<StoredKey[]>("/keys")]);
      setProviders(p);
      setKeys(k);
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  if (!user || (!providers && !error)) return <PageLoading />;

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Settings"
        title="API keys"
        intro="The agents run on your own LLM key. One is enough; two different providers are best, so the judge never grades questions written by its own model."
      />
      <div className="flex items-start gap-3 rounded-panel border border-line bg-lab-panel p-4 text-sm text-mist">
        <ShieldCheck size={18} className="mt-0.5 shrink-0 text-mist" aria-hidden />
        <p>Keys are encrypted (Fernet) before they are stored and are never sent back to the browser. You will only ever see the last four characters.</p>
      </div>
      {error && <Alert>{error}</Alert>}
      <div className="space-y-3">
        {providers?.map((p) => (
          <ProviderCard
            key={p.id}
            info={p}
            stored={keys.find((k) => k.provider === p.id)}
            open={open === p.id}
            onToggle={() => setOpen(open === p.id ? null : p.id)}
            onChanged={load}
          />
        ))}
      </div>
    </div>
  );
}

function ProviderCard({
  info, stored, open, onToggle, onChanged,
}: {
  info: ProviderInfo;
  stored?: StoredKey;
  open: boolean;
  onToggle: () => void;
  onChanged: () => Promise<void>;
}) {
  const [key, setKey] = useState("");
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState<"save" | "test" | "delete" | null>(null);
  const [msg, setMsg] = useState<{ kind: "error" | "success" | "warning"; text: string } | null>(null);
  const confirm = useConfirm();

  async function save() {
    setBusy("save");
    setMsg(null);
    try {
      const r = await put<{ key: StoredKey; check: KeyCheck | null }>(`/keys/${info.id}`, {
        api_key: key.trim(),
        model: model.trim() || null,
      });
      setKey("");
      setMsg({
        kind: r.check?.status === "valid" || r.check?.status === "format_only" ? "success" : "warning",
        text: `Saved ${r.key.masked}, model ${r.key.model}. ${r.check?.message ?? ""}`,
      });
      await onChanged();
    } catch (e) {
      setMsg({ kind: "error", text: errorMessage(e) });
    } finally {
      setBusy(null);
    }
  }

  async function test() {
    setBusy("test");
    setMsg(null);
    try {
      const r = await post<KeyCheck>(`/keys/${info.id}/test`);
      const ok = r.status === "valid" || r.status === "format_only";
      setMsg({ kind: ok ? "success" : "error", text: `${r.status}: ${r.message}` });
    } catch (e) {
      setMsg({ kind: "error", text: errorMessage(e) });
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    if (!(await confirm({ title: `Delete your ${info.name} key?`, body: "New evaluations that use this provider will not start until you add a key again.", confirm: "Delete key", danger: true }))) return;
    setBusy("delete");
    try {
      await del(`/keys/${info.id}`);
      setMsg(null);
      await onChanged();
    } catch (e) {
      setMsg({ kind: "error", text: errorMessage(e) });
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className={`rounded-panel border transition ${open ? "border-line-strong bg-lab-panel" : "border-line bg-lab-panel/60"}`} aria-labelledby={`p-${info.id}`}>
      <button onClick={onToggle} aria-expanded={open} className="flex w-full flex-wrap items-center gap-4 p-4 text-left sm:p-5">
        <span className="grid h-10 w-10 place-items-center rounded-tile bg-lab-raised font-display text-sm font-semibold text-mist" aria-hidden>
          {info.name.slice(0, 2)}
        </span>
        <span className="min-w-0 flex-1">
          <span id={`p-${info.id}`} className="block font-display font-semibold text-ink">{info.name}</span>
          <span className="block text-sm text-faint">{info.free}</span>
        </span>
        {stored ? (
          <span className="inline-flex items-center gap-1.5 rounded-sm border border-mist/40 px-2 py-1 font-mono text-[11px] text-mist">
            <CheckCircle2 size={13} aria-hidden /> {stored.masked} · {stored.model}
          </span>
        ) : (
          <span className="rounded-sm border border-line-strong px-2 py-1 font-mono text-[11px] text-faint">NOT ADDED</span>
        )}
        <ChevronDown size={18} className={`text-faint transition ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.22 }} className="overflow-hidden">
            <div className="grid gap-8 border-t border-line p-5 md:grid-cols-2">
              <div>
                <h3 className="eyebrow text-faint">How to get a {info.name} key</h3>
                <ol className="mt-3 space-y-2.5 text-sm text-mist">
                  {info.steps.map((s, n) => (
                    <li key={s} className="flex gap-3">
                      <span className="grid h-5 w-5 shrink-0 place-items-center rounded-sm bg-lab-raised font-mono text-[11px] text-ink">{n + 1}</span>
                      <span>{s}</span>
                    </li>
                  ))}
                </ol>
                <a href={info.key_url} target="_blank" rel="noopener noreferrer" className="mt-4 inline-flex items-center gap-1.5 text-sm font-semibold text-amber hover:underline">
                  Open the {info.name} key page <ExternalLink size={13} aria-hidden /><span className="sr-only">(opens in a new tab)</span>
                </a>
                {info.tip && (
                  <p className="mt-4 flex gap-2 rounded-tile border border-amber/30 bg-amber/5 p-3 text-xs text-mist">
                    <Lightbulb size={14} className="mt-0.5 shrink-0 text-amber" aria-hidden /> {info.tip}
                  </p>
                )}
              </div>
              <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (key.trim()) save(); }}>
                <Field label={stored ? "Replace key" : "API key"} hint={info.key_prefix ? `Starts with ${info.key_prefix}` : undefined}>
                  <input type="password" autoComplete="off" spellCheck={false} className={inputClass} value={key} onChange={(e) => setKey(e.target.value)} placeholder="Paste your key" />
                </Field>
                <Field label="Model (optional)" hint={`Empty = ${info.default_model}, or the best one your key can use`}>
                  <input className={inputClass} list={`models-${info.id}`} value={model} onChange={(e) => setModel(e.target.value)} placeholder={info.default_model} />
                  <datalist id={`models-${info.id}`}>
                    {[info.default_model, ...info.other_models].map((m) => <option key={m} value={m} />)}
                  </datalist>
                </Field>
                <div className="flex flex-wrap gap-2">
                  <Button type="submit" disabled={!key.trim() || busy !== null}>{busy === "save" ? "Checking…" : "Save key"}</Button>
                  {stored && (
                    <>
                      <Button type="button" variant="secondary" onClick={test} disabled={busy !== null}>{busy === "test" ? "Testing…" : "Test key"}</Button>
                      <Button type="button" variant="danger" onClick={remove} disabled={busy !== null}>Delete</Button>
                    </>
                  )}
                </div>
                {stored && <p className="text-xs text-faint">Last updated {when(stored.updated_at)}</p>}
                {msg && <Alert kind={msg.kind}>{msg.text}</Alert>}
              </form>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
