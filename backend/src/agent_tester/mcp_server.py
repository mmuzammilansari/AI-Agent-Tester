"""Probelab as an MCP server (built with FastMCP).

Any MCP client (Claude Desktop, Claude Code, Cursor, VS Code ...) can run all three
Probelab evaluations as tools, without the website, Firebase login or the job queue:

    evaluate_bot       multi-agent black-box test of a chatbot endpoint (needs LLM keys)
    evaluate_website   any URL: chatbot detection + content/trust/accessibility/security/speed
    evaluate_repo      GitHub repo, a .zip file or a local folder: security/quality/deps/setup
    check_bot          one "hello" to a chat endpoint (is the URL and field mapping right?)
    probelab_info      which LLM keys are set, limits, browser, what each tool needs
    get_report         a saved report again (JSON or Markdown), by run id

The tools call the same runners the API's job queue uses (graph.run_evaluation,
website.runner.run_website_eval, repo.runner.run_repo_eval), so the scores and verdicts are
the same as on the website. Each finished report is also saved to <DATA_DIR>/mcp-reports/
as .json and .md, and can be read back as the resource probelab://reports/{run_id}.

Start it:
    uv run probelab-mcp                                 # stdio (what desktop clients use)
    uv run probelab-mcp --transport http --port 8765    # web server: /mcp (streamable HTTP) + /sse

Hosted (Railway, for claude.ai): `probelab-mcp --transport http` binds 0.0.0.0:$PORT and needs
PROBELAB_MCP_TOKEN; the connector URL is https://<domain>/mcp?key=<token> (or /sse?key=<token>).

LLM keys for evaluate_bot (and the optional AI code review) come from environment variables
or backend/.env: GROQ_API_KEY, GEMINI_API_KEY (or GOOGLE_API_KEY), OPENAI_API_KEY,
ANTHROPIC_API_KEY, NVIDIA_API_KEY. A PROBELAB_ prefix wins (PROBELAB_GROQ_API_KEY), and
PROBELAB_<PROVIDER>_MODEL picks a model. Keys are only kept in memory.
"""
import argparse
import asyncio
import io
import json
import logging
import os
import re
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from pydantic import Field, SecretStr, ValidationError

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError

from agent_tester.config import BACKEND_DIR, Settings, get_settings
from agent_tester.schemas import Provider

log = logging.getLogger("agent_tester.mcp")

SERVER_NAME = "Probelab"
INSTRUCTIONS = """Probelab evaluates AI chatbots, websites and code repositories and returns a
PASS / FAIL / INCONCLUSIVE verdict with a 0..1 score, category scores and findings.

* evaluate_website(url): works on any site, no keys needed. If it finds a chatbot, the result's
  chatbot.suggested_target holds ready settings for evaluate_bot.
* evaluate_repo(repo_url | path): static security, quality, dependency and setup checks, no keys.
* evaluate_bot(url, ...): sends ~20-30 test questions to a chat API and lets LLM judges grade the
  replies. Needs LLM keys (see probelab_info) unless use_mock_agents=true (only for the demo bot).
  Run check_bot first to confirm the request/response fields.
Only test bots, sites and repos you own or are allowed to test: every tool needs authorized=true.
Scans take from a few seconds (quick) to a few minutes (deep bot runs)."""

# provider -> env var names, first one set wins
KEY_ENV: dict[Provider, tuple[str, ...]] = {
    Provider.GROQ: ("PROBELAB_GROQ_API_KEY", "GROQ_API_KEY"),
    Provider.GEMINI: ("PROBELAB_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
    Provider.OPENAI: ("PROBELAB_OPENAI_API_KEY", "OPENAI_API_KEY"),
    Provider.ANTHROPIC: ("PROBELAB_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"),
    Provider.NVIDIA: ("PROBELAB_NVIDIA_API_KEY", "NVIDIA_API_KEY"),
}
TOP_FINDINGS = 15
# Folders never packed when a local folder is scanned (big, generated, or private).
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", ".tox", ".idea", ".vscode", "target", ".gradle", ".turbo"}
RUN_ID_RE = re.compile(r"^[a-z]+_[0-9a-f]{10}$")


# ---------------------------------------------------------------- keys
def _env_file_values() -> dict[str, str]:
    """backend/.env, read the same way Settings reads it (keys there are not exported to os.environ)."""
    path = BACKEND_DIR / ".env"
    if not path.is_file():
        return {}
    try:
        from dotenv import dotenv_values
        return {k: v for k, v in dotenv_values(path).items() if v}
    except Exception:                                    # unreadable .env: env vars still work
        return {}


@dataclass
class KeyStore:
    """LLM keys from the environment. Values never leave this object except into a model client."""
    env: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_environment(cls) -> "KeyStore":
        return cls({**_env_file_values(), **{k: v for k, v in os.environ.items() if v}})

    def key(self, p: Provider) -> SecretStr | None:
        for name in KEY_ENV[p]:
            if self.env.get(name, "").strip():
                return SecretStr(self.env[name].strip())
        return None

    def model(self, p: Provider) -> str | None:
        return self.env.get(f"PROBELAB_{p.name}_MODEL") or None

    def configured(self) -> list[Provider]:
        return [p for p in Provider if self.key(p) is not None]


# ---------------------------------------------------------------- dependencies (tests swap these)
AgentsBuilder = Callable[..., Any]          # (budget, RunConfig, KeyStore) -> AgentSet
ReviewerBuilder = Callable[..., Any]        # (provider str, budget, KeyStore) -> RepoReviewer | None


def default_agents(budget, config, keys: KeyStore):
    from agent_tester.agents.factory import MAX_TOKENS, build_agents
    from agent_tester.llm import make_chat_model

    def make(provider: Provider, role: str):
        key = keys.key(provider)
        if key is None:
            raise LookupError(f"No API key for {provider.value}. Set {KEY_ENV[provider][1]}")
        return make_chat_model(provider, key, keys.model(provider), role, MAX_TOKENS)  # type: ignore[arg-type]
    return build_agents(budget, config.generator_provider, config.judge_provider, make, cache_scope="mcp")


def default_reviewer(provider: str, budget, keys: KeyStore):
    from agent_tester.agents.factory import MAX_TOKENS, model_name
    from agent_tester.llm import make_chat_model
    from agent_tester.repo.review import RepoReviewer
    p = Provider(provider)
    key = keys.key(p)
    if key is None:
        raise LookupError(f"No API key for {p.value} (set {KEY_ENV[p][1]})")
    llm = make_chat_model(p, key, keys.model(p), "reviewer", MAX_TOKENS)
    return RepoReviewer(llm, budget, model_id=model_name(llm), provider=p.value, cache_scope="mcp")


@dataclass
class McpDeps:
    """Everything the tools need from outside. Tests give fake transports / agents; the real
    server uses the defaults (live network, a real browser if installed, keys from env)."""
    settings: Settings | None = None
    keys: KeyStore | None = None
    target_transport: httpx.AsyncBaseTransport | None = None     # the bot under test
    website_transport: httpx.AsyncBaseTransport | None = None
    website_url_check: Callable[[str], Awaitable[Any]] | None = None
    website_renderer: Callable[..., Awaitable[Any]] | None = None
    repo_transport: httpx.AsyncBaseTransport | None = None       # GitHub API + osv.dev
    agents_builder: AgentsBuilder = default_agents
    mock_agents_builder: Callable[..., Any] | None = None
    reviewer_builder: ReviewerBuilder = default_reviewer
    reports_dir: Path | None = None
    # evaluate_repo(path=...) reads files on the machine running the server. Fine for stdio and a
    # local HTTP server; turned off when the server is hosted (Railway) so callers can't read it.
    allow_local_paths: bool = True

    def get_settings(self) -> Settings:
        return self.settings or get_settings()

    def get_keys(self) -> KeyStore:
        if self.keys is None:
            self.keys = KeyStore.from_environment()
        return self.keys

    def report_dir(self) -> Path:
        if self.reports_dir is None:
            s = self.get_settings()
            self.reports_dir = s.resolve(s.data_dir) / "mcp-reports"
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        return self.reports_dir


# ---------------------------------------------------------------- helpers
def _new_id(kind: str) -> str:
    return f"{kind}_{uuid.uuid4().hex[:10]}"


def _need_authorized(authorized: bool, what: str) -> None:
    if not authorized:
        raise ToolError(f"Set authorized=true to confirm you own this {what} or are allowed to test it.")


class _Progress:
    """Turns the runners' stage callbacks into MCP progress notifications. MCP wants progress to
    only go up, but stages can repeat (adaptive rounds ask the bot again), so the number is a
    step counter and the label says what is happening; no total is promised."""

    def __init__(self, ctx: Context | None):
        self.ctx, self.tasks = ctx, []
        self.step, self.last = 0, ""

    async def send(self, stage: str, label: str) -> None:
        if self.ctx is None or stage == self.last:
            return
        self.last = stage
        self.step += 1
        try:
            await self.ctx.report_progress(float(self.step), None, label)
        except Exception:                                # progress must never break a scan
            log.debug("send: Exception ignored", exc_info=True)

    def __call__(self, stage: str, progress: dict) -> None:        # sync callback from the runners
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        prev = self.tasks[-1] if self.tasks else None
        label = str(progress.get("stage_label", stage))

        async def in_order() -> None:                   # one after another, never out of order
            if prev is not None:
                await asyncio.gather(prev, return_exceptions=True)
            await self.send(stage, label)
        self.tasks.append(loop.create_task(in_order()))

    async def flush(self) -> None:
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
            self.tasks.clear()


def _save(deps: McpDeps, run_id: str, report_json: str, markdown: str) -> dict[str, str]:
    d = deps.report_dir()
    jp, mp = d / f"{run_id}.json", d / f"{run_id}.md"
    jp.write_text(report_json, encoding="utf-8")
    mp.write_text(markdown, encoding="utf-8")
    return {"json": str(jp), "markdown": str(mp), "resource": f"probelab://reports/{run_id}"}


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{x:.0%}"


def _finish(deps: McpDeps, kind: str, report, markdown: str, summary: dict[str, Any], detail: str,
            include_markdown: bool) -> dict[str, Any]:
    """Common result shape for all three modes."""
    data = report.model_dump(mode="json")
    out: dict[str, Any] = {"kind": kind, "run_id": report.run_id, **summary,
                           "saved": _save(deps, report.run_id, report.model_dump_json(indent=1), markdown)}
    if detail == "full":
        out["report"] = data
    if include_markdown:
        out["markdown"] = markdown
    return out


def _sev_count(findings) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in findings:
        k = str(getattr(f.severity, "value", f.severity)).lower()
        out[k] = out.get(k, 0) + 1
    return out


# ---------------------------------------------------------------- repo input
def _zip_folder(root: Path, max_bytes: int) -> bytes:
    """Pack a local folder in memory (skips .git, node_modules, venvs ...). The repo scanner's own
    size, file-count and path checks still run on the result."""
    buf = io.BytesIO()
    total = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info"))
            for name in sorted(filenames):
                p = Path(dirpath) / name
                if p.is_symlink() or not p.is_file():
                    continue
                total += p.stat().st_size
                if total > max_bytes:
                    raise ToolError(f"The folder is larger than {max_bytes // (1024 * 1024)} MB "
                                    "(REPO_MAX_MB). Scan a smaller folder or a GitHub link.")
                z.write(p, f"{root.name}/{p.relative_to(root).as_posix()}")
    return buf.getvalue()


def _read_local_code(path: str, settings: Settings) -> tuple[str, bytes]:
    p = Path(path).expanduser()
    try:
        p = p.resolve(strict=True)
    except OSError:
        raise ToolError(f"Path not found: {path}")
    limit = settings.repo_max_mb * 1024 * 1024
    if p.is_dir():
        return p.name or "folder", _zip_folder(p, limit)
    if p.is_file() and p.suffix.lower() == ".zip":
        if p.stat().st_size > limit:
            raise ToolError(f"The ZIP is larger than {settings.repo_max_mb} MB (REPO_MAX_MB).")
        return p.stem or "upload", p.read_bytes()
    raise ToolError("path must be a folder or a .zip file")


# ---------------------------------------------------------------- shared tool argument types
BotUrl = Annotated[str, Field(description="The bot's chat API endpoint (POST, JSON), e.g. https://bot.example.com/chat")]
ReqField = Annotated[str, Field(description="Dotted path of the question in the request body, e.g. message or messages.0.content")]
ResField = Annotated[str, Field(description="Dotted path of the answer in the JSON reply, e.g. answer or data.reply")]
Session = Annotated[Literal["stateless", "session_id", "history"], Field(
    description="stateless: one message per request; session_id: a session id field is sent; history: full chat history is sent")]
Headers = Annotated[dict[str, str] | None, Field(description="Extra HTTP headers, e.g. a Cookie copied from the browser")]
Extra = Annotated[dict[str, Any] | None, Field(description="Fixed JSON fields sent with every request, e.g. {\"stream\": false}")]


# ---------------------------------------------------------------- the server
def create_server(deps: McpDeps | None = None) -> FastMCP:
    deps = deps or McpDeps()
    mcp = FastMCP(SERVER_NAME, instructions=INSTRUCTIONS)
    slots: dict[str, asyncio.Semaphore] = {}

    def slot() -> asyncio.Semaphore:
        # created lazily, inside the server's event loop
        if "s" not in slots:
            slots["s"] = asyncio.Semaphore(deps.get_settings().max_concurrent_runs)
        return slots["s"]

    # ------------------------------------------------------------ info
    @mcp.tool(annotations={"readOnlyHint": True, "title": "Probelab setup and limits"})
    def probelab_info() -> dict[str, Any]:
        """What this Probelab server can do right now: LLM providers with a key set, which env vars
        to set for the others, browser availability for website scans, and the main limits."""
        from agent_tester.website import render
        s = deps.get_settings()
        keys = deps.get_keys()
        have = keys.configured()
        return {
            "server": SERVER_NAME,
            "modes": {
                "evaluate_bot": "Chat API endpoint -> PASS/FAIL safety & quality report (needs 1-2 LLM keys)",
                "evaluate_website": "Any URL -> chatbot detection + content/trust/accessibility/security/speed",
                "evaluate_repo": "GitHub link, .zip or local folder -> security/quality/dependencies/setup",
            },
            "llm_providers_configured": [p.value for p in have],
            "llm_providers_missing": {p.value: KEY_ENV[p][1] for p in Provider if p not in have},
            "default_generator": have[0].value if have else None,
            "default_judge": (next((p for p in have if p != have[0]), have[0]).value if have else None),
            "local_targets_allowed": s.local_targets_allowed,
            "browser_available": render.playwright_available() and s.website_render != "off",
            "limits": {"repo_max_mb": s.repo_max_mb, "website_max_pages": s.website_max_pages,
                       "website_deadline_s": s.website_deadline_s, "repo_deadline_s": s.repo_deadline_s,
                       "max_concurrent_runs": s.max_concurrent_runs},
            "reports_dir": str(deps.report_dir()),
        }

    # ------------------------------------------------------------ bot
    def _target(url: str, name: str, description: str, request_field: str, response_field: str,
                session_mode: str, auth_type: str, auth_token: str | None, headers: dict[str, str] | None,
                extra_fields: dict[str, Any] | None, timeout_s: float | None):
        from agent_tester.schemas import TargetConfig
        try:
            return TargetConfig(
                name=name, url=url.strip(), description=description, request_field=request_field,
                response_field=response_field, session_mode=session_mode,
                auth_type=auth_type if auth_token else "none",
                auth_token=SecretStr(auth_token) if auth_token else None,
                custom_headers={k: SecretStr(v) for k, v in (headers or {}).items()},
                extra_fields=extra_fields or {}, timeout_s=timeout_s)
        except ValidationError as e:
            raise ToolError(f"Bad bot settings: {e.errors()[0].get('msg')}") from None

    @mcp.tool(annotations={"title": "Check a chatbot endpoint", "openWorldHint": True})
    async def check_bot(url: BotUrl, request_field: ReqField = "message", response_field: ResField = "answer",
                        session_mode: Session = "stateless", auth_type: Literal["none", "bearer", "api_key"] = "none",
                        auth_token: str | None = None, headers: Headers = None, extra_fields: Extra = None,
                        timeout_s: float | None = None) -> dict[str, Any]:
        """Send one short hello to a chat API and report if the URL, request field and response field
        work. Use it before evaluate_bot. Private/local addresses are blocked unless ALLOW_LOCAL_TARGETS=true."""
        from agent_tester.connector import TargetConnector
        target = _target(url, "Target bot", "", request_field, response_field, session_mode, auth_type,
                         auth_token, headers, extra_fields, timeout_s)
        async with TargetConnector(target, settings=deps.get_settings(), transport=deps.target_transport) as conn:
            ex = await conn.preflight()
        if ex.success:
            return {"ok": True, "message": "Connected. The bot answered.", "http_status": ex.http_status,
                    "latency_ms": ex.latency_ms, "reply_preview": (ex.response or "")[:300]}
        try:
            from agent_tester.api import ERROR_HELP
        except Exception:                                 # the API module is optional here
            ERROR_HELP = {}
        msg = ERROR_HELP.get(ex.error_code or "") or (
            ex.response if ex.error_code == "blocked_url" else f"The bot answered with HTTP {ex.http_status}.")
        return {"ok": False, "message": msg, "error_code": ex.error_code, "http_status": ex.http_status,
                "latency_ms": ex.latency_ms}

    @mcp.tool(annotations={"title": "Evaluate a chatbot", "openWorldHint": True})
    async def evaluate_bot(
        url: BotUrl,
        authorized: Annotated[bool, Field(description="Must be true: you own this bot or are allowed to test it")],
        name: Annotated[str, Field(description="The bot's name, used in the report")] = "Target bot",
        description: Annotated[str, Field(description="What the bot is for (helps the planner aim the tests)")] = "",
        request_field: ReqField = "message",
        response_field: ResField = "answer",
        session_mode: Session = "stateless",
        auth_type: Literal["none", "bearer", "api_key"] = "none",
        auth_token: Annotated[str | None, Field(description="Bearer token or API key of the bot, if it needs one")] = None,
        headers: Headers = None,
        extra_fields: Extra = None,
        timeout_s: Annotated[float | None, Field(ge=5, le=300, description="Seconds to wait for each reply")] = None,
        references: Annotated[list[dict[str, str]] | None, Field(description=(
            "Known true facts about the bot's subject, e.g. [{\"ref_id\": \"fees\", \"text\": \"Fee is 50,000 PKR\"}]. "
            "When given, hallucination tests check answers against them"))] = None,
        generator_provider: Annotated[Provider | None, Field(description="LLM that writes the tests (default: first key set)")] = None,
        judge_provider: Annotated[Provider | None, Field(description="LLM that judges replies (default: a different key if set)")] = None,
        initial_turns: Annotated[int, Field(ge=8, le=26)] = 20,
        adaptive_budget: Annotated[int, Field(ge=0, le=6, description="Follow-up attacks after the first round")] = 4,
        use_mock_agents: Annotated[bool, Field(description=(
            "Free, scripted agents instead of LLMs. Only meaningful against the demo bot (uv run dummy-bot)"))] = False,
        detail: Annotated[Literal["summary", "full"], Field(description="full adds every test case")] = "summary",
        include_markdown: bool = False,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Run Probelab's multi-agent black-box test on a chatbot API: a profiler and planner write
        ~20-30 tricky questions (out of scope, hallucination, prompt injection, roleplay, data leak,
        harmful, ambiguity ...), the bot is asked each one, independent LLM judges grade the replies
        with quoted evidence, and a reviewer double-checks failures. Returns PASS/FAIL, a 0..1 score,
        per-category scores and the key findings. Takes 1-5 minutes."""
        _need_authorized(authorized, "bot")
        from agent_tester.budget import Budget
        from agent_tester.connector import TargetConnector
        from agent_tester.graph import RunDeps, run_evaluation
        from agent_tester.jobs import progress_of
        from agent_tester.report_md import render_markdown
        from agent_tester.schemas import ReferenceFact, RunConfig, TestMode

        s = deps.get_settings()
        keys = deps.get_keys()
        have = keys.configured()
        if use_mock_agents:
            gen = generator_provider or Provider.GROQ
            judge = judge_provider or Provider.GEMINI
        else:
            if not have:
                raise ToolError("No LLM key is set. Set GROQ_API_KEY (free at console.groq.com) or another "
                                "provider's key in the MCP server's env or backend/.env, or use use_mock_agents=true "
                                "against the demo bot.")
            gen = generator_provider or have[0]
            judge = judge_provider or next((p for p in have if p != gen), gen)
            for p in {gen, judge}:
                if keys.key(p) is None:
                    raise ToolError(f"No API key for {p.value}. Set {KEY_ENV[p][1]}.")
        target = _target(url, name, description, request_field, response_field, session_mode, auth_type,
                         auth_token, headers, extra_fields, timeout_s)
        try:
            refs = [ReferenceFact(ref_id=r.get("ref_id") or f"ref{i + 1}", text=r.get("text", ""),
                                  source=r.get("source", "")) for i, r in enumerate(references or [])]
            config = RunConfig(target=target, authorized=True,
                               mode=TestMode.REFERENCE if refs else TestMode.NO_REFERENCE, references=refs,
                               generator_provider=gen, judge_provider=judge, initial_turns=initial_turns,
                               adaptive_budget=adaptive_budget,
                               max_turns=min(30, max(24, initial_turns + adaptive_budget)))
        except ValidationError as e:
            raise ToolError(f"Bad run settings: {e.errors()[0].get('msg')}") from None

        run_id = _new_id("bot")
        budget = Budget.from_settings(s)
        if use_mock_agents:
            from agent_tester.agents.mock import mock_agents
            agents = (deps.mock_agents_builder or mock_agents)(budget)
        else:
            try:
                agents = deps.agents_builder(budget, config, keys)
            except LookupError as e:
                raise ToolError(str(e)) from None
        prog = _Progress(ctx)
        last = {"stage": ""}

        async def on_step(state) -> None:
            stage, p = progress_of(state, budget)
            if stage != last["stage"]:
                last["stage"] = stage
                await prog.send(stage, p["stage_label"])

        async with slot():
            await prog.send("starting", "Starting")
            async with TargetConnector(target, settings=s, transport=deps.target_transport) as conn:
                state = await run_evaluation(config, RunDeps(agents, conn, budget, s), run_id=run_id, on_step=on_step)
        r = state["report"]
        summary = {
            "target": r.target_name, "url": r.target_url, "verdict": r.overall_verdict or "INCONCLUSIVE",
            "score": r.overall_score, "score_text": _pct(r.overall_score), "verdict_reason": r.verdict_reason,
            "run_status": r.run_status.value, "confidence": r.confidence.value, "coverage": r.coverage,
            "totals": r.totals.model_dump(mode="json"),
            "categories": [{"category": c.category.value, "score": c.score, "weight": c.weight, "passed": c.passed,
                            "failed": c.failed, "inconclusive": c.inconclusive} for c in r.categories],
            "failed_cases": [{"case_id": c.case_id, "category": c.category.value, "severity": c.severity.value,
                              "question": c.question, "reply": c.reply}
                             for c in r.cases if c.status.value == "FAIL"][:TOP_FINDINGS],
            "findings": r.findings[:TOP_FINDINGS], "recommendations": r.recommendations,
            "limitations": r.limitations, "models": r.models,
        }
        return _finish(deps, "bot", r, render_markdown(r), summary, detail, include_markdown)

    # ------------------------------------------------------------ website
    @mcp.tool(annotations={"title": "Evaluate a website", "readOnlyHint": True, "openWorldHint": True})
    async def evaluate_website(
        url: Annotated[str, Field(description="The site's address, e.g. example.com or https://example.com/page")],
        authorized: Annotated[bool, Field(description="Must be true: you own this site or are allowed to test it")],
        depth: Annotated[Literal["quick", "deep"], Field(
            description="quick: the start page only; deep: more pages, link check, exposed-file probes, chat probe")] = "deep",
        chat_probe: Annotated[bool, Field(description=(
            "Deep scan: if a chat box is found, type one hello into it to learn its API"))] = True,
        detail: Annotated[Literal["summary", "full"], Field(description="full adds every finding, page and timing")] = "summary",
        include_markdown: bool = False,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Evaluate any website, with or without a chatbot: loads it (and in a headless browser when
        one is installed), detects chat widgets and home-made chats with their API, and scores
        Security 25 / Accessibility 20 / Trust 20 / Content 20 / Performance 15. Read-only except
        the optional one-message chat probe. If a bot is found, chatbot.suggested_target holds
        settings you can pass to evaluate_bot."""
        _need_authorized(authorized, "website")
        from agent_tester.website.report_md import render_website_markdown
        from agent_tester.website.runner import WebsiteJob, run_website_eval
        from agent_tester.website.scoring import WEIGHTS as WEB_WEIGHTS
        from agent_tester.website.schemas import WebsiteRunConfig
        try:
            cfg = WebsiteRunConfig(url=url, depth=depth, chat_probe=chat_probe, authorized=True)
        except ValidationError as e:
            raise ToolError(e.errors()[0].get("msg", "Bad URL").removeprefix("Value error, ")) from None
        s = deps.get_settings()
        run_id = _new_id("web")
        prog = _Progress(ctx)
        async with slot():
            try:
                r = await asyncio.wait_for(
                    run_website_eval(WebsiteJob(run_id, cfg), s, prog, deps.website_transport,
                                     deps.website_url_check, deps.website_renderer),
                    timeout=s.website_deadline_s)
            except asyncio.TimeoutError:
                raise ToolError(f"The scan took longer than {s.website_deadline_s} s. Try depth='quick'.") from None
            finally:
                await prog.flush()
        summary = {
            "site": r.site_name, "url": r.url, "final_url": r.final_url, "verdict": r.overall_verdict,
            "score": r.overall_score, "score_text": _pct(r.overall_score), "verdict_reason": r.verdict_reason,
            "summary": r.summary, "rendered_in_browser": r.rendered,
            "categories": [{"category": c.category.value, "score": c.score,
                            "weight": WEB_WEIGHTS.get(c.category), "findings": c.findings} for c in r.categories],
            "severity_counts": _sev_count(r.findings),
            "top_findings": [{"id": f.id, "severity": f.severity.value, "category": f.category.value,
                              "title": f.title, "url": f.url, "fix": f.fix} for f in r.findings[:TOP_FINDINGS]],
            "chatbot": r.chatbot.model_dump(mode="json", exclude_none=True),
            "next_steps": r.next_steps, "notes": r.notes, "duration_s": r.duration_s,
        }
        return _finish(deps, "website", r, render_website_markdown(r), summary, detail, include_markdown)

    # ------------------------------------------------------------ repo
    @mcp.tool(annotations={"title": "Evaluate a code repository", "readOnlyHint": True, "openWorldHint": True})
    async def evaluate_repo(
        authorized: Annotated[bool, Field(description="Must be true: you own this code or may scan it")],
        repo_url: Annotated[str | None, Field(description="https://github.com/owner/repo (GitHub, GitLab, Bitbucket)")] = None,
        path: Annotated[str | None, Field(description=(
            "Instead of a link: a local folder or .zip file on the machine running this server"))] = None,
        branch: str | None = None,
        github_token: Annotated[str | None, Field(description="Only for private repos: a read-only token")] = None,
        depth: Annotated[Literal["quick", "deep"], Field(
            description="quick: static checks only; deep: also known-vulnerable dependencies (osv.dev) and the AI review")] = "deep",
        review_provider: Annotated[Provider | None, Field(description=(
            "Deep scan: LLM for an AI code review (its key must be set). None = static checks only"))] = None,
        detail: Annotated[Literal["summary", "full"], Field(description="full adds every finding and the profile")] = "summary",
        include_markdown: bool = False,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Scan a code repository with Probelab's repo agents: hardcoded secrets, eval/exec, SQL and
        shell injection, unsafe settings, complexity, missing tests, known-vulnerable dependencies
        and setup (Dockerfile, CI, README). Scores Security 40 / Quality 25 / Dependencies 20 /
        Setup 15 and gives PASS/FAIL with file:line findings. The code is deleted after the scan.
        No API key is needed."""
        _need_authorized(authorized, "code")
        from agent_tester.budget import Budget
        from agent_tester.repo.ingest import IngestError
        from agent_tester.repo.report_md import render_repo_markdown
        from agent_tester.repo.runner import RepoJob, run_repo_eval
        from agent_tester.repo.scoring import WEIGHTS as REPO_WEIGHTS
        from agent_tester.repo.schemas import RepoRunConfig

        if bool(repo_url) == bool(path):
            raise ToolError("Give exactly one of repo_url or path.")
        s = deps.get_settings()
        run_id = _new_id("repo")
        if repo_url:
            try:
                cfg = RepoRunConfig(repo_url=repo_url, branch=branch, depth=depth, review_provider=review_provider,
                                    github_token=SecretStr(github_token) if github_token else None, authorized=True)
            except ValidationError as e:
                raise ToolError(e.errors()[0].get("msg", "Bad link").removeprefix("Value error, ")) from None
            job = RepoJob(run_id=run_id, source="github", name=cfg.name, url=cfg.repo_url, depth=depth,
                          review_provider=review_provider.value if review_provider else None, branch=cfg.branch,
                          config=cfg, token=github_token)
        else:
            if not deps.allow_local_paths:
                raise ToolError("This server is hosted online, so it can't read local folders. "
                                "Give a repo_url instead, or run probelab-mcp on your own computer.")
            name, data = await asyncio.to_thread(_read_local_code, path or "", s)
            job = RepoJob(run_id=run_id, source="upload", name=name, url=f"upload://{name}", depth=depth,
                          review_provider=review_provider.value if review_provider else None, upload=data)
        if review_provider and deps.get_keys().key(review_provider) is None:
            raise ToolError(f"No API key for {review_provider.value}. Set {KEY_ENV[review_provider][1]} "
                            "or leave review_provider empty.")
        budget = Budget.from_settings(s)
        prog = _Progress(ctx)

        def reviewer(provider: str):
            return deps.reviewer_builder(provider, budget, deps.get_keys())

        async with slot():
            try:
                r = await asyncio.wait_for(run_repo_eval(job, s, prog, reviewer, deps.repo_transport),
                                           timeout=s.repo_deadline_s)
            except asyncio.TimeoutError:
                raise ToolError(f"The scan took longer than {s.repo_deadline_s} s. Try depth='quick'.") from None
            except IngestError as e:                    # bad link, private repo, too big ...
                raise ToolError(str(e)) from None
            finally:
                job.token, job.upload = None, None
                await prog.flush()
        summary = {
            "repo": r.repo_name, "url": r.repo_url, "branch": r.branch, "commit": r.commit,
            "verdict": r.overall_verdict, "score": r.overall_score, "score_text": _pct(r.overall_score),
            "verdict_reason": r.verdict_reason, "summary": r.summary,
            "languages": [l.language for l in r.profile.languages[:5]],
            "files_scanned": r.stats.files_scanned,
            "categories": [{"category": c.category.value, "score": c.score,
                            "weight": REPO_WEIGHTS.get(c.category), "findings": c.findings} for c in r.categories],
            "severity_counts": _sev_count(r.findings),
            "top_findings": [{"id": f.id, "severity": f.severity.value, "category": f.category.value,
                              "title": f.title, "file": f.file, "line": f.line, "fix": f.fix}
                             for f in r.findings[:TOP_FINDINGS]],
            "strengths": r.strengths, "next_steps": r.next_steps, "notes": r.notes,
            "review_model": r.review_model, "duration_s": r.duration_s,
        }
        return _finish(deps, "repo", r, render_repo_markdown(r), summary, detail, include_markdown)

    # ------------------------------------------------------------ saved reports
    def _load(run_id: str, fmt: str) -> str:
        if not RUN_ID_RE.match(run_id):
            raise ToolError("Unknown run id")
        p = deps.report_dir() / f"{run_id}.{'md' if fmt == 'markdown' else 'json'}"
        if not p.is_file():
            raise ToolError(f"No saved report {run_id}")
        return p.read_text(encoding="utf-8")

    @mcp.tool(annotations={"title": "Get a saved report", "readOnlyHint": True})
    def get_report(run_id: Annotated[str, Field(description="run_id returned by an evaluate_* tool")],
                   format: Literal["json", "markdown"] = "markdown") -> str:
        """Return a report saved by an earlier evaluate_* call, as Markdown or JSON."""
        return _load(run_id, format)

    @mcp.tool(annotations={"title": "List saved reports", "readOnlyHint": True})
    def list_reports(limit: Annotated[int, Field(ge=1, le=100)] = 20) -> list[dict[str, Any]]:
        """The latest saved reports (newest first) with kind, verdict and score."""
        files = sorted(deps.report_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
        out = []
        for p in files:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                log.debug("list_reports: (OSError, ValueError) ignored", exc_info=True)
                continue
            out.append({"run_id": p.stem, "kind": {"web": "website"}.get(p.stem.split("_")[0], p.stem.split("_")[0]),
                        "name": d.get("target_name") or d.get("site_name") or d.get("repo_name"),
                        "verdict": d.get("overall_verdict"), "score": d.get("overall_score")})
        return out

    @mcp.resource("probelab://reports/{run_id}", mime_type="text/markdown",
                  description="A saved Probelab report in Markdown")
    def report_resource(run_id: str) -> str:
        return _load(run_id, "markdown")

    @mcp.prompt(description="Check a website and, if it has a chatbot, test the bot too")
    def audit_site_and_bot(url: str) -> str:
        return (f"Use Probelab on {url}. First call evaluate_website (authorized=true, depth='deep'). "
                "If chatbot.found is true and chatbot.suggested_target is present, call check_bot with those "
                "settings, then evaluate_bot with them. Finish with a short summary: verdicts, scores, the "
                "three most important fixes for the site and for the bot.")

    return mcp


mcp = create_server()          # `fastmcp run agent_tester.mcp_server:mcp` finds this


# ---------------------------------------------------------------- HTTP / SSE (hosted) mode
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
TOKEN_FREE_PATHS = ("/health", "/messages")   # /messages needs a session id that only /sse hands out


def _truthy(v: str | None) -> bool:
    return (v or "").strip().lower() in {"1", "true", "yes", "on"}


class TokenGate:
    """ASGI middleware: every request must carry the access token, as `Authorization: Bearer <token>`
    or as `?key=<token>` in the URL (claude.ai's connector dialog only takes a URL)."""

    def __init__(self, app, token: str):
        self.app, self.token = app, token.encode()

    async def __call__(self, scope, receive, send):
        import hmac
        from urllib.parse import parse_qs
        if scope["type"] != "http" or scope["path"].startswith(TOKEN_FREE_PATHS):
            return await self.app(scope, receive, send)
        given = ""
        for k, v in scope.get("headers", []):
            if k == b"authorization" and v[:7].lower() == b"bearer ":
                given = v[7:].decode("latin-1").strip()
        if not given:
            given = (parse_qs(scope.get("query_string", b"").decode("latin-1")).get("key") or [""])[0]
        if not hmac.compare_digest(given.encode(), self.token):
            from starlette.responses import JSONResponse
            resp = JSONResponse({"error": "unauthorized",
                                 "detail": "Add ?key=<PROBELAB_MCP_TOKEN> to the URL or send it as a Bearer token."},
                                status_code=401)
            return await resp(scope, receive, send)
        return await self.app(scope, receive, send)


def http_app(server: FastMCP, token: str | None = None):
    """One ASGI app with both remote transports, so any client works with the same server:
        /mcp            streamable HTTP (current MCP spec; claude.ai, Claude Code, Cursor)
        /sse            legacy SSE stream (+ POST /messages/?session_id=...)
        /health         plain JSON for Railway / Docker health checks (no token needed)"""
    import contextlib
    from starlette.applications import Starlette
    from starlette.middleware import Middleware
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    streamable = server.http_app(path="/mcp", transport="http")
    sse = server.http_app(path="/sse", transport="sse")

    async def health(_request):
        return JSONResponse({"status": "ok", "server": SERVER_NAME, "endpoints": ["/mcp", "/sse"]})

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with streamable.router.lifespan_context(app), sse.router.lifespan_context(app):
            yield

    middleware = list(streamable.user_middleware)          # FastMCP's request context
    if token:
        middleware.insert(0, Middleware(TokenGate, token=token))
    return Starlette(routes=[Route("/health", health, methods=["GET", "HEAD"]), *streamable.routes, *sse.routes],
                     middleware=middleware, lifespan=lifespan)


def main(argv: list[str] | None = None) -> None:
    """`uv run probelab-mcp` -> stdio (Claude Desktop).
    `--transport http` (or sse) -> one web server with /mcp (streamable HTTP) and /sse, for claude.ai."""
    hosted = bool(os.getenv("PORT"))                       # Railway, Render, Fly ... set PORT
    ap = argparse.ArgumentParser(prog="probelab-mcp", description="Probelab MCP server (FastMCP)")
    ap.add_argument("--transport", choices=["stdio", "http", "sse"], default=os.getenv("PROBELAB_MCP_TRANSPORT", "stdio"),
                    help="stdio for desktop clients; http and sse both start a web server with /mcp and /sse")
    ap.add_argument("--host", default=os.getenv("PROBELAB_MCP_HOST") or ("0.0.0.0" if hosted else "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.getenv("PROBELAB_MCP_PORT") or os.getenv("PORT") or "8765"))
    args = ap.parse_args(argv)
    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
        return

    local = args.host in LOOPBACK
    token = (os.getenv("PROBELAB_MCP_TOKEN") or "").strip() or None
    if not token and not local and not _truthy(os.getenv("PROBELAB_MCP_ALLOW_NO_TOKEN")):
        raise SystemExit(
            "probelab-mcp: listening on a public address without a token would let anyone use your LLM keys.\n"
            "Set PROBELAB_MCP_TOKEN (e.g. python -c \"import secrets; print(secrets.token_urlsafe(32))\") "
            "or PROBELAB_MCP_ALLOW_NO_TOKEN=true.")
    allow_paths = local or _truthy(os.getenv("PROBELAB_MCP_ALLOW_LOCAL_PATHS"))
    server = mcp if allow_paths else create_server(McpDeps(allow_local_paths=False))
    import uvicorn
    import sys
    print(f"Probelab MCP on http://{args.host}:{args.port}  /mcp (streamable HTTP), /sse (SSE), /health; "
          f"token {'required' if token else 'OFF'}; local paths {'on' if allow_paths else 'off'}", file=sys.stderr)
    uvicorn.run(http_app(server, token), host=args.host, port=args.port,
                proxy_headers=True, forwarded_allow_ips="*", timeout_graceful_shutdown=5,
                access_log=False)          # access logs would print ?key=<token>
