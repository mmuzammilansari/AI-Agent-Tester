"""Chunk 14 tests: website evaluation (fetch, chatbot detection, checks, scoring, API).

No network: the fake sites in website_sites.py are served through httpx's ASGI transport,
and the browser is replaced by a fake renderer. One test drives a real headless browser
against a local server and is skipped when no browser is installed."""
import asyncio
import json
import socket
import threading
import time

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from agent_tester import auth, config, db, vault
from agent_tester.repo.schemas import FindingSeverity as S
from agent_tester.website import detect, render
from agent_tester.website.fetch import SafeFetcher
from agent_tester.website.htmlparse import flesch_reading_ease, parse_html
from agent_tester.website.report_md import render_website_markdown
from agent_tester.website.runner import WebsiteJob, run_website_eval
from agent_tester.website.schemas import WebCategory as C, WebsiteReport, WebsiteRunConfig, normalize_site_url

from website_sites import bad_site, good_site, widget_site

FINISHED = {"COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"}
SITES = {"good.test": good_site(), "bad.test": bad_site(), "widget.test": widget_site()}


def settings(**env):
    return config.Settings(**{"data_dir": "data", "website_render": "off", **env})


def site_transport(sites=None) -> httpx.MockTransport:
    sites = sites or SITES

    async def handler(req: httpx.Request) -> httpx.Response:
        app = sites.get(req.url.host)
        if app is None:
            raise httpx.ConnectError("no such host", request=req)
        return await httpx.ASGITransport(app=app).handle_async_request(req)
    return httpx.MockTransport(handler)


async def no_check(url: str) -> None:
    return None


def scan(url: str, depth="deep", renderer=None, **env) -> WebsiteReport:
    cfg = WebsiteRunConfig(url=url, depth=depth, authorized=True)
    s = settings(**({"website_render": "auto"} if renderer else {}), **env)
    return asyncio.run(run_website_eval(WebsiteJob("w1", cfg), s, transport=site_transport(), url_check=no_check,
                                        renderer=renderer))


def rules(rep: WebsiteReport) -> set[str]:
    return {f.rule for f in rep.findings}


# ---------------------------------------------------------------- small pieces
def test_url_normalizing_and_config():
    assert normalize_site_url("Example.com") == "https://example.com/"
    assert normalize_site_url("http://x.io/page?a=1#top") == "http://x.io/page?a=1"
    for bad in ("", "ftp://x.com", "https://user:pw@x.com", "notaurl"):
        with pytest.raises(ValueError):
            normalize_site_url(bad)
    cfg = WebsiteRunConfig(url="shop.example.com/")
    assert cfg.name == "shop.example.com" and cfg.depth == "deep" and cfg.chat_probe and not cfg.authorized


def test_html_parser_is_forgiving():
    doc = parse_html("<html lang=en><body><p>One<p>Two <b>bold<div id=x class='a b'>in</div><img src=a.png>"
                     "<label>Name <input name=n></label><script>var hidden=1</script>")
    assert [p.text() for p in doc.find_all("p")][0] == "One"
    assert "hidden" not in doc.text() and "bold" in doc.text()
    inp = doc.find_all("input")[0]
    assert any(a.tag == "label" for a in inp.ancestors())
    assert doc.find_all("div")[0].selector() == "div#x"
    easy = "The cat sat on the mat. It was a sunny day. " * 12
    hard = ("Notwithstanding institutional considerations, organizational multidisciplinary implementations "
            "necessitate comprehensive infrastructural reconfiguration. ") * 12
    assert flesch_reading_ease(easy) > 80 > 20 > flesch_reading_ease(hard)
    assert flesch_reading_ease("too short") is None


def test_js_endpoint_scan_finds_chat_api_and_fields():
    js = ('const r = await fetch("/api/chat", {method: "POST", body: JSON.stringify({ message: text })});\n'
          'const data = await r.json(); setReply(data.reply);\nfetch("/static/logo.png"); fetch("/api/users")')
    hits = detect.scan_js_for_endpoints(js, "https://s.test/app.js", "https://s.test/")
    assert [h.endpoint for h in hits] == ["https://s.test/api/chat"]
    assert hits[0].request_field == "message" and hits[0].response_field == "reply" and hits[0].line == 1


def test_probe_capture_becomes_target_settings():
    # plain JSON
    p = {"request": {"url": "https://s.test/api/chat", "method": "POST",
                     "body": json.dumps({"message": "Hi there", "lang": "en"}), "has_cookie": False, "has_auth": False},
         "response_type": "application/json", "response_text": json.dumps({"id": "msg_123456789", "data": {"answer": "Hello, how can I help?"}})}
    got = detect.from_probe(p, "Hi there")
    assert got["request_field"] == "message" and got["response_field"] == "data.answer"
    assert got["extra_fields"] == {"lang": "en"} and got["reply"] == "Hello, how can I help?"
    # chat-completions style list + SSE answer
    body = {"messages": [{"role": "system", "content": "be nice"}, {"role": "user", "content": "Hi there"}], "stream": True}
    sse = 'data: {"delta": "Hel"}\n\ndata: {"delta": "lo"}\n\ndata: {"type": "done", "result": {"text": "Hello friend"}}\n\ndata: [DONE]\n'
    got = detect.from_probe({"request": {"url": "https://s.test/api/c", "method": "POST", "body": json.dumps(body),
                                         "has_cookie": True}, "response_type": "text/event-stream", "response_text": sse},
                            "Hi there")
    assert got["request_field"] == "messages.1.content" and got["streaming"] and got["needs_login"]
    assert got["extra_fields"]["messages"][1]["content"] == "" and got["extra_fields"]["stream"] is True
    assert got["response_field"] == "result.text"
    det = detect.detect_chatbot(detect.DetectInput(page_url="https://s.test/", probe={
        "request": {"url": "https://s.test/api/c", "method": "POST", "body": json.dumps(body), "has_cookie": True},
        "response_type": "text/event-stream", "response_text": sse}), "Hi there")
    assert det.found and det.confidence == "high" and det.access == "browser_session" and det.probe_sent
    t = det.suggested_target
    assert t["request_field"] == "messages.1.content" and t["timeout_s"] == 90 and "Paste cURL" in det.how_to_test


# ---------------------------------------------------------------- whole scans (no browser)
def test_good_site_passes_and_its_chat_api_is_found():
    rep = scan("https://good.test/")
    assert rep.overall_verdict == "PASS", (rep.verdict_reason, [(f.severity, f.title) for f in rep.findings])
    assert not rep.rendered and any("No browser" in n or "turned off" in n for n in rep.notes)
    b = rep.chatbot
    assert b.found and b.kind == "custom" and b.endpoint == "https://good.test/api/chat"
    assert b.request_field == "message" and b.response_field == "reply" and b.confidence == "medium"
    assert b.suggested_target["url"] == "https://good.test/api/chat" and b.access == "public"
    assert {p.url.rsplit("/", 1)[-1] for p in rep.pages} >= {"", "privacy", "terms", "contact", "about"}
    assert not any(f.category == C.SECURITY and f.severity in (S.CRITICAL, S.HIGH) for f in rep.findings)
    assert not {"trust.no_privacy", "trust.no_terms", "trust.no_contact", "content.no_h1", "content.no_cta"} & rules(rep)
    for c in rep.categories:
        assert c.score is not None and 0 <= c.score <= 1
    assert render_website_markdown(rep).startswith("# Website evaluation: good.test")


def test_bad_site_fails_with_exposed_files_and_masked_key():
    rep = scan("https://bad.test/")
    assert rep.overall_verdict == "FAIL" and "critical" in rep.verdict_reason
    r = rules(rep)
    assert {"sec.exposed_env", "sec.exposed_git", "sec.js_secret.openai_key"} <= r
    # the SPA answers every unknown path with HTML: no false .env.local / .git/config / backups
    exposed = [f for f in rep.findings if f.rule.startswith("sec.exposed")]
    assert sorted(f.url.rsplit("/", 1)[-1] for f in exposed) == [".env", "HEAD"]
    key = next(f for f in rep.findings if f.rule == "sec.js_secret.openai_key")
    assert key.severity == S.CRITICAL and "Zx81Kq2LmN4pQ7rS9tUvW3yA5bC6dE0fGhJ" not in (key.snippet or "")
    env = next(f for f in rep.findings if f.rule == "sec.exposed_env")
    assert "hunter2hunter2" not in (env.snippet or "")
    assert {"content.no_title", "content.no_h1", "a11y.image-alt", "a11y.button-name", "a11y.label", "a11y.html-has-lang",
            "trust.no_privacy", "sec.version_disclosure", "sec.source_maps", "sec.clickjacking"} <= r
    img = next(f for f in rep.findings if f.rule == "a11y.image-alt")
    assert img.count == 4 and img.where and "img" in img.where
    # chat API read from main.js: question -> answer
    assert rep.chatbot.found and rep.chatbot.request_field == "question" and rep.chatbot.response_field == "answer"
    assert "trust.bot_no_privacy" in r
    assert all(f.id.startswith("W") for f in rep.findings)
    assert [f.severity for f in rep.findings] == sorted((f.severity for f in rep.findings),
                                                        key=[S.CRITICAL, S.HIGH, S.MEDIUM, S.LOW, S.INFO].index)


def test_quick_scan_is_lighter():
    rep = scan("https://bad.test/", depth="quick")
    assert len(rep.pages) == 1 and "sec.exposed_env" in rules(rep)
    assert not any(f.url and f.url.endswith("docker-compose.yml") for f in rep.findings)


def test_vendor_widget_gives_wrapper_settings():
    rep = scan("https://widget.test/")
    b = rep.chatbot
    assert b.found and b.kind == "vendor" and b.vendor == "Intercom" and b.access == "widget"
    assert b.wrapper_env["WRAPPER_MODE"] == "widget" and b.wrapper_env["WIDGET_URL"] == "https://widget.test/"
    assert b.suggested_target is None and "chat-wrapper" in b.how_to_test


def test_unreachable_and_error_pages_are_inconclusive():
    rep = scan("https://nowhere.test/")
    assert rep.overall_verdict == "INCONCLUSIVE" and "could not be loaded" in rep.verdict_reason
    four04 = {"err.test": _status_app(404)}
    cfg = WebsiteRunConfig(url="https://err.test/", authorized=True)
    rep = asyncio.run(run_website_eval(WebsiteJob("w2", cfg), settings(), transport=site_transport(four04),
                                       url_check=no_check))
    assert rep.overall_verdict == "INCONCLUSIVE" and "HTTP 404" in rep.verdict_reason


def _status_app(code: int):
    from fastapi import FastAPI
    from fastapi.responses import HTMLResponse
    app = FastAPI()

    @app.get("/{p:path}")
    def any_(p: str):
        return HTMLResponse("nope", status_code=code)
    return app


def test_ssrf_guard_blocks_private_hosts_and_redirects():
    s = settings(allow_local_targets=False)

    async def go():
        async with SafeFetcher(s) as web:
            direct = await web.get("http://127.0.0.1:9/")
        redirect_app = {"pub.test": _redirect_app("http://169.254.169.254/latest/meta-data")}

        async def only_pub_ok(url: str) -> None:
            if httpx.URL(url).host != "pub.test":
                from agent_tester.ssrf import UnsafeTargetError
                raise UnsafeTargetError("points to a private or local address")
        async with SafeFetcher(s, site_transport(redirect_app), only_pub_ok) as web:
            hop = await web.get("https://pub.test/")
        return direct, hop
    direct, hop = asyncio.run(go())
    assert direct.error == "blocked" and "private" in direct.error_text
    assert hop.error == "blocked" and hop.redirects == ["https://pub.test/"]


def _redirect_app(to: str):
    from fastapi import FastAPI
    from fastapi.responses import RedirectResponse
    app = FastAPI()

    @app.get("/")
    def r():
        return RedirectResponse(to)
    return app


# ---------------------------------------------------------------- with a (fake) browser
def fake_renderer(**kw):
    async def _render(url, settings, check, *, run_axe=True, keyboard=True, probe=False):
        r = render.RenderResult(ok=True, browser="fake", final_url=url, status=200, metrics=kw.get("metrics", {
            "ttfb": 120, "fcp": 900, "lcp": 5200, "cls": 0.31, "dcl": 1000, "load": 2500}))
        page = good_site_html = None  # noqa: F841
        r.html = kw.get("html", "")
        r.requests = kw.get("requests", [{"url": url, "method": "GET", "type": "document", "status": 200, "bytes": 3_000_000}])
        r.axe = kw.get("axe", [{"id": "color-contrast", "impact": "serious", "help": "Elements must have sufficient colour contrast",
                                "helpUrl": "https://dequeuniversity.com/rules/axe/color-contrast", "description": "Low contrast",
                                "count": 5, "nodes": [{"target": ".hero p", "html": "<p class=\"hero\">Hi</p>"}]}])
        r.keyboard = kw.get("keyboard", {"tabs": 12, "focused": 6, "no_visible_focus": ["a.nav", "button#go", "a.more"],
                                         "elements": []})
        r.probe = kw.get("probe") if probe else None
        return r
    return _render


def test_browser_results_feed_accessibility_speed_and_detection():
    from website_sites import GOOD_HTML
    probe = {"request": {"url": "https://good.test/api/chat", "method": "POST", "has_cookie": False, "has_auth": True,
                         "client_key_header": "x-api-key",
                         "body": json.dumps({"message": render.PROBE_TEXT, "session_id": "s1"})},
             "response_type": "application/json", "response_text": json.dumps({"reply": "Hello! I help with maths."})}
    rep = scan("https://good.test/", renderer=fake_renderer(html=GOOD_HTML, probe=probe))
    assert rep.rendered and rep.axe_ran and rep.browser == "fake"
    contrast = next(f for f in rep.findings if f.rule == "a11y.color-contrast")
    assert contrast.source == "axe" and contrast.severity == S.HIGH and contrast.where == ".hero p" and contrast.count == 5
    assert "a11y.focus_not_visible" in rules(rep)
    assert {"perf.lcp", "perf.cls", "perf.weight"} <= rules(rep)
    perf = next(c for c in rep.categories if c.category == C.PERFORMANCE)
    assert perf.score == rep.perf.score and rep.perf.score < 0.6 and rep.perf.lcp_ms == 5200
    b = rep.chatbot
    assert b.confidence == "high" and b.probe_sent and b.probe_reply == "Hello! I help with maths."
    assert b.suggested_target["extra_fields"] == {"session_id": "s1"}
    assert "sec.client_api_key" in rules(rep)


def test_quick_scan_never_sends_the_chat_probe():
    seen = {}

    async def spy(url, settings, check, **kw):
        seen.update(kw)
        return render.RenderResult(ok=False, error="nope")
    rep = scan("https://good.test/", depth="quick", renderer=spy)
    assert seen["probe"] is False and not rep.rendered and any("did not finish" in n for n in rep.notes)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_real_browser_probe_against_a_local_site():
    """End to end with a real headless browser: axe runs, Tab works, the chat probe finds /api/chat."""
    pytest.importorskip("playwright")
    import uvicorn
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(good_site(), host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    try:
        s = config.Settings(data_dir="data", app_env="dev", website_max_pages=2)
        cfg = WebsiteRunConfig(url=f"http://127.0.0.1:{port}/", authorized=True)
        rep = asyncio.run(run_website_eval(WebsiteJob("w9", cfg), s))
        if not rep.rendered:
            pytest.skip(f"no browser here: {rep.notes}")
        assert rep.axe_ran and rep.perf.fcp_ms is not None
        b = rep.chatbot
        assert b.probe_sent and b.confidence == "high", (b, rep.notes)
        assert b.endpoint == f"http://127.0.0.1:{port}/api/chat" and b.request_field == "message" and b.response_field == "reply"
    finally:
        server.should_exit = True


# ---------------------------------------------------------------- API
class FakeVerifier:
    def verify(self, token):
        return {"uid": token, "firebase": {"sign_in_provider": "google.com"}}


def H(uid="alice"):
    return {"Authorization": f"Bearer {uid}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VAULT_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MAX_RUNS_PER_USER_PER_DAY", "3")
    monkeypatch.setenv("WEBSITE_RENDER", "off")
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()
    from agent_tester.api import create_app
    app = create_app()
    app.dependency_overrides[auth.get_verifier] = FakeVerifier
    with TestClient(app) as c:
        runs = app.state.runs
        runs.website_transport = site_transport({"localhost": good_site()})
        runs.website_url_check = no_check
        yield c
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()


def wait_done(client, run_id, uid="alice", timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/runs/{run_id}", headers=H(uid)).json()
        if r["status"] in FINISHED:
            return r
        time.sleep(0.05)
    raise AssertionError(f"run did not finish: {r}")


def test_website_run_through_the_api(client):
    assert client.post("/website-runs", json={"url": "http://localhost/"}, headers=H()).status_code == 422
    r = client.post("/website-runs", json={"url": "http://localhost/", "authorized": True, "depth": "quick"}, headers=H())
    assert r.status_code == 202, r.text
    rec = r.json()
    assert rec["kind"] == "website" and rec["target_name"] == "localhost" and rec["generator_provider"] == "none"
    done = wait_done(client, rec["run_id"])
    assert done["status"] == "COMPLETED" and done["overall_verdict"] in ("PASS", "FAIL"), done
    rep = WebsiteReport.model_validate(client.get(f"/runs/{rec['run_id']}/website-report", headers=H()).json())
    assert rep.chatbot.found and rep.chatbot.endpoint == "http://localhost/api/chat"
    assert client.get(f"/runs/{rec['run_id']}/report", headers=H()).status_code == 409
    assert client.get(f"/runs/{rec['run_id']}/repo-report", headers=H()).status_code == 409
    md = client.get(f"/runs/{rec['run_id']}/report.md", headers=H())
    assert md.status_code == 200 and md.text.startswith("# Website evaluation: localhost")
    assert client.get(f"/runs/{rec['run_id']}/website-report", headers=H("mallory")).status_code == 404
    again = client.post(f"/runs/{rec['run_id']}/rerun", headers=H())
    assert again.status_code == 202 and again.json()["kind"] == "website"
    wait_done(client, again.json()["run_id"])
    s = config.get_settings()
    with db.connect(s.db_path) as conn:
        cfg_json, sealed = db.get_run_config(conn, "alice", rec["run_id"])
    assert json.loads(cfg_json)["depth"] == "quick" and sealed is None


def test_website_runs_share_limits_and_ssrf(client, monkeypatch):
    bad = client.post("/website-runs", json={"url": "ftp://x.com", "authorized": True}, headers=H())
    assert bad.status_code == 422
    monkeypatch.setenv("ALLOW_LOCAL_TARGETS", "false")
    config.get_settings.cache_clear()
    # settings are read when the app starts, so check the guard directly through a fresh app
    from agent_tester.api import create_app
    app = create_app()
    app.dependency_overrides[auth.get_verifier] = FakeVerifier
    with TestClient(app) as c2:
        r = c2.post("/website-runs", json={"url": "http://127.0.0.1:8000/", "authorized": True}, headers=H("bob"))
        assert r.status_code == 422 and "private or local" in r.text
    monkeypatch.delenv("ALLOW_LOCAL_TARGETS")
    config.get_settings.cache_clear()
    ids = []
    for _ in range(3):
        r = client.post("/website-runs", json={"url": "http://localhost/", "authorized": True, "depth": "quick"}, headers=H())
        assert r.status_code == 202, r.text
        ids.append(r.json()["run_id"])
        wait_done(client, ids[-1])
    assert client.post("/website-runs", json={"url": "http://localhost/", "authorized": True}, headers=H()).status_code == 429
