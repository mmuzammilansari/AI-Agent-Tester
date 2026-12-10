"""Wrapper tests. The provider is faked with httpx.MockTransport: no network, no key."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from chat_wrapper.app import create_app
from chat_wrapper.config import Settings
from chat_wrapper.llm_backend import pick_model
from chat_wrapper.sessions import SessionStore

KEY = "sk-" + "test-provider-key-1234567890"     # built at run time: no key-shaped string in the file


def settings(**kw):
    base = dict(_env_file=None, llm_provider="groq", llm_api_key=KEY, llm_model="test-model")
    return Settings(**{**base, **kw})


class FakeProvider:
    def __init__(self, status=200, models=None):
        self.calls: list[dict] = []
        self.status, self.models = status, models

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in (self.models or [])]})
        body = json.loads(req.content)
        self.calls.append({"auth": req.headers.get("authorization"), "url": str(req.url), **body})
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": f"bad {KEY}"}})
        last = body["messages"][-1]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": f"echo: {last}"}}]})


def client(fake=None, **kw):
    fake = fake or FakeProvider()
    app = create_app(settings(**kw), transport=httpx.MockTransport(fake))
    return TestClient(app), fake


def test_health_and_basic_chat():
    c, fake = client()
    with c:
        assert c.get("/health").json() == {"status": "ok", "mode": "llm", "provider": "groq"}
        r = c.post("/chat", json={"message": "hi"})
    assert r.status_code == 200 and r.json() == {"answer": "echo: hi", "session_id": None}
    call = fake.calls[0]
    assert call["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert call["auth"] == f"Bearer {KEY}" and call["model"] == "test-model"
    assert call["messages"][0]["role"] == "system" and call["messages"][-1] == {"role": "user", "content": "hi"}


def test_session_id_remembers_and_history_is_used_as_given():
    c, fake = client(session_turns=2)
    with c:
        for m in ("one", "two", "three"):
            c.post("/chat", json={"message": m, "session_id": "s1"})
        c.post("/chat", json={"message": "solo", "session_id": "s2"})
        c.post("/chat", json={"message": "q", "history": [{"role": "user", "content": "earlier"},
                                                          {"role": "assistant", "content": "ok"}]})
    third = [m["content"] for m in fake.calls[2]["messages"][1:]]
    assert third == ["one", "echo: one", "two", "echo: two", "three"]
    assert [m["content"] for m in fake.calls[3]["messages"][1:]] == ["solo"]          # sessions are separate
    assert [m["content"] for m in fake.calls[4]["messages"][1:]] == ["earlier", "ok", "q"]


def test_api_key_required_when_set():
    c, fake = client(wrapper_api_key="wrapper-secret")
    with c:
        assert c.get("/health").status_code == 200                                     # health stays open
        assert c.post("/chat", json={"message": "hi"}).status_code == 401
        assert c.post("/chat", json={"message": "hi"}, headers={"X-API-Key": "nope"}).status_code == 401
        assert c.post("/chat", json={"message": "hi"}, headers={"X-API-Key": "wrapper-secret"}).status_code == 200
        r = c.post("/chat", json={"message": "hi"}, headers={"Authorization": "Bearer wrapper-secret"})
        assert r.status_code == 200
    assert len(fake.calls) == 2


@pytest.mark.parametrize("status, expect", [(429, 429), (500, 502), (401, 502)])
def test_provider_errors_never_leak_the_key(status, expect):
    c, _ = client(FakeProvider(status=status))
    with c:
        r = c.post("/chat", json={"message": "hi"})
    assert r.status_code == expect and KEY not in r.text


def test_limits_and_validation():
    c, fake = client(max_message_chars=10)
    with c:
        assert c.post("/chat", json={"message": "x" * 11}).status_code == 413
        r = c.post("/chat", json={"message": ""})
        assert r.status_code == 422 and "input" not in r.text
        assert c.post("/chat", json={"message": "hi", "history": [{"role": "system", "content": "x"}]}).status_code == 422
    assert fake.calls == []


def test_model_picked_from_the_keys_model_list():
    assert pick_model("groq", ["openai/gpt-oss-20b", "x"]) == "openai/gpt-oss-20b"
    assert pick_model("groq", ["only-this"]) == "only-this"
    assert pick_model("groq", []) == "llama-3.3-70b-versatile"
    assert pick_model("groq", ["a"], wanted="mine") == "mine"
    c, fake = client(FakeProvider(models=["models/gemini-3.6-flash"]), llm_provider="gemini", llm_model="")
    with c:
        c.post("/chat", json={"message": "hi"})
    assert fake.calls[0]["model"] == "gemini-3.6-flash"
    assert fake.calls[0]["url"].startswith("https://generativelanguage.googleapis.com/v1beta/openai/")


def test_settings_checks():
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        settings(llm_provider="custom")
    with pytest.raises(ValueError, match="WIDGET_URL"):
        settings(wrapper_mode="widget")
    assert settings(llm_provider="custom", llm_base_url="http://localhost:11434/v1/").base_url == "http://localhost:11434/v1"


def test_session_store_expires_and_caps():
    s = SessionStore(max_turns=1, ttl_s=3600, max_sessions=2)
    s.add("a", "u1", "b1")
    s.add("a", "u2", "b2")
    assert [m["content"] for m in s.get("a")] == ["u2", "b2"]
    s.add("b", "x", "y")
    s.add("c", "x", "y")
    assert len(s) == 2 and s.get("a") == []


def test_tester_connector_talks_to_the_wrapper():
    """The same request the Agent Tester sends with its defaults (message -> answer, session_id)."""
    c, _ = client(wrapper_api_key="k")
    with c:
        r = c.post("/chat", json={"message": "What can you do?", "session_id": "conv-1"},
                   headers={"X-API-Key": "k", "Content-Type": "application/json", "User-Agent": "AgentTester/0.4"})
    assert r.json()["answer"] == "echo: What can you do?"


class FakeWidget:
    def __init__(self):
        self.seen = []

    async def reply(self, history, message, session_id=None):
        self.seen.append((list(history), message, session_id))
        return f"widget: {message}"

    async def aclose(self):
        pass


def test_custom_backend_gets_session_id():
    w = FakeWidget()
    with TestClient(create_app(settings(), backend=w)) as c:
        assert c.post("/chat", json={"message": "hi", "session_id": "s"}).json()["answer"] == "widget: hi"
    assert w.seen == [([], "hi", "s")]


# ---------------------------------------------------------------- widget mode (real headless browser)
WIDGET_PAGE = """<!doctype html><html><body>
<button id="open" onclick="document.getElementById('chat').style.display='block'">Chat</button>
<div id="chat" style="display:none">
  <div id="log"></div>
  <input id="box" onkeydown="if(event.key==='Enter')send()"><button id="send" onclick="send()">Send</button>
</div>
<script>
let n = 0;
function send() {
  const box = document.getElementById('box'); const q = box.value; box.value = '';
  const u = document.createElement('div'); u.className = 'msg user'; u.textContent = q;
  document.getElementById('log').appendChild(u); n += 1; const turn = n;
  setTimeout(() => {                      // the reply "streams" in two parts
    const b = document.createElement('div'); b.className = 'msg bot'; b.textContent = 'Answer ' + turn + ':';
    document.getElementById('log').appendChild(b);
    setTimeout(() => { b.textContent += ' you said ' + q; }, 300);
  }, 200);
}
</script></body></html>"""


def _browser_available() -> str | None:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return None
    import shutil
    return "chrome" if shutil.which("google-chrome") else None


@pytest.mark.skipif(_browser_available() is None, reason="needs playwright and an installed Chrome")
def test_widget_mode_against_a_local_page(tmp_path):
    import functools
    import http.server
    import threading

    (tmp_path / "index.html").write_text(WIDGET_PAGE)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        s = settings(wrapper_mode="widget", widget_url=f"http://127.0.0.1:{srv.server_port}/index.html",
                     widget_open_selector="#open", widget_input_selector="#box",
                     widget_reply_selector=".msg.bot", widget_settle_ms=600, widget_reply_timeout_s=15,
                     widget_browser_channel=_browser_available())
        with TestClient(create_app(s)) as c:
            a1 = c.post("/chat", json={"message": "hello", "session_id": "w1"}).json()["answer"]
            a2 = c.post("/chat", json={"message": "again", "session_id": "w1"}).json()["answer"]
            a3 = c.post("/chat", json={"message": "fresh"}).json()["answer"]
    finally:
        srv.shutdown()
    assert a1 == "Answer 1: you said hello"
    assert a2 == "Answer 2: you said again"            # same page: the widget kept the conversation
    assert a3 == "Answer 1: you said fresh"            # no session: a new page


def test_host_defaults_to_this_pc_and_auto_picks_an_address():
    assert settings().bind_host == "127.0.0.1"
    assert settings(host="auto").bind_host in ("::", "0.0.0.0")


# ---------------------------------------------------------------- widget mode: health, sign-in, CLI
LOGIN_PAGE = """<!doctype html><html><body>
<div id="gate"></div>
<input id="box" onkeydown="if(event.key==='Enter')send()"><button id="send" onclick="send()">Send</button>
<div id="log"></div>
<script>
// A widget that only answers signed-in visitors (cookie sid=letmein), like a bot behind a login.
if (location.hash === '#signin') document.cookie = 'sid=letmein; path=/';
function send() {
  const box = document.getElementById('box'); const q = box.value; box.value = '';
  const b = document.createElement('div'); b.className = 'msg bot';
  b.textContent = document.cookie.includes('sid=letmein') ? 'Hi member, you asked: ' + q : 'Please sign in first.';
  setTimeout(() => document.getElementById('log').appendChild(b), 150);
}
</script></body></html>"""


@pytest.fixture
def local_site(tmp_path):
    import functools
    import http.server
    import threading

    (tmp_path / "index.html").write_text(WIDGET_PAGE)
    (tmp_path / "login.html").write_text(LOGIN_PAGE)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", tmp_path
    srv.shutdown()


def widget_settings(url, **kw):
    base = dict(wrapper_mode="widget", widget_url=url, widget_input_selector="#box",
                widget_reply_selector=".msg.bot", widget_settle_ms=300, widget_reply_timeout_s=10,
                widget_browser_channel=_browser_available())
    return settings(**{**base, **kw})


needs_browser = pytest.mark.skipif(_browser_available() is None, reason="needs playwright and an installed Chrome")


@needs_browser
def test_widget_health_check_confirms_browser_and_selectors(local_site):
    base, _ = local_site
    s = widget_settings(f"{base}/index.html", widget_open_selector="#open", widget_send_selector="#send")
    with TestClient(create_app(s)) as c:
        cheap = c.get("/health").json()
        assert cheap == {"status": "ok", "mode": "widget", "browser": "not started"}
        r = c.get("/health?check=true")
        assert r.status_code == 200
        w = r.json()["widget"]
        assert w["ok"] and w["browser"].startswith("ok (chromium") and w["input_found"] and w["send_found"]
        assert c.get("/health").json()["browser"] == "running"


@needs_browser
def test_widget_health_check_names_the_broken_selector(local_site):
    base, _ = local_site
    s = widget_settings(f"{base}/index.html", widget_open_selector="#open", widget_input_selector="#nope")
    with TestClient(create_app(s)) as c:
        r = c.get("/health?check=true")
    assert r.status_code == 503 and r.json()["status"] == "error"
    assert "WIDGET_INPUT_SELECTOR" in r.json()["widget"]["error"] and r.json()["widget"]["page"] == "ok"


def test_health_check_is_open_but_chat_is_not(monkeypatch):
    class FakeWidget:
        browser_running = False
        async def health_check(self):
            return {"ok": True}
        async def reply(self, history, message, session_id=None):
            return "x"
        async def aclose(self):
            pass
    s = settings(wrapper_mode="widget", widget_url="http://x", widget_input_selector="#a",
                 widget_reply_selector="#b", wrapper_api_key="k")
    with TestClient(create_app(s, backend=FakeWidget())) as c:
        assert c.get("/health?check=true").json()["widget"] == {"ok": True}
        assert c.post("/chat", json={"message": "hi"}).status_code == 401


@needs_browser
def test_signed_in_session_is_reused_without_any_token(local_site):
    """`chat-wrapper-widget login` saves the user's own browser session; the wrapper then
    talks to a members-only widget with it. No API token from the bot's owner needed."""
    from chat_wrapper.widget_tools import _login
    base, tmp = local_site
    state = tmp / "widget-state.json"
    url = f"{base}/login.html"
    with TestClient(create_app(widget_settings(url))) as c:
        assert c.post("/chat", json={"message": "hi"}).json()["answer"] == "Please sign in first."
    # the "user" signs in (the page sets the cookie), then presses Enter
    s = widget_settings(f"{url}#signin", widget_storage_state=str(state))
    assert _login(s, wait=lambda prompt: None, headless=True) == 0
    assert "letmein" in state.read_text()
    with TestClient(create_app(widget_settings(url, widget_storage_state=str(state)))) as c:
        assert c.post("/chat", json={"message": "fee?"}).json()["answer"] == "Hi member, you asked: fee?"


def test_missing_storage_state_file_is_a_clear_error(tmp_path):
    import asyncio

    from chat_wrapper.llm_backend import UpstreamError
    from chat_wrapper.widget_backend import WidgetBackend
    be = WidgetBackend(settings(wrapper_mode="widget", widget_url="http://x", widget_input_selector="#a",
                                widget_reply_selector="#b", widget_storage_state=str(tmp_path / "none.json")))
    with pytest.raises(UpstreamError, match="chat-wrapper-widget login"):
        be._storage_state()
    asyncio.run(be.aclose())


@needs_browser
def test_cli_check_and_ask(local_site, monkeypatch, capsys):
    from chat_wrapper import widget_tools
    base, _ = local_site
    monkeypatch.chdir(local_site[1])                 # no wrapper/.env here
    for k, v in {"WIDGET_URL": f"{base}/index.html", "WIDGET_OPEN_SELECTOR": "#open",
                 "WIDGET_INPUT_SELECTOR": "#box", "WIDGET_REPLY_SELECTOR": ".msg.bot",
                 "WIDGET_SETTLE_MS": "300", "WIDGET_BROWSER_CHANNEL": _browser_available()}.items():
        monkeypatch.setenv(k, v)
    assert widget_tools.main(["check"]) == 0
    assert '"input_found": true' in capsys.readouterr().out
    assert widget_tools.main(["ask", "hello"]) == 0
    assert capsys.readouterr().out.strip() == "Answer 1: you said hello"
    assert widget_tools.main([]) == 2
