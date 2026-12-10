"use client";
// Admin view of any user's report (bot test, repo scan or website check).
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { RepoReportView } from "@/components/RepoReportView";
import { WebsiteReportView } from "@/components/WebsiteReportView";
import { ReportView } from "@/components/ReportView";
import { Alert, PageLoading } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import type { EvaluationReport, RepoReport, WebsiteReport } from "@/lib/types";

export default function AdminReportPage() {
  return (
    <Suspense fallback={<PageLoading />}>
      <AdminReport />
    </Suspense>
  );
}

function AdminReport() {
  const { user } = useRequireAuth();
  const { id } = useParams<{ id: string }>();
  const kind = useSearchParams().get("kind");
  const [report, setReport] = useState<EvaluationReport | RepoReport | WebsiteReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    const path = kind === "repo" ? `/admin/runs/${id}/repo-report` : kind === "website" ? `/admin/runs/${id}/website-report` : `/admin/runs/${id}/report`;
    api<EvaluationReport | RepoReport | WebsiteReport>(path).then(setReport).catch((e) => setError(errorMessage(e)));
  }, [user, id, kind]);

  const title = !report ? "Report" : "kind" in report && report.kind === "repo" ? report.repo_name
    : "kind" in report && report.kind === "website" ? report.site_name : (report as EvaluationReport).target_name;
  return (
    <div className="space-y-4">
      <Link href="/admin" className="inline-flex items-center gap-1.5 text-sm text-mist hover:text-ink"><ArrowLeft size={14} aria-hidden /> Control room</Link>
      <p className="eyebrow text-amber">Admin view · read only</p>
      <h1 className="font-display text-2xl font-semibold tracking-tight sm:text-3xl">{title}</h1>
      {error && <Alert>{error}</Alert>}
      {!report && !error && <PageLoading />}
      {report && ("kind" in report && report.kind === "repo" ? <RepoReportView report={report} />
        : "kind" in report && report.kind === "website" ? <WebsiteReportView report={report} actions={false} />
        : <ReportView report={report as EvaluationReport} />)}
    </div>
  );
}
