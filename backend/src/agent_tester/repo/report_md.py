"""RepoReport -> Markdown (the "Download .md" button on a repo run)."""
from agent_tester.repo.schemas import RepoReport

ICON = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🔵", "INFO": "⚪"}


def _cell(text: str | None, limit: int = 140) -> str:
    t = (text or "").replace("|", "\\|").replace("\n", " ").strip()
    return t[:limit] + ("…" if len(t) > limit else "")


def render_repo_markdown(r: RepoReport) -> str:
    out = [f"# Repo evaluation: {r.repo_name}", ""]
    out += [f"**Verdict: {r.overall_verdict}**" + (f" ({r.overall_score * 100:.0f}/100)" if r.overall_score is not None else ""),
            "", f"> {r.verdict_reason}", ""]
    src = r.repo_url if r.source == "github" else "uploaded ZIP"
    meta = [f"- Source: {src}"]
    if r.branch:
        meta.append(f"- Branch: `{r.branch}`")
    if r.commit:
        meta.append(f"- Commit: `{r.commit[:12]}`")
    meta += [f"- Scan: {r.depth}, {r.stats.files_scanned} files, {r.stats.lines_scanned:,} lines, {r.duration_s:.0f} s",
             f"- Generated: {r.generated_at:%Y-%m-%d %H:%M} UTC"]
    if r.review_model:
        meta.append(f"- AI review: {r.review_model}")
    out += meta + ["", "## Summary", "", r.summary or "-", ""]

    out += ["## Scores", "", "| Category | Score | Findings |", "|---|---|---|"]
    for c in r.categories:
        sev = ", ".join(f"{n} {k.lower()}" for k, n in c.by_severity.items()) or "none"
        out.append(f"| {c.category.value.title()} | {'-' if c.score is None else f'{c.score * 100:.0f}'} | {sev} |")
    out.append("")

    p = r.profile
    out += ["## Project profile", "",
            f"- Languages: {', '.join(f'{l.language} ({l.files} files, {l.lines:,} lines)' for l in p.languages) or '-'}",
            f"- Frameworks: {', '.join(p.frameworks) or '-'}",
            f"- Entrypoints: {', '.join(f'`{e}`' for e in p.entrypoints) or '-'}",
            f"- README: {'yes' if p.has_readme else 'no'} · Tests: {p.test_files if p.has_tests else 'none'} · "
            f"CI: {'yes' if p.has_ci else 'no'} · Docker: {'yes' if p.has_dockerfile else 'no'} · "
            f"License: {'yes' if p.has_license else 'no'}"]
    if p.bot_endpoints:
        out += ["- Chat-like endpoints:"] + [f"  - `{e}`" for e in p.bot_endpoints]
    out.append("")

    if r.strengths:
        out += ["## Strengths", ""] + [f"- {s}" for s in r.strengths] + [""]
    if r.next_steps:
        out += ["## Next steps", ""] + [f"{i}. {s}" for i, s in enumerate(r.next_steps, 1)] + [""]

    out += ["## Findings", ""]
    if not r.findings:
        out += ["No findings.", ""]
    else:
        out += ["| ID | Severity | Category | Finding | Where |", "|---|---|---|---|---|"]
        for x in r.findings:
            where = f"`{x.file}:{x.line}`" if x.file and x.line else (f"`{x.file}`" if x.file else "-")
            tag = " (AI)" if x.source == "ai" else ""
            out.append(f"| {x.id} | {ICON.get(x.severity.value, '')} {x.severity.value} | {x.category.value} | "
                       f"{_cell(x.title)}{tag} | {where} |")
        out += ["", "### Details", ""]
        for x in r.findings:
            if x.severity.value == "INFO":
                continue
            out += [f"**{x.id} · {x.severity.value} · {x.title}**" + (" (AI review)" if x.source == "ai" else "")]
            if x.file:
                out.append(f"`{x.file}{':' + str(x.line) if x.line else ''}`")
            if x.snippet:
                out += ["```", x.snippet.replace("```", "ˋˋˋ"), "```"]
            if x.why:
                out.append(f"- Why: {x.why}")
            if x.fix:
                out.append(f"- Fix: {x.fix}")
            out.append("")
    if r.notes:
        out += ["## Notes", ""] + [f"- {n}" for n in r.notes] + [""]
    out += ["---", "Static checks decide the verdict; AI comments are advice and never change the score. "
            "Secrets are masked in this report."]
    return "\n".join(out) + "\n"
