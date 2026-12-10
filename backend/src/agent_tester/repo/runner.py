"""Runs one repo evaluation from start to finish (called by the job queue, jobs.py).

    clone / unzip -> walk -> profiler -> security -> quality -> dependencies (deep)
                  -> AI review (deep + a provider chosen) -> scoring -> RepoReport

The code lives in <REPO_WORK_DIR>/<run_id>/ only while the scan runs and is deleted in
`finally`, also when the run fails or is cancelled. File scanning is CPU work, so it runs
in a worker thread and the API keeps answering while a big repo is scanned.
"""
import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import httpx

from agent_tester.budget import BudgetExceeded
from agent_tester.config import Settings
from agent_tester.repo import deps, ingest, profiler, quality, review, scoring, security
from agent_tester.repo.schemas import RepoReport, RepoRunConfig, ScanDepth

log = logging.getLogger("agent_tester.repo")

STAGES = {
    "queued": "Waiting for a free slot", "starting": "Starting", "cloning": "Downloading the code",
    "unpacking": "Unpacking the ZIP", "profiling": "Reading the project structure",
    "security": "Scanning for secrets and security problems", "quality": "Checking code quality",
    "dependencies": "Checking dependencies for known vulnerabilities", "ai_review": "AI code review",
    "scoring": "Scoring", "done": "Finished",
}
QUICK_MAX_FILES = 1500


@dataclass
class RepoJob:
    run_id: str
    source: Literal["github", "upload"]
    name: str                          # owner/repo or the ZIP's name
    url: str                           # repo link, or "upload://<name>"
    depth: ScanDepth = "deep"
    review_provider: str | None = None
    branch: str | None = None
    config: RepoRunConfig | None = None
    token: str | None = None           # in memory only, for the clone
    upload: bytes | None = None        # the ZIP, in memory only


# provider -> a ready RepoReviewer (built from the user's saved key), or None
ReviewerBuilder = Callable[[str], "review.RepoReviewer | None"]
StageCallback = Callable[[str, dict], None]


async def run_repo_eval(job: RepoJob, settings: Settings, on_stage: StageCallback | None = None,
                        reviewer_builder: ReviewerBuilder | None = None,
                        transport: httpx.AsyncBaseTransport | None = None) -> RepoReport:
    started = time.monotonic()
    progress: dict = {"steps_done": [], "findings": 0}
    notes: list[str] = []

    def stage(name: str, **extra) -> None:
        progress.update(extra)
        progress["stage_label"] = STAGES.get(name, name)
        if on_stage:
            on_stage(name, dict(progress))
        progress["steps_done"] = [*progress["steps_done"], name]

    work = settings.repo_dir / job.run_id
    commit, branch = None, job.branch
    try:
        ingest.remove_tree(work)
        if job.source == "github":
            assert job.config is not None
            stage("cloning")
            default_branch = await ingest.github_precheck(job.config, job.token, settings, transport)
            res = await ingest.clone_repo(job.config, work, job.token, settings)
            commit, branch = res.commit, res.branch or default_branch
        else:
            stage("unpacking")
            await asyncio.to_thread(ingest.extract_zip, job.upload or b"", work, settings)
            job.upload = None                                   # free the memory
        max_files = QUICK_MAX_FILES if job.depth == "quick" else None
        tree = await asyncio.to_thread(ingest.walk_repo, work, settings, max_files)
        notes += tree.notes

        stage("profiling", files=tree.stats.files_scanned)
        prof, findings = await asyncio.to_thread(profiler.profile_repo, tree)

        stage("security", languages=[l.language for l in prof.languages[:4]])
        findings += await asyncio.to_thread(security.scan_security, tree)

        stage("quality", findings=len(findings))
        findings += await asyncio.to_thread(quality.scan_quality, tree)

        if job.depth == "deep":
            stage("dependencies", findings=len(findings))
            dep_findings, checked, dep_notes = await deps.audit_dependencies(tree, settings, transport)
            findings += dep_findings
            tree.stats.dependencies_checked = checked
            notes += dep_notes
        else:
            notes.append("Quick scan: dependency vulnerabilities and the AI review were skipped.")
            _, loose = deps.collect_packages(tree)
            findings += loose

        findings = scoring.sort_and_number(findings)
        summary = scoring.template_summary(job.name, prof, tree.stats, findings)
        strengths: list[str] = []
        steps = scoring.next_steps(findings)
        review_model = None
        if job.depth == "deep" and job.review_provider and reviewer_builder is not None:
            stage("ai_review", findings=len(findings))
            try:
                reviewer = reviewer_builder(job.review_provider)
                if reviewer is not None:
                    files = review.pick_files(tree, prof, findings)
                    draft = await reviewer.run(prof, findings, review.readme_text(tree), files)
                    ai = review.ground_comments(draft.comments, files)
                    dropped = len(draft.comments) - len(ai)
                    findings = scoring.sort_and_number(findings + ai)
                    summary = draft.summary or summary
                    strengths = draft.strengths
                    steps = draft.next_steps or steps
                    review_model = f"{reviewer.provider} / {reviewer.model_id}"
                    if dropped > 0:
                        notes.append(f"{dropped} AI comment(s) were dropped because the quoted code was not in the file.")
            except LookupError as e:
                notes.append(f"AI review skipped: {e}. Save the key on the Keys page to get it next time.")
            except (BudgetExceeded, Exception) as e:          # the static report is still worth having
                log.warning("repo review failed for %s: %s", job.run_id, type(e).__name__)
                notes.append(f"AI review failed ({type(e).__name__}); the report has the static checks only.")

        stage("scoring", findings=len(findings))
        cats = scoring.category_scores(findings, tree.stats.dependencies_checked)
        score = scoring.overall(cats)
        verdict, reason = scoring.verdict(findings, cats, score, prof)
        return RepoReport(
            run_id=job.run_id, repo_url=job.url, repo_name=job.name, branch=branch, commit=commit,
            source=job.source, depth=job.depth, profile=prof, stats=tree.stats, categories=cats,
            findings=findings, overall_score=score, overall_verdict=verdict, verdict_reason=reason,
            summary=summary, strengths=strengths, next_steps=steps, review_model=review_model,
            notes=notes, duration_s=round(time.monotonic() - started, 1))
    finally:
        await asyncio.to_thread(ingest.remove_tree, work)
