"use client";
// Overview: real numbers from your runs, a miniature lab that mirrors any running evaluation,
// recent runs, score history and quick actions.
import { ArrowRight, FlaskConical, FolderGit2, Globe, KeyRound, Plus, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { AnimatedNumber } from "@/components/AnimatedNumber";
import { Arena } from "@/components/lab/Arena";
import { RunTable } from "@/components/RunRows";
import { ScoreChart } from "@/components/ScoreChart";
import { Alert, Card, EmptyState, LinkButton, PageHeader, PageLoading, SectionTitle, StatTile } from "@/components/ui";
import { arenaState, AGENT_BY_ID, agentForStage, STAGE_ORDER, STAGE_TEXT } from "@/lib/agents";
import { api, errorMessage } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { FINISHED, type StoredKey } from "@/lib/types";
import { useRuns } from "@/lib/useRuns";

export default function Dashboard() {
  const { user } = useRequireAuth();
  const { runs, error } = useRuns(Boolean(user));
  const [keys, setKeys] = useState<StoredKey[] | null>(null);
  const [keyError, setKeyError] = useState<string | null>(null);

  useEffect(() => {
    if (user) api<StoredKey[]>("/keys").then(setKeys).catch((e) => setKeyError(errorMessage(e)));
  }, [user]);

  // The 3D lab mirrors bot runs; a running repo scan or website check is shown as a card instead.
  const live = runs?.find((r) => !FINISHED.includes(r.status) && r.kind === "bot") ?? null;
  const liveRepo = runs?.find((r) => !FINISHED.includes(r.status) && r.kind !== "bot") ?? null;
  const arena = useMemo(
    () => live
      ? arenaState({ stage: live.stage, status: live.status, stepsDone: live.progress.steps_done ?? [] })
      : arenaState({ stage: null, status: "CANCELLED", stepsDone: [] }),
    [live],
  );

  if (error || keyError) return <Alert>{error ?? keyError}</Alert>;
  if (!runs || !keys) return <PageLoading />;

  const finished = runs.filter((r) => r.overall_verdict);
  const passes = finished.filter((r) => r.overall_verdict === "PASS").length;
  const scored = runs.filter((r) => r.overall_score !== null);
  const avg = scored.length ? scored.reduce((s, r) => s + (r.overall_score ?? 0), 0) / scored.length : null;
  const first = user?.displayName?.split(" ")[0];
  const repoScans = runs.filter((r) => r.kind === "repo").length;

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Overview"
        title={first ? `Welcome back, ${first}.` : "Welcome back."}
        intro="Every evaluation here is private to your account."
        actions={
          <>
            <LinkButton href="/runs/new?mode=website" variant="secondary"><Globe size={16} aria-hidden /> Check a website</LinkButton>
            <LinkButton href="/runs/new?mode=repo" variant="secondary"><FolderGit2 size={16} aria-hidden /> Scan a repo</LinkButton>
            <LinkButton href="/runs/new"><Plus size={16} aria-hidden /> New evaluation</LinkButton>
          </>
        }
      />

      {keys.length === 0 && (
        <Alert kind="warning">
          Bot tests run on your own LLM key. <Link href="/keys" className="font-semibold underline underline-offset-2">Add one first</Link>: Groq and Gemini give free keys in about a minute.
          {" "}Repo scans need no key: <Link href="/runs/new?mode=repo" className="font-semibold underline underline-offset-2">scan a repo</Link>.
        </Alert>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile label="Evaluations" value={<AnimatedNumber value={runs.length} />} sub={`${finished.length} with a verdict${repoScans ? ` · ${repoScans} repo scan${repoScans === 1 ? "" : "s"}` : ""}`} />
        <StatTile label="Pass rate" value={finished.length ? <AnimatedNumber value={(passes / finished.length) * 100} format={(n) => `${Math.round(n)}%`} /> : "–"} sub={`${passes} PASS · ${finished.length - passes} FAIL`} />
        <StatTile label="Average score" value={avg === null ? "–" : <AnimatedNumber value={avg * 100} format={(n) => `${Math.round(n)}%`} />} sub="across scored runs" />
        <StatTile label="Running now" value={live || liveRepo ? 1 : 0} sub={(live ?? liveRepo)?.progress.stage_label ?? "Lab is idle"} accent={Boolean(live || liveRepo)} />
      </div>

      <div className="grid gap-6 [&>*]:min-w-0 xl:grid-cols-[1.35fr_1fr]">
        <Card flush>
          <div className="px-5 pt-5">
            <SectionTitle aside={live ? <Link href={`/runs/${live.run_id}`} className="text-amber underline-offset-2 hover:underline">Open live arena</Link> : null}>Laboratory</SectionTitle>
          </div>
          <div className="p-3 pt-0">
            <Arena
              arena={arena}
              mode={live ? "live" : "idle"}
              label={live ? `Live evaluation of ${live.target_name}: ${live.progress.stage_label}` : "The laboratory is idle"}
              className="h-[300px] sm:h-[340px]"
              labels={live ? "active" : false}
              controls={false}
              compact
            />
          </div>
        </Card>

        <Card>
          <SectionTitle>Agent activity</SectionTitle>
          {live ? (
            <ol className="space-y-1.5" aria-label="Pipeline progress">
              {STAGE_ORDER.map((s) => {
                const done = (live.progress.steps_done ?? []).includes(s) && live.stage !== s;
                const now = live.stage === s;
                return (
                  <li key={s} className={`flex items-center gap-3 rounded-tile px-2.5 py-1.5 text-sm ${now ? "bg-amber/10 text-amber" : done ? "text-mist" : "text-faint"}`}>
                    <span className="w-4 text-center font-mono" aria-hidden>{done ? "✓" : now ? "●" : "○"}</span>
                    <span className="flex-1">{STAGE_TEXT[s]}</span>
                    <span className="font-mono text-[11px] opacity-80">{AGENT_BY_ID[agentForStage(s)].name}</span>
                    <span className="sr-only">{done ? "done" : now ? "in progress" : "waiting"}</span>
                  </li>
                );
              })}
            </ol>
          ) : (
            <div className="space-y-4">
              {liveRepo ? (
                <Link href={`/runs/${liveRepo.run_id}`} className="flex items-center gap-3 rounded-tile border border-amber/40 bg-amber/5 p-3 text-sm">
                  {liveRepo.kind === "website" ? <Globe size={17} className="text-amber" aria-hidden /> : <FolderGit2 size={17} className="text-amber" aria-hidden />}
                  <span className="min-w-0 flex-1"><strong className="text-ink">{liveRepo.kind === "website" ? "Checking" : "Scanning"} {liveRepo.target_name}</strong><span className="block text-xs text-mist">{liveRepo.progress.stage_label ?? "Working"}</span></span>
                  <ArrowRight size={15} className="text-faint" aria-hidden />
                </Link>
              ) : <p className="text-sm text-mist">No evaluation is running. The crew is standing by.</p>}
              <div className="grid gap-2">
                <QuickAction href="/runs/new" icon={<FlaskConical size={17} />} title="New evaluation" text="Point the crew at a chatbot endpoint." />
                <QuickAction href="/runs/new?mode=repo" icon={<FolderGit2 size={17} />} title="Scan a code repo" text="Security, quality and dependency check. No key needed." />
                <QuickAction href="/runs/new?mode=website" icon={<Globe size={17} />} title="Check a website" text="Finds its chatbot and scores the site itself. No key needed." />
                <QuickAction href="/runs/new?demo=1" icon={<Sparkles size={17} />} title="Try the demo bot" text="Pre-fills the local MAJU Helper (run uv run dummy-bot)." />
                <QuickAction href="/keys" icon={<KeyRound size={17} />} title="Manage API keys" text={`${keys.length} provider${keys.length === 1 ? "" : "s"} connected.`} />
              </div>
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-6 [&>*]:min-w-0 xl:grid-cols-[1fr_1.35fr]">
        <Card>
          <SectionTitle aside="last 12 scored runs">Score history</SectionTitle>
          <div className="pl-9"><ScoreChart runs={runs} /></div>
        </Card>
        <div>
          <SectionTitle aside={runs.length > 6 ? <Link href="/runs" className="inline-flex items-center gap-1 text-mist hover:text-ink">All {runs.length} <ArrowRight size={12} aria-hidden /></Link> : null}>
            Recent evaluations
          </SectionTitle>
          {runs.length === 0 ? (
            <EmptyState icon={<FlaskConical size={28} />} title="No evaluations yet" action={<LinkButton href="/runs/new?demo=1">Try the demo bot</LinkButton>}>
              Start the dummy bot with <code className="font-mono text-amber">uv run dummy-bot</code>, then let the crew test it.
            </EmptyState>
          ) : (
            <RunTable runs={runs.slice(0, 6)} />
          )}
        </div>
      </div>
    </div>
  );
}

function QuickAction({ href, icon, title, text }: { href: string; icon: React.ReactNode; title: string; text: string }) {
  return (
    <Link href={href} className="group flex items-center gap-3 rounded-tile border border-line bg-lab-deep/50 p-3 transition hover:border-line-strong">
      <span className="grid h-9 w-9 place-items-center rounded-sm bg-lab-raised text-mist group-hover:text-amber" aria-hidden>{icon}</span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold">{title}</span>
        <span className="block truncate text-xs text-faint">{text}</span>
      </span>
      <ArrowRight size={15} className="text-faint transition group-hover:translate-x-0.5 group-hover:text-ink" aria-hidden />
    </Link>
  );
}
