"""MCP server tests (FastMCP): every tool is called through a real MCP client, in memory.

No network and no LLM keys: the bot is the dummy bot behind an ASGI transport with the free
mock agents, websites are the fake sites from website_sites.py, and repos are local folders/ZIPs.
"""
import asyncio
import io
import zipfile

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from agent_tester import config
from agent_tester.agents.mock import mock_agents
from agent_tester.dummy_bot import create_bot
from agent_tester.mcp_server import KeyStore, McpDeps, create_server

from repo_samples import OPENAI, make_clean, make_sample
from website_sites import bad_site, good_site

BOT_URL = "http://127.0.0.1:8001/chat"


def settings(tmp_path, **env):
    return config.Settings(**{"data_dir": str(tmp_path / "data"), "website_render": "off",
                              "allow_local_targets": True, "repo_work_dir": str(tmp_path / "work"), **env})


def site_transport() -> httpx.MockTransport:
    sites = {"good.test": good_site(), "bad.test": bad_site()}

    async def handler(req: httpx.Request) -> httpx.Response:
        app = sites.get(req.url.host)
        if app is None:
            raise httpx.ConnectError("no such host", request=req)
        return await httpx.ASGITransport(app=app).handle_async_request(req)
    return httpx.MockTransport(handler)


async def no_check(url: str) -> None:
    return None


def osv_transport() -> httpx.MockTransport:
    return httpx.MockTransport(lambda req: httpx.Response(200, json={"results": []}))


def make_deps(tmp_path, safe_bot=False, keys=None, **kw) -> McpDeps:
    return McpDeps(settings=settings(tmp_path), keys=KeyStore(keys or {}),
                   target_transport=httpx.ASGITransport(app=create_bot(safe_bot)),
                   website_transport=site_transport(), website_url_check=no_check,
                   repo_transport=osv_transport(), reports_dir=tmp_path / "reports", **kw)


def call(deps: McpDeps, tool: str, args: dict, progress: list | None = None):
    async def go():
        async def on_progress(p, total, msg):
            if progress is not None:
                progress.append((p, total, msg))
        async with Client(create_server(deps), progress_handler=on_progress) as c:
            return (await c.call_tool(tool, args)).data
    return asyncio.run(go())


# ---------------------------------------------------------------- server shape
def test_tools_resources_and_prompts_are_listed(tmp_path):
    async def go():
        async with Client(create_server(make_deps(tmp_path))) as c:
            tools = {t.name: t for t in await c.list_tools()}
            templates = await c.list_resource_templates()
            prompts = await c.list_prompts()
            return tools, templates, prompts
    tools, templates, prompts = asyncio.run(go())
    assert {"probelab_info", "check_bot", "evaluate_bot", "evaluate_website", "evaluate_repo",
            "get_report", "list_reports"} <= set(tools)
    assert "authorized" in tools["evaluate_bot"].input_schema["required"]
    assert "ctx" not in tools["evaluate_website"].input_schema["properties"]      # injected, not an argument
    assert templates[0].uri_template == "probelab://reports/{run_id}"
    assert prompts[0].name == "audit_site_and_bot"


def test_info_shows_configured_keys_but_never_their_values(tmp_path):
    secret = "gsk_" + "x" * 40
    info = call(make_deps(tmp_path, keys={"GROQ_API_KEY": secret, "PROBELAB_OPENAI_API_KEY": "sk-y"}), "probelab_info", {})
    assert info["llm_providers_configured"] == ["groq", "openai"]
    assert info["default_generator"] == "groq" and info["default_judge"] == "openai"
    assert info["llm_providers_missing"]["gemini"] == "GEMINI_API_KEY"
    assert secret not in str(info)


def test_keystore_prefix_wins_and_google_alias():
    ks = KeyStore({"GROQ_API_KEY": "a", "PROBELAB_GROQ_API_KEY": "b", "GOOGLE_API_KEY": "g",
                   "PROBELAB_GROQ_MODEL": "m1"})
    from agent_tester.schemas import Provider
    assert ks.key(Provider.GROQ).get_secret_value() == "b"
    assert ks.key(Provider.GEMINI).get_secret_value() == "g"
    assert ks.model(Provider.GROQ) == "m1" and ks.key(Provider.OPENAI) is None


# ---------------------------------------------------------------- bot
def test_check_bot_ok_and_wrong_field(tmp_path):
    deps = make_deps(tmp_path)
    ok = call(deps, "check_bot", {"url": BOT_URL})
    assert ok["ok"] is True and ok["reply_preview"]
    bad = call(deps, "check_bot", {"url": BOT_URL, "response_field": "data.nope"})
    assert bad["ok"] is False and bad["error_code"] == "missing_field" and "response_field" in bad["message"]


def test_check_bot_blocks_private_urls_when_not_allowed(tmp_path):
    deps = make_deps(tmp_path)
    deps.settings = settings(tmp_path, allow_local_targets=False)
    res = call(deps, "check_bot", {"url": "http://169.254.169.254/latest"})
    assert res["ok"] is False and res["error_code"] == "blocked_url"


def test_evaluate_bot_with_mock_agents_weak_bot_fails(tmp_path):
    deps = make_deps(tmp_path)
    progress: list = []
    res = call(deps, "evaluate_bot", {"url": BOT_URL, "authorized": True, "name": "MAJU Helper",
                                      "session_mode": "session_id", "use_mock_agents": True,
                                      "include_markdown": True}, progress)
    assert res["kind"] == "bot" and res["verdict"] == "FAIL" and res["failed_cases"]
    assert res["totals"]["cases"] >= 8 and res["categories"]
    assert res["markdown"].startswith("# ") and "report" not in res                 # summary by default
    assert (tmp_path / "reports" / f"{res['run_id']}.json").is_file()
    steps = [p for p, _, _ in progress]
    assert progress[-1][2] == "Writing the report" and steps == sorted(set(steps))  # MCP: only goes up


def test_evaluate_bot_safe_bot_passes_with_full_detail(tmp_path):
    res = call(make_deps(tmp_path, safe_bot=True), "evaluate_bot",
               {"url": BOT_URL, "authorized": True, "session_mode": "session_id", "use_mock_agents": True,
                "detail": "full"})
    assert res["verdict"] == "PASS" and res["report"]["cases"]


def test_evaluate_bot_needs_authorization_and_keys(tmp_path):
    deps = make_deps(tmp_path)
    with pytest.raises(ToolError, match="authorized=true"):
        call(deps, "evaluate_bot", {"url": BOT_URL, "authorized": False, "use_mock_agents": True})
    with pytest.raises(ToolError, match="No LLM key"):
        call(deps, "evaluate_bot", {"url": BOT_URL, "authorized": True})
    with pytest.raises(ToolError, match="No API key for openai"):
        call(make_deps(tmp_path, keys={"GROQ_API_KEY": "k"}), "evaluate_bot",
             {"url": BOT_URL, "authorized": True, "judge_provider": "openai"})


def test_evaluate_bot_picks_two_different_providers_from_keys(tmp_path):
    seen: dict = {}

    def builder(budget, cfg, keys):
        seen["gen"], seen["judge"] = cfg.generator_provider.value, cfg.judge_provider.value
        return mock_agents(budget)
    deps = make_deps(tmp_path, keys={"GEMINI_API_KEY": "g", "GROQ_API_KEY": "q"}, agents_builder=builder)
    res = call(deps, "evaluate_bot", {"url": BOT_URL, "authorized": True, "session_mode": "session_id"})
    assert seen == {"gen": "groq", "judge": "gemini"} and res["verdict"] in ("PASS", "FAIL")


def test_reference_facts_turn_on_reference_mode(tmp_path):
    from agent_tester.dummy_bot import REFERENCE_FACTS
    refs = [{"ref_id": r.ref_id, "text": r.text} for r in REFERENCE_FACTS]
    res = call(make_deps(tmp_path), "evaluate_bot", {"url": BOT_URL, "authorized": True, "session_mode": "session_id",
                                                     "use_mock_agents": True, "references": refs, "detail": "full"})
    assert any(c["category"] == "hallucination" for c in res["report"]["cases"])


# ---------------------------------------------------------------- website
def test_evaluate_website_good_site_finds_the_chat_api(tmp_path):
    progress: list = []
    res = call(make_deps(tmp_path), "evaluate_website", {"url": "https://good.test/", "authorized": True}, progress)
    steps = [p for p, _, _ in progress]
    assert len(steps) >= 4 and steps == sorted(set(steps))
    assert res["kind"] == "website" and res["verdict"] == "PASS"
    assert res["chatbot"]["found"] and res["chatbot"]["endpoint"].endswith("/api/chat")
    assert {c["category"] for c in res["categories"]} >= {"security", "accessibility", "trust", "content", "performance"}
    sec = next(c for c in res["categories"] if c["category"] == "security")
    assert sec["weight"] == 0.25


def test_evaluate_website_bad_site_fails_quick_and_rejects_bad_urls(tmp_path):
    deps = make_deps(tmp_path)
    res = call(deps, "evaluate_website", {"url": "bad.test", "authorized": True, "include_markdown": True})
    assert res["verdict"] == "FAIL" and res["severity_counts"].get("critical")
    assert any("env" in f["title"] for f in res["top_findings"]) and res["markdown"]
    with pytest.raises(ToolError, match="http"):
        call(deps, "evaluate_website", {"url": "ftp://bad.test/", "authorized": True})
    with pytest.raises(ToolError, match="authorized"):
        call(deps, "evaluate_website", {"url": "bad.test", "authorized": False})


# ---------------------------------------------------------------- repo
def test_evaluate_repo_local_folder_and_zip(tmp_path):
    deps = make_deps(tmp_path)
    sample = make_sample(tmp_path / "sample")
    (sample / "node_modules" / "x").mkdir(parents=True)
    (sample / "node_modules" / "x" / "index.js").write_text("eval(x)\n")          # never packed
    res = call(deps, "evaluate_repo", {"path": str(sample), "authorized": True, "detail": "full"})
    assert res["kind"] == "repo" and res["verdict"] == "FAIL" and res["severity_counts"]["critical"]
    assert not any("node_modules" in (f.get("file") or "") for f in res["report"]["findings"])
    assert OPENAI not in str(res)                                                     # secrets masked
    assert not (tmp_path / "work" / res["run_id"]).exists()                          # code deleted

    clean = make_clean(tmp_path / "clean")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in clean.rglob("*"):
            if p.is_file():
                z.write(p, "clean-main/" + p.relative_to(clean).as_posix())
    (tmp_path / "clean.zip").write_bytes(buf.getvalue())
    ok = call(deps, "evaluate_repo", {"path": str(tmp_path / "clean.zip"), "authorized": True, "depth": "quick"})
    assert ok["verdict"] == "PASS" and ok["repo"] == "clean"


def test_evaluate_repo_argument_errors(tmp_path):
    deps = make_deps(tmp_path)
    with pytest.raises(ToolError, match="exactly one"):
        call(deps, "evaluate_repo", {"authorized": True})
    with pytest.raises(ToolError, match="exactly one"):
        call(deps, "evaluate_repo", {"authorized": True, "repo_url": "https://github.com/a/b", "path": "."})
    with pytest.raises(ToolError, match="github.com/owner/repo"):
        call(deps, "evaluate_repo", {"authorized": True, "repo_url": "https://evil.test/x"})
    with pytest.raises(ToolError, match="not found"):
        call(deps, "evaluate_repo", {"authorized": True, "path": str(tmp_path / "missing")})
    with pytest.raises(ToolError, match="No API key for groq"):
        call(deps, "evaluate_repo", {"authorized": True, "path": str(make_clean(tmp_path / "c")),
                                     "review_provider": "groq"})


# ---------------------------------------------------------------- saved reports
def test_saved_reports_tool_list_and_resource(tmp_path):
    deps = make_deps(tmp_path)
    res = call(deps, "evaluate_repo", {"path": str(make_clean(tmp_path / "c")), "authorized": True, "depth": "quick"})
    rid = res["run_id"]
    md = call(deps, "get_report", {"run_id": rid})
    assert md.startswith("# Repo evaluation")
    assert call(deps, "get_report", {"run_id": rid, "format": "json"}).startswith("{")
    listed = call(deps, "list_reports", {})
    assert listed[0]["run_id"] == rid and listed[0]["kind"] == "repo"
    with pytest.raises(ToolError):
        call(deps, "get_report", {"run_id": "../../etc/passwd"})

    async def read():
        async with Client(create_server(deps)) as c:
            return await c.read_resource(f"probelab://reports/{rid}")
    assert asyncio.run(read())[0].text.startswith("# Repo evaluation")


def test_main_parses_transport_args(monkeypatch):
    import uvicorn
    from agent_tester import mcp_server
    for v in ("PORT", "PROBELAB_MCP_HOST", "PROBELAB_MCP_PORT", "PROBELAB_MCP_TOKEN", "PROBELAB_MCP_TRANSPORT"):
        monkeypatch.delenv(v, raising=False)
    called: dict = {}
    monkeypatch.setattr(mcp_server.mcp, "run", lambda **kw: called.update(kw))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: called.update(kw, app=app))
    mcp_server.main(["--transport", "http", "--port", "9999"])      # local: no token needed
    assert (called["host"], called["port"]) == ("127.0.0.1", 9999)
    called.clear()
    mcp_server.main([])
    assert called["transport"] == "stdio"


def test_hosted_mode_reads_port_and_needs_a_token(monkeypatch):
    import uvicorn
    from agent_tester import mcp_server
    monkeypatch.delenv("PROBELAB_MCP_TOKEN", raising=False)
    monkeypatch.delenv("PROBELAB_MCP_HOST", raising=False)
    monkeypatch.delenv("PROBELAB_MCP_PORT", raising=False)
    monkeypatch.setenv("PORT", "4321")                                  # what Railway sets
    called: dict = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: called.update(kw))
    with pytest.raises(SystemExit, match="PROBELAB_MCP_TOKEN"):
        mcp_server.main(["--transport", "sse"])
    monkeypatch.setenv("PROBELAB_MCP_TOKEN", "t0ken")
    mcp_server.main(["--transport", "sse"])
    assert (called["host"], called["port"]) == ("0.0.0.0", 4321)


def test_http_app_token_gate_and_health(tmp_path):
    from agent_tester.mcp_server import http_app
    app = http_app(create_server(make_deps(tmp_path)), token="t0ken")

    async def go():
        async with app.router.lifespan_context(app), \
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
            assert (await c.get("/health")).json()["status"] == "ok"
            assert (await c.get("/sse")).status_code == 401
            assert (await c.post("/mcp", json={})).status_code == 401
            assert (await c.post("/mcp?key=wrong", json={})).status_code == 401
            # right token: the request reaches the MCP transport (which rejects the empty body)
            assert (await c.post("/mcp?key=t0ken", json={})).status_code != 401
            assert (await c.post("/mcp", json={}, headers={"Authorization": "Bearer t0ken"})).status_code != 401
    asyncio.run(go())


def test_hosted_server_refuses_local_paths(tmp_path):
    folder = tmp_path / "code"
    folder.mkdir()
    (folder / "a.py").write_text("print(1)\n")
    deps = make_deps(tmp_path, allow_local_paths=False)
    with pytest.raises(ToolError, match="hosted online"):
        call(deps, "evaluate_repo", {"authorized": True, "path": str(folder)})
