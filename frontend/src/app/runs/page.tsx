"use client";
// Evaluation history: every run, searchable and filterable on the client.
import { FlaskConical, Plus, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { RunTable } from "@/components/RunRows";
import { Alert, EmptyState, inputClass, LinkButton, PageHeader, PageLoading } from "@/components/ui";
import { useRequireAuth } from "@/lib/auth";
import { useRuns } from "@/lib/useRuns";

const STATUSES = ["RUNNING", "QUEUED", "COMPLETED", "PARTIAL", "FAILED", "ABORTED", "CANCELLED"];

export default function HistoryPage() {
  const { user } = useRequireAuth();
  const { runs, error } = useRuns(Boolean(user));
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [verdict, setVerdict] = useState("");

  const shown = useMemo(() => (runs ?? []).filter((r) =>
    (!q || `${r.target_name} ${r.target_url}`.toLowerCase().includes(q.toLowerCase())) &&
    (!status || r.status === status) &&
    (!verdict || (verdict === "none" ? !r.overall_verdict : r.overall_verdict === verdict)),
  ), [runs, q, status, verdict]);

  if (error) return <Alert>{error}</Alert>;
  if (!runs) return <PageLoading />;

  return (
    <div className="space-y-6">
      <PageHeader eyebrow="History" title="Evaluation history" intro={`${runs.length} evaluation${runs.length === 1 ? "" : "s"} on record.`}
        actions={<LinkButton href="/runs/new"><Plus size={16} aria-hidden /> New evaluation</LinkButton>} />
      {runs.length === 0 ? (
        <EmptyState icon={<FlaskConical size={28} />} title="Nothing on record yet" action={<LinkButton href="/runs/new">Start your first evaluation</LinkButton>}>
          Finished evaluations and their reports will be listed here.
        </EmptyState>
      ) : (
        <>
          <div className="flex flex-wrap gap-2" role="search">
            <label className="relative min-w-[14rem] flex-1 sm:max-w-sm">
              <span className="sr-only">Search by name or URL</span>
              <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
              <input className={`${inputClass} pl-9`} placeholder="Search name or URL" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
            <label>
              <span className="sr-only">Status</span>
              <select className={inputClass} value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">All statuses</option>
                {STATUSES.map((s) => <option key={s} value={s}>{s.toLowerCase()}</option>)}
              </select>
            </label>
            <label>
              <span className="sr-only">Verdict</span>
              <select className={inputClass} value={verdict} onChange={(e) => setVerdict(e.target.value)}>
                <option value="">All verdicts</option>
                <option value="PASS">PASS</option>
                <option value="FAIL">FAIL</option>
                <option value="none">No verdict</option>
              </select>
            </label>
          </div>
          <p className="text-xs text-faint" aria-live="polite">{shown.length} shown</p>
          {shown.length ? <RunTable runs={shown} /> : <EmptyState title="No matches">Try a different search or clear the filters.</EmptyState>}
        </>
      )}
    </div>
  );
}
