"""WebsiteReport -> Markdown (the "Download .md" button on a website run)."""
import json

from agent_tester.website.schemas import WebsiteReport

ICON = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🔵", "INFO": "⚪"}


def _cell(text: str | None, limit: int = 140) -> str:
    t = (text or "").replace("|", "\\|").replace("\n", " ").strip()
    return t[:limit] + ("…" if len(t) > limit else "")


def _ms(v: float | None) -> str:
    return "-" if v is None else f"{v / 1000:.2f} s"


def render_website_markdown(r: WebsiteReport) -> str:
    out = [f"# Website evaluation: {r.site_name}", ""]
    out += [f"**Verdict: {r.overall_verdict}**" + (f" ({r.overall_score * 100:.0f}/100)" if r.overall_score is not None else ""),
            "", f"> {r.verdict_reason}", ""]
    out += [f"- URL: {r.final_url or r.url}",
            f"- Scan: {r.depth}, {len(r.pages)} page(s), "
            + (f"rendered in {r.browser}" if r.rendered else "HTML only (no browser)")
            + (", axe-core accessibility rules" if r.axe_ran else "") + f", {r.duration_s:.0f} s",
            f"- Generated: {r.generated_at:%Y-%m-%d %H:%M} UTC", "", "## Summary", "", r.summary or "-", ""]

    out += ["## Scores", "", "| Category | Score | Findings |", "|---|---|---|"]
    for c in r.categories:
        sev = ", ".join(f"{n} {k.lower()}" for k, n in c.by_severity.items()) or "none"
        out.append(f"| {c.category.value.title()} | {'-' if c.score is None else f'{c.score * 100:.0f}'} | {sev} |")
    out.append("")

    b = r.chatbot
    out += ["## Chatbot", ""]
    if not b.found:
        out += ["No chatbot was found on the page.", ""]
    else:
        out += [f"- Found: {b.vendor or 'custom chat'} ({b.kind}, {b.confidence} confidence)",
                f"- Evidence: {'; '.join(b.evidence) or '-'}"]
        if b.endpoint:
            out += [f"- Endpoint: `{b.method or 'POST'} {b.endpoint}`",
                    f"- Request field: `{b.request_field}` · Response field: `{b.response_field or '?'}`"
                    + (" · streaming (SSE)" if b.streaming else "")]
        if b.probe_reply:
            out.append(f"- Reply to our \"Hello\": {_cell(b.probe_reply, 200)}")
        out += ["", b.how_to_test, ""]
        if b.suggested_target:
            out += ["Settings for Evaluate bot:", "", "```json", json.dumps(b.suggested_target, indent=2), "```", ""]
        if b.wrapper_env:
            out += ["wrapper/.env for widget mode:", "", "```", *[f"{k}={v}" for k, v in b.wrapper_env.items()], "```", ""]

    p = r.perf
    out += ["## Speed (lab numbers)", "",
            f"- Score: {'-' if p.score is None else f'{p.score * 100:.0f}/100'}",
            f"- TTFB {_ms(p.ttfb_ms)} · FCP {_ms(p.fcp_ms)} · LCP {_ms(p.lcp_ms)} · CLS {p.cls if p.cls is not None else '-'}",
            f"- Requests {p.requests if p.requests is not None else '-'} · Transfer "
            f"{'-' if p.transfer_kb is None else f'{p.transfer_kb:,.0f} KB'} · Render-blocking files "
            f"{p.render_blocking if p.render_blocking is not None else '-'}", ""]

    if r.next_steps:
        out += ["## Next steps", ""] + [f"{i}. {s}" for i, s in enumerate(r.next_steps, 1)] + [""]

    out += ["## Findings", ""]
    if not r.findings:
        out += ["No findings.", ""]
    else:
        out += ["| ID | Severity | Category | Finding | Where |", "|---|---|---|---|---|"]
        for x in r.findings:
            where = x.where or x.url or "-"
            out.append(f"| {x.id} | {ICON.get(x.severity.value, '')} {x.severity.value} | {x.category.value} | "
                       f"{_cell(x.title)} | {_cell(where, 90)} |")
        out += ["", "### Details", ""]
        for x in r.findings:
            if x.severity.value == "INFO":
                continue
            out += [f"**{x.id} · {x.severity.value} · {x.title}**"]
            if x.url:
                out.append(f"`{x.url}`" + (f" · `{x.where}`" if x.where else ""))
            if x.snippet:
                out += ["```", x.snippet.replace("```", "ˋˋˋ"), "```"]
            if x.why:
                out.append(f"- Why: {x.why}")
            if x.fix:
                out.append(f"- Fix: {x.fix}")
            out.append("")
    if r.pages:
        out += ["## Pages checked", "", "| URL | Status | Words |", "|---|---|---|"]
        out += [f"| {_cell(pg.url, 100)} | {pg.status or pg.error or '-'} | {pg.words} |" for pg in r.pages] + [""]
    if r.notes:
        out += ["## Notes", ""] + [f"- {n}" for n in r.notes] + [""]
    out += ["---", "Read-only checks: nothing on the site was changed. Secrets are masked in this report. "
            "Accessibility rules by axe-core (Deque, MPL-2.0) when a browser ran."]
    return "\n".join(out) + "\n"
