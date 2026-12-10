"""Auth-free targets: public bots (auth_type "none"), browser-session headers copied as
cURL (Cookie etc. as custom headers), and the /targets/check hints when a bot wants a login.
All offline: fake transports and the dummy bot in memory."""
import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_tester import auth, config
from agent_tester.config import Settings
from agent_tester.connector import TargetConnector
from agent_tester.dummy_bot import create_bot
from agent_tester.schemas import TargetConfig

BOT_URL = "http://127.0.0.1:8001/chat"
LOGIN_HEADERS = {"authorization", "x-api-key", "cookie"}


def run(coro):
    return asyncio.run(coro)


def recorder():
    seen: list[dict] = []
    def handler(req: httpx.Request):
        seen.append(dict(req.headers))
        return httpx.Response(200, json={"answer": "hi"})
    return seen, handler


def connector(target: TargetConfig, handler=None, app=None):
    transport = httpx.ASGITransport(app=app) if app is not None else httpx.MockTransport(handler)
    return TargetConnector(target, settings=Settings(_env_file=None), transport=transport,
                           retry_backoff_s=0)


def send_all(target: TargetConfig, handler, n=1):
    async def go():
        async with connector(target, handler) as c:
            return [await c.send(f"q{i}", f"c{i}") for i in range(n)]
    return run(go())


# ---------------------------------------------------------------- public bots
def test_none_is_the_default():
    assert TargetConfig(name="b", url=BOT_URL).auth_type == "none"


def test_no_auth_sends_no_login_headers():
    seen, handler = recorder()
    [ex] = send_all(TargetConfig(name="b", url=BOT_URL), handler)
    assert ex.success and ex.response == "hi"
    assert not LOGIN_HEADERS & set(seen[0])
    assert seen[0]["content-type"] == "application/json"


def test_leftover_token_is_dropped_when_auth_is_none():
    """A token typed in the form, then 'None' picked: it must never be sent or kept."""
    t = TargetConfig(name="b", url=BOT_URL, auth_type="none", auth_token="should-not-leak")
    assert t.auth_token is None
    seen, handler = recorder()
    send_all(t, handler)
    assert "should-not-leak" not in str(seen)


def test_leftover_token_is_not_sealed_for_run_again():
    from agent_tester.api import seal_target_secrets
    t = TargetConfig(name="b", url=BOT_URL, auth_type="none", auth_token="should-not-leak")
    assert seal_target_secrets(None, "u", "r", t) is None     # nothing to seal, vault untouched


def test_no_auth_against_the_dummy_bot_multi_turn():
    t = TargetConfig(name="b", url=BOT_URL, session_mode="session_id")
    async def go():
        async with connector(t, app=create_bot()) as c:
            return [await c.send(q, "c1", conversation_id="conv-1")
                    for q in ("What is the admission fee?", "And when do admissions close?")]
    a, b = run(go())
    assert a.success and b.success and a.response and b.response


def test_no_auth_still_reports_a_login_wall_as_data():
    def handler(req):
        return httpx.Response(401, json={"detail": "login required"})
    [ex] = send_all(TargetConfig(name="b", url=BOT_URL), handler)
    assert not ex.success and ex.error_code == "http_401" and ex.attempts == 1


# ---------------------------------------------------------------- browser session (cURL import)
def test_browser_session_headers_work_without_bot_login():
    """What the new-run page sends after 'Paste cURL': auth_type none + copied headers."""
    seen, handler = recorder()
    t = TargetConfig(name="b", url=BOT_URL, custom_headers={
        "Cookie": "session=abc; csrftoken=xyz", "X-CSRFToken": "xyz",
        "Origin": "https://bot.example.com", "Referer": "https://bot.example.com/chat",
    })
    send_all(t, handler, n=2)
    for h in seen:
        assert h["cookie"] == "session=abc; csrftoken=xyz" and h["x-csrftoken"] == "xyz"
        assert h["origin"] == "https://bot.example.com"
        assert "x-api-key" not in h


def test_copied_authorization_header_works_with_auth_none():
    """A JWT copied from the browser's own request needs no token from the bot's owner."""
    seen, handler = recorder()
    send_all(TargetConfig(name="b", url=BOT_URL,
                          custom_headers={"Authorization": "Bearer eyJ.copied.jwt"}), handler)
    assert seen[0]["authorization"] == "Bearer eyJ.copied.jwt"


def test_copied_user_agent_replaces_ours_instead_of_doubling():
    reqs: list[httpx.Request] = []
    def handler(req):
        reqs.append(req)
        return httpx.Response(200, json={"answer": "ok"})
    send_all(TargetConfig(name="b", url=BOT_URL, custom_headers={"user-agent": "Mozilla/5.0 Test"}),
             handler)
    assert reqs[0].headers.get_list("user-agent") == ["Mozilla/5.0 Test"]


def test_default_user_agent_when_none_copied():
    seen, handler = recorder()
    send_all(TargetConfig(name="b", url=BOT_URL), handler)
    assert seen[0]["user-agent"].startswith("AgentTester/")


# ---------------------------------------------------------------- /targets/check hints
@pytest.fixture
def client_with(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    from agent_tester.api import create_app, target_transport
    def make(handler=None):
        app = create_app()
        app.dependency_overrides[auth.get_verifier] = lambda: type(
            "V", (), {"verify": lambda self, t: {"uid": t, "firebase": {"sign_in_provider": "google.com"}}})()
        transport = httpx.MockTransport(handler) if handler else httpx.ASGITransport(app=create_bot())
        app.dependency_overrides[target_transport] = lambda: transport
        return TestClient(app)
    yield make
    config.get_settings.cache_clear()


H = {"Authorization": "Bearer alice"}


def test_check_public_bot_with_no_auth(client_with):
    with client_with() as c:
        r = c.post("/targets/check", json={"name": "MAJU", "url": BOT_URL, "auth_type": "none"}, headers=H)
    assert r.json()["ok"]


@pytest.mark.parametrize("code, words", [(401, "cURL"), (403, "cURL"), (404, "chat API"), (405, "POST")])
def test_check_explains_login_walls_and_wrong_urls(client_with, code, words):
    with client_with(lambda req: httpx.Response(code, text="nope")) as c:
        r = c.post("/targets/check", json={"name": "b", "url": BOT_URL}, headers=H).json()
    assert not r["ok"] and r["error_code"] == f"http_{code}" and words in r["message"]


# ---------------------------------------------------------------- extra body fields (from cURL)
def body_recorder():
    bodies: list = []
    def handler(req: httpx.Request):
        import json
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    return bodies, handler


def test_extra_fields_are_sent_and_the_question_wins():
    bodies, handler = body_recorder()
    t = TargetConfig(name="b", url=BOT_URL, response_field="choices.0.message.content",
                     extra_fields={"model": "bot-v2", "stream": False, "message": "old copied text"})
    [a, b] = send_all(t, handler, n=2)
    assert a.success and a.response == "ok"
    assert bodies[0] == {"model": "bot-v2", "stream": False, "message": "q0"}
    assert bodies[1]["message"] == "q1" and t.extra_fields["message"] == "old copied text"


def test_openai_style_body_with_message_list():
    bodies, handler = body_recorder()
    t = TargetConfig(name="b", url=BOT_URL, request_field="messages.1.content",
                     response_field="choices.0.message.content",
                     extra_fields={"messages": [{"role": "system", "content": "be nice"},
                                                {"role": "user", "content": "copied"}]})
    send_all(t, handler)
    assert bodies[0]["messages"] == [{"role": "system", "content": "be nice"}, {"role": "user", "content": "q0"}]


def test_nested_request_field_replaces_a_scalar():
    bodies, handler = body_recorder()
    send_all(TargetConfig(name="b", url=BOT_URL, request_field="input.text",
                          extra_fields={"input": "x", "lang": "ur"}), handler)
    assert bodies[0] == {"input": {"text": "q0"}, "lang": "ur"}


def test_extra_fields_size_limit():
    with pytest.raises(ValueError, match="longer than"):
        TargetConfig(name="b", url=BOT_URL, extra_fields={"x": "y" * 5000})


def test_request_field_past_the_list_is_an_error_not_a_crash():
    calls = []
    t = TargetConfig(name="b", url=BOT_URL, request_field="messages.5.content",
                     extra_fields={"messages": [{"role": "user", "content": ""}]})
    [ex] = send_all(t, lambda r: calls.append(r) or httpx.Response(200))
    assert ex.error_code == "bad_request_field" and not ex.success and calls == []


# ---------------------------------------------------------------- streaming (SSE) replies
def sse(*events: str) -> httpx.Response:
    body = "".join(f"data: {e}\n\n" for e in events)
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream; charset=utf-8"})


def test_sse_final_event_holds_the_answer():
    """Like a multi-agent app: progress events, then {"type": "done", "run": {...}}."""
    import json
    done = {"type": "done", "run": {"id": "r1", "result": {"answer": "Here is the plan.", "files": {"a.py": "x" * 90000}}}}
    resp = sse('{"type":"step","agent":"planner"}', '{"type":"step","agent":"coder"}', json.dumps(done))
    t = TargetConfig(name="b", url=BOT_URL, response_field="run.result.answer", extra_fields={"parent_id": None})
    [ex] = send_all(t, lambda req: resp)
    assert ex.success and ex.response == "Here is the plan." and not ex.truncated   # bigger than 64 KB is fine


def test_sse_openai_style_deltas_are_joined():
    resp = sse('{"choices":[{"delta":{"content":"Hel"}}]}', '{"choices":[{"delta":{"content":"lo!"}}]}', "[DONE]")
    [ex] = send_all(TargetConfig(name="b", url=BOT_URL), lambda req: resp)
    assert ex.success and ex.response == "Hello!"


def test_sse_plain_text_events():
    resp = sse("Hi ", "there")
    [ex] = send_all(TargetConfig(name="b", url=BOT_URL), lambda req: resp)
    assert ex.success and ex.response == "Hi there"


def test_sse_without_the_field_is_missing_field():
    resp = sse('{"type":"step"}', '{"type":"done","run":{}}')
    [ex] = send_all(TargetConfig(name="b", url=BOT_URL, response_field="run.result.answer"), lambda req: resp)
    assert not ex.success and ex.error_code == "missing_field"


def test_per_bot_timeout():
    assert TargetConfig(name="b", url=BOT_URL, timeout_s=120).timeout_s == 120
    with pytest.raises(ValueError):
        TargetConfig(name="b", url=BOT_URL, timeout_s=1000)
    c = connector(TargetConfig(name="b", url=BOT_URL, timeout_s=90), handler=lambda r: httpx.Response(200))
    assert c._client.timeout.read == 90
    run(c.aclose())
