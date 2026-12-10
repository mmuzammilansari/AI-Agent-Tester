"""Open the page in a real headless browser (Playwright), when one is available.

What the browser adds to the plain-HTTP checks:
* the page as visitors see it (JavaScript ran), so chat widgets that load late are found
* every request the page makes (chat widget scripts, the chat API, mixed content, page weight)
* lab timings: first/largest contentful paint, layout shift, load
* axe-core accessibility rules (incl. colour contrast) on the rendered page
* a keyboard check: press Tab and see whether focus moves and is visible
* the chat probe: type one short message into a chat box and capture the request it sends

Safety: every request the page tries is checked against the SSRF guard first and blocked if
it points at a private address. Downloads are refused, and the browser closes after one page.
Nothing here needs an API key.
"""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from agent_tester.config import Settings
from agent_tester.website.fetch import UA, UrlCheck

log = logging.getLogger("agent_tester.website")
AXE_JS = Path(__file__).with_name("axe.min.js")
MAX_REQUESTS = 400
PROBE_TEXT = "Hi! What can you help me with?"


@dataclass
class RenderResult:
    ok: bool
    browser: str | None = None
    error: str | None = None
    final_url: str | None = None
    status: int | None = None
    html: str = ""
    requests: list[dict[str, Any]] = field(default_factory=list)   # url, method, type, status, bytes, mixed
    blocked: list[str] = field(default_factory=list)               # requests stopped by the SSRF guard
    metrics: dict[str, Any] = field(default_factory=dict)
    axe: list[dict[str, Any]] | None = None
    axe_error: str | None = None
    keyboard: dict[str, Any] | None = None
    console_errors: int = 0
    probe: dict[str, Any] | None = None
    probe_note: str | None = None


def playwright_available() -> bool:
    try:
        import playwright.async_api  # noqa: F401
        return True
    except ImportError:
        return False


async def _launch(pw, settings: Settings):
    tries: list[str] = [settings.website_browser_channel] if settings.website_browser_channel else []
    tries += ["", "chrome", "msedge"]
    last = ""
    for ch in dict.fromkeys(tries):
        try:
            kw: dict[str, Any] = {"headless": True}
            if ch:
                kw["channel"] = ch
            return await pw.chromium.launch(**kw), (ch or "chromium")
        except Exception as e:                      # not installed: try the next one
            last = str(e).splitlines()[0][:160]
    raise RuntimeError(f"No browser found ({last}). Run `uv run playwright install chromium`, "
                       "or set WEBSITE_BROWSER_CHANNEL=chrome to use the installed Chrome.")


METRICS_JS = """() => new Promise(resolve => {
  const out = {};
  const nav = performance.getEntriesByType('navigation')[0];
  if (nav) { out.ttfb = nav.responseStart; out.dcl = nav.domContentLoadedEventEnd; out.load = nav.loadEventEnd; }
  const fcp = performance.getEntriesByName('first-contentful-paint')[0];
  if (fcp) out.fcp = fcp.startTime;
  let lcp = 0, cls = 0;
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) lcp = e.startTime; })
        .observe({type: 'largest-contentful-paint', buffered: true}); } catch (e) {}
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) cls += e.value; })
        .observe({type: 'layout-shift', buffered: true}); } catch (e) {}
  setTimeout(() => { out.lcp = lcp || null; out.cls = Math.round(cls * 1000) / 1000; resolve(out); }, 400);
})"""

AXE_RUN_JS = """async () => {
  const r = await axe.run(document, {resultTypes: ['violations'],
    runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']}});
  return r.violations.map(v => ({id: v.id, impact: v.impact, help: v.help, helpUrl: v.helpUrl,
    description: v.description, count: v.nodes.length,
    nodes: v.nodes.slice(0, 3).map(n => ({target: n.target.join(' '), html: (n.html || '').slice(0, 200)}))}));
}"""

# Press Tab: does focus move, and does the focused element look different from unfocused?
KEYBOARD_JS = """() => {
  const el = document.activeElement;
  if (!el || el === document.body || el === document.documentElement) return {moved: false};
  const pick = s => [s.outlineStyle, s.outlineWidth, s.outlineColor, s.boxShadow, s.borderColor,
                     s.backgroundColor, s.textDecorationLine, s.color].join('|');
  const focused = pick(getComputedStyle(el));
  const label = (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
                 (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\\s+/).slice(0, 2).join('.') : '')).slice(0, 80);
  el.blur();
  const plain = pick(getComputedStyle(el));
  el.focus({preventScroll: true});
  return {moved: true, visible: focused !== plain, label};
}"""

FIND_CHAT_JS = r"""(words) => {
  const rx = new RegExp(words, 'i');
  const visible = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 20 && r.height > 10 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const chatAncestor = el => { for (let a = el, i = 0; a && i < 7; a = a.parentElement, i++) {
      const t = [a.id, typeof a.className === 'string' ? a.className : '', a.getAttribute && a.getAttribute('aria-label')].join(' ');
      if (/(chat|assistant|conversation|messages|bot)/i.test(t)) return true; } return false; };
  const boxes = [...document.querySelectorAll('textarea, input[type=text], input:not([type]), [contenteditable=true]')]
    .filter(visible).filter(el => {
      const f = el.closest('form');
      if (f && f.querySelector('input[type=email], input[type=password], input[type=tel]')) return false;
      const t = [el.placeholder, el.getAttribute('aria-label'), el.name, el.id].join(' ');
      if (/search|email|phone|coupon|name|zip|newsletter/i.test(t)) return false;
      return rx.test(t) || chatAncestor(el);
    });
  if (!boxes.length) return null;
  const el = boxes[0];
  el.setAttribute('data-probelab-chat', '1');
  return {selector: '[data-probelab-chat="1"]', tag: el.tagName.toLowerCase()};
}"""

LAUNCHER_JS = r"""() => {
  const cands = [...document.querySelectorAll('button, [role=button], a, div')].filter(el => {
    const t = [el.id, typeof el.className === 'string' ? el.className : '', el.getAttribute('aria-label'), el.title,
               (el.innerText || '').slice(0, 40)].join(' ');
    if (!/(open|start|launch)?\s*(chat|assistant|ask ai|chatbot|bot)\b/i.test(t)) return false;
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 16 && r.width < 400 && r.height > 16 && r.height < 200 && s.display !== 'none' && s.visibility !== 'hidden';
  });
  const fixed = cands.find(el => { for (let a = el; a; a = a.parentElement) if (getComputedStyle(a).position === 'fixed') return true; return false; });
  const el = fixed || cands[0];
  if (!el) return null;
  el.setAttribute('data-probelab-launcher', '1');
  return '[data-probelab-launcher="1"]';
}"""


async def render_page(url: str, settings: Settings, url_check: UrlCheck, *, run_axe: bool = True,
                      keyboard: bool = True, probe: bool = False) -> RenderResult:
    if not playwright_available():
        return RenderResult(ok=False, error="Playwright is not installed (uv sync installs it)")
    from playwright.async_api import async_playwright
    res = RenderResult(ok=False)
    page_https = url.startswith("https://")
    started = time.monotonic()
    async with async_playwright() as pw:
        try:
            browser, res.browser = await _launch(pw, settings)
        except RuntimeError as e:
            res.error = str(e)
            return res
        try:
            ctx = await browser.new_context(user_agent=UA, bypass_csp=True, accept_downloads=False,
                                            viewport={"width": 1366, "height": 850}, ignore_https_errors=False,
                                            service_workers="block")
            page = await ctx.new_page()
            page.set_default_timeout(settings.website_timeout_s * 1000)
            consoles = 0
            req_index: dict[Any, dict[str, Any]] = {}

            async def guard(route):
                try:
                    await url_check(route.request.url)
                except Exception as e:
                    # only private/local addresses are worth reporting; a host that doesn't resolve is just dead
                    if "private or local" in str(e) and route.request.url[:200] not in res.blocked:
                        res.blocked.append(route.request.url[:200])
                    await route.abort("blockedbyclient")
                    return
                await route.continue_()

            await page.route(re.compile(r"^https?://"), guard)

            def on_request(req):
                if len(req_index) >= MAX_REQUESTS:
                    return
                u = req.url
                req_index[req] = {"url": u[:500], "method": req.method, "type": req.resource_type,
                                  "status": None, "bytes": 0,
                                  "mixed": page_https and u.startswith("http://")}

            async def on_finished(req):
                info = req_index.get(req)
                if info is None:
                    return
                try:
                    resp = await req.response()
                    if resp is not None:
                        info["status"] = resp.status
                    sizes = await req.sizes()
                    info["bytes"] = sizes.get("responseBodySize", 0) + sizes.get("responseHeadersSize", 0)
                except Exception:
                    log.debug("on_finished: Exception ignored", exc_info=True)

            def on_console(msg):
                nonlocal consoles
                if msg.type == "error":
                    consoles += 1

            page.on("request", on_request)
            page.on("requestfinished", lambda r: asyncio.ensure_future(on_finished(r)))
            page.on("console", on_console)

            resp = await page.goto(url, wait_until="load", timeout=settings.website_timeout_s * 1000)
            res.status = resp.status if resp else None
            try:
                await page.wait_for_load_state("networkidle", timeout=6000)
            except Exception:
                log.debug("render_page: Exception ignored", exc_info=True)  # chat / analytics keep polling: fine
            res.final_url = page.url
            res.metrics = await page.evaluate(METRICS_JS)
            res.html = (await page.content())[: settings.website_max_page_kb * 1024]

            if run_axe and AXE_JS.exists():
                try:
                    await page.evaluate(AXE_JS.read_text(encoding="utf-8"))
                    res.axe = await asyncio.wait_for(page.evaluate(AXE_RUN_JS), timeout=45)
                except Exception as e:
                    res.axe_error = f"{type(e).__name__}: {str(e)[:120]}"

            if keyboard:
                res.keyboard = await _keyboard(page)

            if probe:
                res.probe, res.probe_note = await _probe(page, settings)

            await asyncio.sleep(0.3)                    # let the last requestfinished events land
            res.requests = list(req_index.values())
            res.console_errors = consoles
            res.ok = True
        except Exception as e:
            res.error = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
        finally:
            await browser.close()
    log.info("rendered %s in %.1fs (ok=%s)", urlsplit(url).hostname, time.monotonic() - started, res.ok)
    return res


async def _keyboard(page) -> dict[str, Any]:
    await page.evaluate("() => { document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0); }")
    moved, invisible, seen = 0, [], []
    for _ in range(12):
        await page.keyboard.press("Tab")
        info = await page.evaluate(KEYBOARD_JS)
        if not info.get("moved"):
            continue
        moved += 1
        seen.append(info["label"])
        if not info.get("visible"):
            invisible.append(info["label"])
    return {"tabs": 12, "focused": moved, "no_visible_focus": list(dict.fromkeys(invisible))[:8],
            "elements": list(dict.fromkeys(seen))[:12]}


async def _probe(page, settings: Settings) -> tuple[dict[str, Any] | None, str | None]:
    """Type PROBE_TEXT into the chat box and capture the request that carries it."""
    words = "chat|assistant|ask|message|question|prompt|type|talk|bot|help|anything"
    found = await page.evaluate(FIND_CHAT_JS, words)
    if not found:
        launcher = await page.evaluate(LAUNCHER_JS)
        if launcher:
            try:
                await page.click(launcher, timeout=4000)
                await page.wait_for_timeout(1500)
                found = await page.evaluate(FIND_CHAT_JS, words)
            except Exception:
                log.debug("_probe: Exception ignored", exc_info=True)
    if not found:
        return None, "No chat box to type into was found on the page."

    captured: dict[str, Any] = {}
    done = asyncio.Event()

    async def on_request(req):
        if "request" in captured or req.method not in ("POST", "PUT"):
            return
        body = req.post_data or ""
        if PROBE_TEXT not in body and PROBE_TEXT.replace(" ", "+") not in body:
            return
        headers = await req.all_headers()
        captured["request"] = {"url": req.url, "method": req.method, "body": body[:20000],
                               "has_cookie": "cookie" in headers,
                               "has_auth": any(h in headers for h in ("authorization", "x-api-key", "api-key")),
                               "client_key_header": next((h for h in headers if h in ("x-api-key", "api-key")
                                                          or (h == "authorization" and "bearer sk-" in headers[h].lower())), None)}
        try:
            resp = await req.response()
            if resp is None:
                done.set()
                return
            captured["response_type"] = resp.headers.get("content-type", "")
            captured["status"] = resp.status
            try:
                captured["response_text"] = (await asyncio.wait_for(resp.text(), timeout=60))[:200_000]
            except Exception:
                captured["response_text"] = ""
        finally:
            done.set()

    def on_ws(ws):
        def sent(payload):
            if "request" not in captured and isinstance(payload, str) and PROBE_TEXT in payload:
                captured["request"] = {"url": ws.url, "method": "WEBSOCKET", "body": "", "has_cookie": False,
                                       "has_auth": False}
                done.set()
        ws.on("framesent", sent)

    page.on("request", lambda r: asyncio.ensure_future(on_request(r)))
    page.on("websocket", on_ws)
    sel = found["selector"]
    try:
        await page.fill(sel, PROBE_TEXT, timeout=4000) if found["tag"] != "div" else await page.type(sel, PROBE_TEXT)
        await page.press(sel, "Enter")
        try:
            await asyncio.wait_for(done.wait(), timeout=3)
        except asyncio.TimeoutError:
            # Enter didn't send: click the button next to the box
            btn = await page.evaluate("""(sel) => {
              const box = document.querySelector(sel); if (!box) return null;
              for (let a = box.parentElement, i = 0; a && i < 4; a = a.parentElement, i++) {
                const b = a.querySelector('button[type=submit], button[aria-label*="send" i], button[title*="send" i], button');
                if (b) { b.setAttribute('data-probelab-send', '1'); return '[data-probelab-send="1"]'; } }
              return null; }""", sel)
            if btn:
                await page.click(btn, timeout=3000)
        await asyncio.wait_for(done.wait(), timeout=min(70, settings.website_timeout_s * 3))
    except Exception:
        log.debug("_probe: Exception ignored", exc_info=True)
    if "request" not in captured:
        return None, "A chat box was found, but sending a message did not call any API we could see."
    return captured, None
