"use client";
// Admin panel: overview numbers, all users (block/unblock), all runs (cancel, open report).
// Only accounts listed in ADMIN_EMAILS / ADMIN_UIDS (backend/.env) get data; others get 403.
import { Search, ShieldCheck } from "lucide-react";
import { motion } from "motion/react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, inputClass, PageHeader, PageLoading, pct, SectionTitle, StatTile, useConfirm, when } from "@/components/ui";
import { api, errorMessage, post } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { FINISHED, type AdminRun, type AdminStats, type AdminUser } from "@/lib/types";

type Tab = "overview" | "users" | "runs";

export default function AdminPage() {
  const { user, me } = useRequireAuth();
  const [tab, setTab] = useState<Tab>("overview");

  if (!user || !me) return <PageLoading />;
  if (!me.is_admin) {
    return (
      <EmptyState icon={<ShieldCheck size={28} />} title="Admins only">
        Your account isn&apos;t an admin. Admins are set with <code className="font-mono text-amber">ADMIN_EMAILS</code> in backend/.env.
      </EmptyState>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Control room"
        intro="Everything happening on this Probelab server."
        actions={
          <div role="tablist" aria-label="Admin sections" className="flex rounded-tile border border-line bg-lab-panel p-1 text-sm">
            {(["overview", "users", "runs"] as Tab[]).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                className={`relative rounded-sm px-4 py-1.5 capitalize transition ${tab === t ? "text-amber-ink" : "text-mist hover:text-ink"}`}>
                {tab === t && <motion.span layoutId="admin-tab" className="absolute inset-0 rounded-sm bg-amber" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
                <span className="relative font-semibold">{t}</span>
              </button>
            ))}
          </div>
        }
      />
      {tab === "overview" && <Overview />}
      {tab === "users" && <Users myUid={me.uid} />}
      {tab === "runs" && <Runs />}
    </div>
  );
}

function useLoad<T>(path: string, refreshMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [path]);
  useEffect(() => {
    load();
    if (!refreshMs) return;
    const t = setInterval(load, refreshMs);
    return () => clearInterval(t);
  }, [load, refreshMs]);
  return { data, error, load, setData };
}

// ------------------------------------------------------------------ overview
function Overview() {
  const { data: s, error } = useLoad<AdminStats>("/admin/stats", 10000);
  if (error) return <Alert>{error}</Alert>;
  if (!s) return <PageLoading />;
  const maxDay = Math.max(1, ...s.runs_per_day.map((d) => d.runs));
  const pass = s.verdicts.PASS ?? 0;
  const fail = s.verdicts.FAIL ?? 0;
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <StatTile label="Users" value={s.users} sub={`+${s.users_new_7d} this week`} />
        <StatTile label="Active today" value={s.users_active_24h} sub={`${s.users_blocked} blocked`} />
        <StatTile label="Evaluations" value={s.runs} sub={`${s.runs_24h} in the last 24 h`} />
        <StatTile label="Running now" value={s.runs_active} sub={`average score ${pct(s.average_score)}`} accent={s.runs_active > 0} />
      </div>

      <Card>
        <SectionTitle aside="last 14 days">Evaluations per day</SectionTitle>
        <div className="flex h-40 items-end gap-1.5 border-b border-line" aria-hidden>
          {s.runs_per_day.map((d) => (
            <div key={d.day} className="group flex h-full flex-1 flex-col items-center justify-end gap-1" title={`${d.day}: ${d.runs}`}>
              <span className="font-mono text-[10px] text-mist opacity-0 group-hover:opacity-100">{d.runs}</span>
              <div className="w-full rounded-t-[2px] bg-mist/80" style={{ height: `${(d.runs / maxDay) * 100}%`, minHeight: d.runs ? 4 : 1 }} />
            </div>
          ))}
        </div>
        <div className="mt-1 flex gap-1.5" aria-hidden>
          {s.runs_per_day.map((d) => <span key={d.day} className="flex-1 text-center font-mono text-[10px] text-faint">{d.day.slice(8)}</span>)}
        </div>
        <ul className="sr-only">{s.runs_per_day.map((d) => <li key={d.day}>{d.day}: {d.runs}</li>)}</ul>
      </Card>

      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <SectionTitle>Verdicts</SectionTitle>
          <div className="mt-2 flex h-3 overflow-hidden rounded-full bg-lab-raised">
            {pass + fail > 0 && <div className="bg-mist" style={{ width: `${(pass / (pass + fail)) * 100}%` }} />}
            {pass + fail > 0 && <div className="bg-danger" style={{ width: `${(fail / (pass + fail)) * 100}%` }} />}
          </div>
          <p className="mt-2 text-sm text-mist">✓ {pass} PASS · ✗ {fail} FAIL · {s.verdicts.none ?? 0} no verdict</p>
        </Card>
        <Breakdown title="Run status" data={s.runs_by_status} />
        <Breakdown title="Saved keys by provider" data={s.keys_by_provider} />
        <Breakdown title="Question writer used" data={s.generator_usage} />
        <Breakdown title="Judge used" data={s.judge_usage} />
      </div>
    </div>
  );
}

function Breakdown({ title, data }: { title: string; data: Record<string, number> }) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...entries.map(([, n]) => n));
  return (
    <Card>
      <SectionTitle>{title}</SectionTitle>
      {entries.length === 0 ? <p className="text-sm text-faint">Nothing yet</p> : (
        <div className="mt-3 space-y-2">
          {entries.map(([k, n]) => (
            <div key={k} className="grid grid-cols-12 items-center gap-2 text-sm">
              <span className="col-span-4 truncate font-mono text-xs text-mist">{k}</span>
              <div className="col-span-6 h-2 rounded-full bg-lab-raised">
                <div className="h-2 rounded-full bg-mist/80" style={{ width: `${(n / max) * 100}%` }} />
              </div>
              <span className="col-span-2 text-right font-mono tabular-nums">{n}</span>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------ users
function Users({ myUid }: { myUid: string }) {
  const { data, error, setData } = useLoad<AdminUser[]>("/admin/users");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const confirm = useConfirm();

  async function toggle(u: AdminUser) {
    const blocking = !u.disabled;
    if (blocking && !(await confirm({ title: `Block ${u.email ?? u.uid}?`, body: "They are signed out of everything and their running evaluations stop. You can unblock them later.", confirm: "Block user", danger: true }))) return;
    setBusy(u.uid);
    setMsg(null);
    try {
      const updated = await post<AdminUser>(`/admin/users/${encodeURIComponent(u.uid)}/block`, { blocked: blocking });
      setData((list) => list?.map((x) => (x.uid === u.uid ? updated : x)) ?? null);
    } catch (e) {
      setMsg(errorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  if (error) return <Alert>{error}</Alert>;
  if (!data) return <PageLoading />;
  const shown = data.filter((u) => `${u.email} ${u.display_name} ${u.uid}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="space-y-4">
      <label className="relative block max-w-sm" role="search">
        <span className="sr-only">Search users</span>
        <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
        <input className={`${inputClass} pl-9`} placeholder="Search by email, name or uid" value={q} onChange={(e) => setQ(e.target.value)} />
      </label>
      {msg && <Alert>{msg}</Alert>}
      <div className="overflow-x-auto rounded-panel border border-line">
        <table className="w-full text-sm">
          <thead className="bg-lab-panel text-left font-mono text-[11px] uppercase tracking-wider text-faint">
            <tr>
              <th className="px-5 py-3">User</th>
              <th className="px-3 py-3">Signed in with</th>
              <th className="px-3 py-3">Keys</th>
              <th className="px-3 py-3 text-right">Tests</th>
              <th className="px-3 py-3">Last seen</th>
              <th className="px-5 py-3 text-right"></th>
            </tr>
          </thead>
          <tbody>
            {shown.map((u) => (
              <tr key={u.uid} className={`border-t border-line ${u.disabled ? "bg-danger/10" : ""}`}>
                <td className="px-5 py-3">
                  <div className="font-medium">{u.display_name || u.email || u.uid}</div>
                  <div className="text-xs text-faint">{u.email} · joined {when(u.created_at)}</div>
                </td>
                <td className="px-3 py-3 text-mist">{u.provider?.replace(".com", "") ?? "-"}</td>
                <td className="px-3 py-3 text-mist">{u.key_providers.join(", ") || "-"}</td>
                <td className="px-3 py-3 text-right">
                  <span className="font-medium">{u.runs}</span>
                  <div className="text-xs text-faint">{u.runs_24h} today</div>
                </td>
                <td className="px-3 py-3 text-mist">{when(u.last_login_at)}</td>
                <td className="px-5 py-3 text-right">
                  {u.uid === myUid ? <span className="text-xs text-faint">you</span> : (
                    <Button variant={u.disabled ? "secondary" : "danger"} onClick={() => toggle(u)} disabled={busy === u.uid}>
                      {u.disabled ? "Unblock" : "Block"}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ runs
const STATUSES = ["", "RUNNING", "QUEUED", "COMPLETED", "PARTIAL", "FAILED", "ABORTED", "CANCELLED"];

function Runs() {
  const [status, setStatus] = useState("");
  const { data, error, load } = useLoad<AdminRun[]>(`/admin/runs${status ? `?status_filter=${status}` : ""}`, 5000);
  const [msg, setMsg] = useState<string | null>(null);
  const confirm = useConfirm();

  async function cancel(r: AdminRun) {
    if (!(await confirm({ title: `Stop ${r.email ?? r.uid}'s evaluation?`, body: `The evaluation of ${r.target_name} stops after its current step.`, confirm: "Stop", danger: true }))) return;
    try {
      await post(`/admin/runs/${r.run_id}/cancel`);
      await load();
    } catch (e) {
      setMsg(errorMessage(e));
    }
  }

  if (error) return <Alert>{error}</Alert>;
  return (
    <div className="space-y-4">
      <select aria-label="Filter by status" className={`${inputClass} max-w-xs`} value={status} onChange={(e) => setStatus(e.target.value)}>
        {STATUSES.map((s) => <option key={s} value={s}>{s || "All statuses"}</option>)}
      </select>
      {msg && <Alert>{msg}</Alert>}
      {!data ? <PageLoading /> : (
        <div className="overflow-x-auto rounded-panel border border-line">
          <table className="w-full text-sm">
            <thead className="bg-lab-panel text-left font-mono text-[11px] uppercase tracking-wider text-faint">
              <tr>
                <th className="px-5 py-3">Chatbot</th>
                <th className="px-3 py-3">User</th>
                <th className="px-3 py-3">Status</th>
                <th className="px-3 py-3">Verdict</th>
                <th className="px-3 py-3">Models</th>
                <th className="px-3 py-3">Started</th>
                <th className="px-5 py-3"></th>
              </tr>
            </thead>
            <tbody>
              {data.length === 0 && (
                <tr><td colSpan={7} className="px-5 py-8 text-center text-faint">No tests</td></tr>
              )}
              {data.map((r) => (
                <tr key={r.run_id} className="border-t border-line">
                  <td className="px-5 py-3">
                    <div className="font-medium">{r.target_name}{r.deleted && <span className="ml-1 text-xs text-faint">(deleted)</span>}</div>
                    <div className="max-w-[14rem] truncate text-xs text-faint">{r.target_url}</div>
                  </td>
                  <td className="px-3 py-3 text-mist">{r.email ?? r.uid}</td>
                  <td className="px-3 py-3">
                    <Badge value={r.status} />
                    {r.error && <div className="mt-1 max-w-[12rem] truncate text-xs text-danger-text" title={r.error}>{r.error}</div>}
                  </td>
                  <td className="px-3 py-3">
                    {r.overall_verdict ? <><Badge value={r.overall_verdict} /> <span className="text-xs">{pct(r.overall_score)}</span></> : "-"}
                  </td>
                  <td className="px-3 py-3 text-xs text-faint">{r.kind === "repo" ? `repo scan${r.generator_provider !== "none" ? ` + ${r.generator_provider}` : ""}` : r.kind === "website" ? "website check" : `${r.generator_provider} / ${r.judge_provider}`}</td>
                  <td className="px-3 py-3 text-mist">{when(r.created_at)}</td>
                  <td className="px-5 py-3 text-right">
                    {!FINISHED.includes(r.status) ? (
                      <Button variant="danger" onClick={() => cancel(r)}>Stop</Button>
                    ) : r.overall_verdict && !r.deleted ? (
                      <Link href={`/admin/runs/${r.run_id}${r.kind !== "bot" ? `?kind=${r.kind}` : ""}`} className="font-medium text-amber hover:underline">Report</Link>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
