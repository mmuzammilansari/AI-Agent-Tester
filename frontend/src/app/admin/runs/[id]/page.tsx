"use client";
// Admin view of any user's report.
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ReportView } from "@/components/ReportView";
import { ArrowLeft } from "lucide-react";
import { Alert, PageLoading } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import type { EvaluationReport } from "@/lib/types";

export default function AdminReport() {
  const { user } = useRequireAuth();
  const { id } = useParams<{ id: string }>();
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user) api<EvaluationReport>(`/admin/runs/${id}/report`).then(setReport).catch((e) => setError(errorMessage(e)));
  }, [user, id]);

  return (
    <div className="space-y-4">
      <Link href="/admin" className="inline-flex items-center gap-1.5 text-sm text-mist hover:text-ink"><ArrowLeft size={14} aria-hidden /> Control room</Link>
      <p className="eyebrow text-amber">Admin view · read only</p>
      <h1 className="font-display text-2xl font-semibold tracking-tight sm:text-3xl">{report?.target_name ?? "Report"}</h1>
      {error && <Alert>{error}</Alert>}
      {!report && !error && <PageLoading />}
      {report && <ReportView report={report} />}
    </div>
  );
}
