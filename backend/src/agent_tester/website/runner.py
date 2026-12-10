"""Runs one website evaluation from start to finish (called by the job queue, jobs.py).

    fetch start page -> http->https check -> exposed-file probes -> site JavaScript
      -> browser (render, axe-core, Tab check, chat probe)        [when a browser is available]
      -> more pages + link check                                  [deep]
      -> chatbot detection -> content / trust / accessibility / security / performance
      -> scoring -> WebsiteReport

Everything is read-only HTTP GET/HEAD, except the optional chat probe (one short message
typed into the site's own chat box, deep scan only). No API key is needed.
"""
import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import httpx

from agent_tester.config import Settings
from agent_tester.repo.schemas import FindingSeverity as S
from agent_tester.website import checks, detect, render, scoring
from agent_tester.website.fetch import Fetched, SafeFetcher, UrlCheck, default_check
from agent_tester.website.htmlparse import parse_html
from agent_tester.website.schemas import (
    ChatbotDetection, PageInfo, PerfMetrics, WebCategory as C, WebFinding, WebsiteReport, WebsiteRunConfig,
)

log = logging.getLogger("agent_tester.website")

STAGES = {
    "queued": "Waiting for a free slot", "starting": "Starting", "fetching": "Loading the page",
    "probing": "Looking for exposed files", "scripts": "Reading the site's JavaScript",
    "browser": "Opening the page in a browser (accessibility, speed, chat)", "crawling": "Checking more pages and links",
    "detecting": "Looking for a chatbot", "checks": "Scoring content, trust, accessibility, security, speed",
    "done": "Finished",
}
QUICK_JS_FILES, DEEP_JS_FILES = 4, 12
MAX_JS_KB = 2048
LINK_CHECKS = 25

# (path, rule, title, validator(fetched) -> bool, deep_only)
EXPOSURE_PROBES: list[tuple[str, str, str, Callable[[Fetched], bool], bool]] = []


def _not_html(f: Fetched) -> bool:
    return "html" not in f.content_type and not f.text.lstrip().lower().startswith(("<!doctype", "<html"))


def _env(f: Fetched) -> bool:
    return _not_html(f) and bool(re.search(r"(?m)^\s*[A-Z][A-Z0-9_]{2,}\s*=\s*\S", f.text))


EXPOSURE_PROBES += [
    ("/.env", "sec.exposed_env", "The .env file is public", _env, False),
    ("/.git/HEAD", "sec.exposed_git", "The .git folder is public (source code can be downloaded)",
     lambda f: _not_html(f) and f.text.startswith("ref: refs/"), False),
    ("/.git/config", "sec.exposed_git", "The .git/config file is public",
     lambda f: _not_html(f) and "[core]" in f.text, True),
    ("/.env.local", "sec.exposed_env", "The .env.local file is public", _env, True),
    ("/.env.production", "sec.exposed_env", "The .env.production file is public", _env, True),
    ("/.DS_Store", "sec.exposed_file", "A .DS_Store file lists the site's folders",
     lambda f: f.body[:8] == b"\x00\x00\x00\x01Bud1", True),
    ("/backup.zip", "sec.exposed_backup", "A backup.zip is public", lambda f: f.body[:4] == b"PK\x03\x04", True),
    ("/backup.sql", "sec.exposed_backup", "A database dump (backup.sql) is public",
     lambda f: _not_html(f) and bool(re.search(r"CREATE TABLE|INSERT INTO", f.text, re.I)), True),
    ("/wp-config.php.bak", "sec.exposed_backup", "wp-config.php.bak (database password) is public",
     lambda f: "DB_PASSWORD" in f.text, True),
    ("/server-status", "sec.exposed_status", "Apache server-status page is public",
     lambda f: "Apache Server Status" in f.text, True),
    ("/phpinfo.php", "sec.exposed_status", "phpinfo() page is public",
     lambda f: "PHP Version" in f.text and "phpinfo" in f.text.lower(), True),
    ("/docker-compose.yml", "sec.exposed_file", "docker-compose.yml is public",
     lambda f: _not_html(f) and "services:" in f.text, True),
]
LISTING_DIRS = ["/uploads/", "/images/", "/static/", "/backup/", "/files/"]


@dataclass
class WebsiteJob:
    run_id: str
    config: WebsiteRunConfig


Renderer = Callable[..., Awaitable[render.RenderResult]]
StageCallback = Callable[[str, dict], None]


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def _same_site(a: str, b: str) -> bool:
    ha, hb = (urlsplit(a).hostname or ""), (urlsplit(b).hostname or "")
    strip = lambda h: h[4:] if h.startswith("www.") else h  # noqa: E731
    return strip(ha) == strip(hb)


def _page_info(f: Fetched, words: int = 0, title: str = "") -> PageInfo:
    return PageInfo(url=f.url, status=f.status, title=title[:120], words=words, html_kb=round(len(f.body) / 1024, 1),
                    ttfb_ms=f.elapsed_ms or None, error=f.error_text or None)


async def run_website_eval(job: WebsiteJob, settings: Settings, on_stage: StageCallback | None = None,
                           transport: httpx.AsyncBaseTransport | None = None, url_check: UrlCheck | None = None,
                           renderer: Renderer | None = None) -> WebsiteReport:
    cfg = job.config
    started = time.monotonic()
    progress: dict = {"steps_done": []}
    notes: list[str] = []
    deep = cfg.depth == "deep"
    check = url_check or default_check(settings)

    def stage(name: str, **extra) -> None:
        progress.update(extra)
        progress["stage_label"] = STAGES.get(name, name)
        if on_stage:
            on_stage(name, dict(progress))
        progress["steps_done"] = [*progress["steps_done"], name]

    async with SafeFetcher(settings, transport, check) as web:
        stage("fetching")
        page = await web.get(cfg.url)
        if not page.ok or "html" not in (page.content_type or "text/html"):
            return _unreachable(job, page, notes, started)
        start = page.url
        http_probe = None
        if start.startswith("https://"):
            p = urlsplit(start)
            http_probe = await web.get(urlunsplit(("http", p.netloc, p.path, p.query, "")), max_bytes=4096)
        static_doc = parse_html(page.text)

        stage("probing")
        exposed: list[tuple[str, Fetched, str]] = []
        origin = _origin(start)
        probes = [x for x in EXPOSURE_PROBES if deep or not x[4]]
        results = await asyncio.gather(*(web.get(origin + path, max_bytes=4096, follow=False) for path, *_ in probes))
        for (path, rule, title, ok, _), res in zip(probes, results):
            if res.status == 200 and res.body and ok(res):
                exposed.append((rule, res, title))
        if deep:
            listings = await asyncio.gather(*(web.get(origin + d, max_bytes=8192, follow=False) for d in LISTING_DIRS))
            for res in listings:
                if res.status == 200 and re.search(r"<title>\s*Index of /", res.text, re.I):
                    exposed.append(("sec.dir_listing", res, f"Directory listing is on ({urlsplit(res.url).path})"))
                    break

        r: render.RenderResult | None = None
        if settings.website_render != "off":
            stage("browser")
            do_render = renderer or (render.render_page if render.playwright_available() else None)
            if do_render is None:
                notes.append("No browser available, so accessibility, speed and chat checks used the HTML only "
                             "(install Playwright's Chromium or set WEBSITE_BROWSER_CHANNEL=chrome).")
            else:
                probe = deep and cfg.chat_probe and settings.website_chat_probe
                try:
                    r = await do_render(start, settings, check, run_axe=True, keyboard=True, probe=probe)
                except Exception as e:                       # the static report is still worth having
                    log.warning("render failed for %s: %s", job.run_id, type(e).__name__)
                    r = render.RenderResult(ok=False, error=f"{type(e).__name__}")
                if not r.ok:
                    notes.append(f"The browser step did not finish ({r.error}); checks fell back to the HTML.")
                    r = None if not r.requests else r
                elif r.axe is None and r.axe_error:
                    notes.append(f"axe-core could not run ({r.axe_error}); basic accessibility rules were used.")
                if r is not None and r.probe_note and probe:
                    notes.append(r.probe_note)
        else:
            notes.append("The browser step is turned off (WEBSITE_RENDER=off).")

        rendered_html = bool(r is not None and r.ok and r.html)
        html = r.html if rendered_html and r is not None else page.text
        doc = parse_html(html) if rendered_html else static_doc

        stage("scripts")
        srcs = [s.get("src") or "" for d in (static_doc, doc) for s in d.find_all("script") if s.get("src")]
        srcs_abs = list(dict.fromkeys(httpx.URL(start).join(s).__str__() for s in srcs if not s.startswith("data:")))
        req_urls = [x["url"] for x in (r.requests if r else [])]
        own_js = [u for u in srcs_abs + [x["url"] for x in (r.requests if r else []) if x.get("type") == "script"]
                  if _same_site(u, start)]
        own_js = list(dict.fromkeys(own_js))[: DEEP_JS_FILES if deep else QUICK_JS_FILES]
        js_files: list[tuple[str, str]] = []
        for res in await asyncio.gather(*(web.get(u, max_bytes=MAX_JS_KB * 1024) for u in own_js)):
            if res.ok:
                js_files.append((res.url, res.text))
        js_hits = [h for u, t in js_files for h in detect.scan_js_for_endpoints(t, u, start)]
        inline = "\n".join(s.text(visible_only=False) for s in doc.find_all("script") if not s.get("src"))
        js_hits += detect.scan_js_for_endpoints(inline, start + "#inline", start)

        extra: list[tuple[Fetched, object]] = []
        link_status: dict[str, int | None] = {}
        if deep:
            stage("crawling")
            links = [u.split("#")[0] for u, _, _ in checks.all_links(doc, start) if u.startswith("http") and _same_site(u, start)]
            links = [u for u in dict.fromkeys(links) if u.rstrip("/") != start.rstrip("/")
                     and not re.search(r"\.(pdf|zip|jpe?g|png|gif|webp|svg|mp4|mp3|docx?|xlsx?)$", u, re.I)]
            important = re.compile(r"contact|privacy|terms|about|legal|support|faq|pricing", re.I)
            crawl = sorted(links, key=lambda u: 0 if important.search(u) else 1)[: settings.website_max_pages - 1]
            for res in await asyncio.gather(*(web.get(u) for u in crawl)):
                link_status[res.url] = res.status
                if res.ok and "html" in res.content_type:
                    extra.append((res, parse_html(res.text)))
            rest = [u for u in links if u not in crawl][: LINK_CHECKS]
            for u, res in zip(rest, await asyncio.gather(*(web.get(u, method="HEAD") for u in rest))):
                st = res.status
                if st in (405, 403, 501):                # HEAD not allowed: ask with GET
                    st = (await web.get(u, max_bytes=1024)).status
                link_status[u] = st

        stage("detecting")
        det = detect.detect_chatbot(detect.DetectInput(
            page_url=start, doc=doc, html=html, script_srcs=srcs_abs, request_urls=req_urls, js_hits=js_hits,
            probe=r.probe if r else None), render.PROBE_TEXT)

        stage("checks", chatbot=det.found)
        data = checks.SiteData(start_url=cfg.url, page=page, doc=doc, html=html, extra_pages=extra,  # type: ignore[arg-type]
                               http_probe=http_probe, exposed=exposed, js_files=js_files, link_status=link_status, render=r)
        perf = checks.perf_metrics(data)
        findings: list[WebFinding] = []
        for fn in (checks.check_content, checks.check_trust, checks.check_accessibility, checks.check_security):
            findings += fn(data)
        findings += checks.check_performance(data, perf)
        findings += checks.check_chatbot_meta(data, det)
        findings = scoring.sort_and_number(findings)
        cats = scoring.category_scores(findings, perf, rendered=r is not None and r.ok)
        score = scoring.overall(cats)
        verdict, reason = scoring.verdict(findings, cats, score)
        title_node = next(iter(doc.find_all("title")), None)
        pages = [_page_info(page, len(doc.text().split()), title_node.text(False) if title_node else "")]
        pages += [_page_info(f, len(d.text().split())) for f, d in extra]  # type: ignore[attr-defined]
        return WebsiteReport(
            run_id=job.run_id, url=cfg.url, final_url=start, site_name=urlsplit(start).hostname or cfg.name,
            depth=cfg.depth, rendered=r is not None and r.ok, browser=r.browser if r else None,
            axe_ran=bool(r and r.axe is not None), pages=pages, chatbot=det, perf=perf, categories=cats,
            findings=findings, overall_score=score, overall_verdict=verdict, verdict_reason=reason,  # type: ignore[arg-type]
            summary=_summary(urlsplit(start).hostname or "", det, findings, pages, r is not None and r.ok),
            next_steps=scoring.next_steps(findings), notes=notes,
            duration_s=round(time.monotonic() - started, 1))


def _unreachable(job: WebsiteJob, page: Fetched, notes: list[str], started: float) -> WebsiteReport:
    cfg = job.config
    findings: list[WebFinding] = []
    verdict, reason = "INCONCLUSIVE", ""
    if page.error == "tls":
        findings.append(WebFinding(category=C.TRUST, rule="trust.bad_certificate", severity=S.CRITICAL,
                                   title="The HTTPS certificate is not valid", url=page.url,
                                   why="Browsers show a full-page security warning; most visitors leave.",
                                   fix="Renew or fix the certificate (Let's Encrypt, or your host's SSL settings).",
                                   snippet=page.error_text[:200]))
        verdict, reason = "FAIL", "The site's HTTPS certificate is not valid, so browsers block it."
    elif page.error == "blocked":
        reason = page.error_text
    elif page.error:
        reason = f"The page could not be loaded: {page.error_text or page.error}."
    elif page.status and page.status >= 400:
        reason = f"The page answered with HTTP {page.status}" + (
            " (bot protection may be blocking automated visits)." if page.status in (401, 403, 429, 503) else ".")
    else:
        reason = f"The address does not return a web page (content type {page.content_type or 'unknown'})."
    findings = scoring.sort_and_number(findings)
    return WebsiteReport(
        run_id=job.run_id, url=cfg.url, final_url=page.url, site_name=cfg.name, depth=cfg.depth,
        pages=[_page_info(page)], chatbot=ChatbotDetection(how_to_test="The page could not be loaded."),
        perf=PerfMetrics(), categories=scoring.category_scores(findings, PerfMetrics(), False) if findings else [],
        findings=findings, overall_score=None, overall_verdict=verdict, verdict_reason=reason,  # type: ignore[arg-type]
        summary=reason, notes=notes, duration_s=round(time.monotonic() - started, 1))


def _summary(host: str, det: ChatbotDetection, findings: list[WebFinding], pages: list[PageInfo], rendered: bool) -> str:
    from collections import Counter
    counts = Counter(x.severity for x in findings if x.category != C.CHATBOT)
    issues = ", ".join(f"{counts[s]} {s.value.lower()}" for s in (S.CRITICAL, S.HIGH, S.MEDIUM, S.LOW) if counts[s]) or "no issues"
    how = "in a real browser" if rendered else "from its HTML (no browser)"
    bot = (f"A chatbot was found ({det.vendor or 'custom'}, {det.confidence} confidence)." if det.found
           else "No chatbot was found on the page.")
    return f"{host} was checked {how} across {len(pages)} page(s): {issues}. {bot}"
