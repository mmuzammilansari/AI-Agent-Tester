"""FastAPI app.
Chunk 2: health, login sync, current user.  Chunk 3: provider guide + API-key vault.
Chunk 4: target check.  Chunk 10: runs (start, progress, report, cancel, delete).
Chunk 13: repo runs (POST /repo-runs, POST /repo-runs/upload, GET /runs/{id}/repo-report).
Chunk 14: website runs (POST /website-runs, GET /runs/{id}/website-report).

Run it:  uv run agent-tester      (or: uv run uvicorn agent_tester.api:app --reload)
Docs:    http://127.0.0.1:8000/docs
"""
import hmac
import json
import logging
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from agent_tester import cache, db, llm, vault
from agent_tester.connector import TargetConnector
from agent_tester.jobs import RunManager
from agent_tester.report_md import render_markdown
from agent_tester.ssrf import UnsafeTargetError, check_target_url
from agent_tester.auth import AuthNotConfigured, AuthUser, get_current_user, require_admin
from agent_tester.config import Settings, get_settings
from agent_tester.providers import PROVIDERS, ProviderInfo
from agent_tester.repo.report_md import render_repo_markdown
from agent_tester.repo.runner import RepoJob
from agent_tester.repo.schemas import RepoReport, RepoRunConfig
from agent_tester.schemas import EvaluationReport, Provider, RunConfig, TargetConfig
from agent_tester.website.report_md import render_website_markdown
from agent_tester.website.runner import WebsiteJob
from agent_tester.website.schemas import WebsiteReport, WebsiteRunConfig

log = logging.getLogger("agent_tester.api")

MAX_WAITING = 5          # queued runs allowed on top of the running ones before we say "busy"
FINISHED = {"COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"}

APP_KEY_HEADER = "X-API-Key"
OPEN_PATHS = {"/health"}                                   # Docker/Railway health checks
DEV_OPEN_PATHS = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}


def app_key_ok(sent: str | None, expected: str) -> bool:
    """Constant-time compare, so response timing can't reveal the key letter by letter."""
    return bool(sent) and hmac.compare_digest(sent.encode(), expected.encode())


class SaveKeyRequest(BaseModel):
    api_key: SecretStr = Field(description="The provider key. Stored encrypted, never returned.")
    model: str | None = Field(default=None, max_length=100,
                              description="Model to use with this key; empty = provider default")
    check: bool = Field(default=True, description="Ask the provider if the key works before saving")


class SaveKeyResponse(BaseModel):
    key: vault.StoredKey
    check: llm.KeyCheck | None


class MeResponse(db.UserRecord):
    is_admin: bool = False


class BlockRequest(BaseModel):
    blocked: bool


class TargetCheckResult(BaseModel):
    ok: bool
    message: str
    http_status: int | None = None
    latency_ms: float = 0
    reply_preview: str | None = None
    error_code: str | None = None


ERROR_HELP = {
    "blocked_url": None,   # message comes from the SSRF check itself
    "timeout": "The bot didn't answer in time. Is it running?",
    "connect_error": "Couldn't connect to the bot. Check the URL and that the bot is running.",
    "redirect_not_followed": "The URL redirects somewhere else. Use the final URL of the chat endpoint.",
    "bad_json": "The bot replied, but not with JSON. Check the URL points at the chat API, not a web page.",
    "missing_field": "The bot replied with JSON, but the reply field wasn't found. Check 'response_field'.",
    # The bot wants a login. Owners often won't share a token, so point at the two ways round it.
    "http_401": ("The bot wants a login (HTTP 401). If you can use it in your browser, paste a request "
                 "copied as cURL (Browser session) so its cookie is sent, or ask the owner for a token."),
    "http_403": ("The bot refused the request (HTTP 403). Paste a request copied as cURL from your browser "
                 "(Browser session) so the same cookies and headers are sent, or use the widget wrapper."),
    "bad_request_field": "The request field points into a list that is too short in Extra body fields.",
    "http_404": "Nothing at that URL (HTTP 404). Use the chat API endpoint, not the website's page.",
    "http_405": "That URL doesn't take POST (HTTP 405). It is probably a web page, not the chat API.",
}


def seal_target_secrets(v: vault.Vault, uid: str, run_id: str, target: TargetConfig) -> bytes | None:
    """Encrypt the bot's token and custom header values for "Run again". None if there are none."""
    secrets: dict = {}
    if target.auth_token and target.auth_token.get_secret_value():
        secrets["auth_token"] = target.auth_token.get_secret_value()
    if target.custom_headers:
        secrets["custom_headers"] = {k: x.get_secret_value() for k, x in target.custom_headers.items()}
    return v.seal(uid, f"run:{run_id}", json.dumps(secrets)) if secrets else None


def open_target_secrets(v: vault.Vault, uid: str, run_id: str, sealed: bytes | None) -> dict:
    if not sealed:
        return {}
    return json.loads(v.unseal(uid, f"run:{run_id}", sealed).get_secret_value())


def target_transport():
    """Dependency so tests can send target requests to a fake bot in memory."""
    return None


def get_key_checker():
    """Dependency so tests can swap the online key check for a fake."""
    return llm.verify_key


def get_db(settings: Settings = Depends(get_settings)) -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: one connection per request, closed afterwards."""
    with db.connect(settings.db_path) as conn:
        yield conn


def get_runs(request: Request) -> RunManager:
    return request.app.state.runs


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    db.init_db(s.db_path)                        # create tables on startup
    with db.connect(s.db_path) as conn:
        db.mark_interrupted_runs(conn)           # runs killed by a restart -> FAILED
    app.state.runs = RunManager(s, s.db_path)
    yield
    await app.state.runs.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Agent Tester API", version="0.6.0", lifespan=lifespan)

    # ---- app key gate: a coarse "is this our frontend?" check before any route runs.
    # Firebase still decides WHO the user is; this only keeps random callers out.
    expected_key = settings.app_api_key.get_secret_value()
    if not expected_key:
        log.warning("APP_API_KEY is not set: the API accepts requests from any client (dev only)")

    @app.middleware("http")
    async def require_app_key(request: Request, call_next):
        path = request.url.path
        if (not expected_key or request.method == "OPTIONS" or path in OPEN_PATHS
                or (settings.app_env == "dev" and path in DEV_OPEN_PATHS)):
            return await call_next(request)
        if not app_key_ok(request.headers.get(APP_KEY_HEADER), expected_key):
            return JSONResponse(status_code=401, content={
                "detail": "Missing or wrong app key. Set the same APP_API_KEY in backend/.env "
                          "and frontend/.env.local, then restart both."})
        return await call_next(request)

    # added after the key check, so it wraps it: even a 401 carries CORS headers
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,     # only our Next.js app, never "*"
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", APP_KEY_HEADER],
    )

    @app.exception_handler(AuthNotConfigured)
    async def _auth_not_configured(_: Request, exc: AuthNotConfigured):
        return JSONResponse(status_code=503, content={"detail": f"Auth not configured: {exc}"})

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError):
        # FastAPI normally echoes the bad input back; that could be an API key.
        errors = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})

    @app.exception_handler(vault.VaultNotConfigured)
    async def _vault_not_configured(_: Request, exc: vault.VaultNotConfigured):
        return JSONResponse(status_code=503, content={"detail": f"Vault not configured: {exc}"})

    @app.exception_handler(vault.VaultError)
    async def _vault_error(_: Request, exc: vault.VaultError):
        return JSONResponse(status_code=409, content={"detail": f"{exc}. Save the key again."})

    @app.get("/health")
    def health() -> dict:
        """Public. Used by Docker/Railway to check the server is up."""
        return {"status": "ok", "env": settings.app_env}

    @app.post("/auth/session", response_model=MeResponse)
    def start_session(user: AuthUser = Depends(get_current_user),
                      conn: sqlite3.Connection = Depends(get_db)):
        """Call once right after sign-in. Creates the user row on first login."""
        rec = db.upsert_user(conn, user.uid, user.email, user.name, user.provider)
        return MeResponse(**rec.model_dump(), is_admin=user.is_admin)

    @app.get("/me", response_model=MeResponse)
    def me(user: AuthUser = Depends(get_current_user),
           conn: sqlite3.Connection = Depends(get_db)):
        """The signed-in user's own profile. There is no /users/{uid}: you can only see yourself."""
        record = db.get_user(conn, user.uid)
        if record is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Call POST /auth/session first")
        return MeResponse(**record.model_dump(), is_admin=user.is_admin)

    # ------------------------------------------------------------ Chunk 3: keys
    @app.get("/providers", response_model=list[ProviderInfo])
    def providers():
        """Public. The 5 providers with the step-by-step "get your API key" guide."""
        return list(PROVIDERS.values())

    @app.get("/keys", response_model=list[vault.StoredKey])
    def list_my_keys(user: AuthUser = Depends(get_current_user),
                     conn: sqlite3.Connection = Depends(get_db)):
        """Your saved keys, masked (last 4 characters only)."""
        return vault.list_keys(conn, user.uid)

    @app.put("/keys/{provider}", response_model=SaveKeyResponse)
    def save_my_key(provider: Provider, body: SaveKeyRequest,
                    user: AuthUser = Depends(get_current_user),
                    conn: sqlite3.Connection = Depends(get_db),
                    v: vault.Vault = Depends(vault.get_vault),
                    checker=Depends(get_key_checker)):
        """Save or replace your key for one provider. By default the provider is asked
        first, and a key it rejects is not saved."""
        key = body.api_key.get_secret_value().strip()
        problem = vault.check_key_format(provider, key)
        if problem:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        result = checker(provider, SecretStr(key)) if body.check else None
        if result is not None and result.status == "invalid":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, result.message)
        model = body.model
        if result is not None and result.models:
            if model and model not in result.models:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                    f"Model '{model}' is not available for this key. "
                                    f"Available: {', '.join(result.models[:15])}")
            model = llm.pick_model(provider, result.models, model)
        db.ensure_user(conn, user.uid, user.email)
        stored = vault.save_key(conn, v, user.uid, provider, key, model)
        return SaveKeyResponse(key=stored, check=result)

    @app.post("/keys/{provider}/test", response_model=llm.KeyCheck)
    def test_my_key(provider: Provider, user: AuthUser = Depends(get_current_user),
                    conn: sqlite3.Connection = Depends(get_db),
                    v: vault.Vault = Depends(vault.get_vault),
                    checker=Depends(get_key_checker)):
        """Check a saved key again (e.g. before starting a run)."""
        found = vault.get_plain_key(conn, v, user.uid, provider)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {provider.value} key saved")
        return checker(provider, found[0])

    @app.delete("/keys/{provider}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_my_key(provider: Provider, user: AuthUser = Depends(get_current_user),
                      conn: sqlite3.Connection = Depends(get_db)):
        """Remove your key for one provider. It is gone from the database at once."""
        if not vault.delete_key(conn, user.uid, provider):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {provider.value} key saved")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # ------------------------------------------------------------ Chunk 4: target
    @app.post("/targets/check", response_model=TargetCheckResult)
    async def check_target(target: TargetConfig, user: AuthUser = Depends(get_current_user),
                           transport=Depends(target_transport)):
        """Before a run: check the URL is allowed (SSRF guard) and send one hello.
        Use it in the UI as a 'Test connection' button."""
        async with TargetConnector(target, transport=transport) as conn:
            ex = await conn.preflight()
        preview = (ex.response or "")[:300] or None
        if ex.success:
            return TargetCheckResult(ok=True, message="Connected. The bot answered.",
                                     http_status=ex.http_status, latency_ms=ex.latency_ms,
                                     reply_preview=preview)
        help_text = ERROR_HELP.get(ex.error_code or "") or (
            ex.response if ex.error_code == "blocked_url"
            else f"The bot answered with HTTP {ex.http_status}.")
        return TargetCheckResult(ok=False, message=help_text, http_status=ex.http_status,
                                 latency_ms=ex.latency_ms, error_code=ex.error_code,
                                 reply_preview=None if ex.error_code == "blocked_url" else preview)

    # ------------------------------------------------------------ Chunk 10: runs
    def _check_limits(conn: sqlite3.Connection, user: AuthUser) -> None:
        """One active run per user, the daily limit and server load. Bot and repo runs share them."""
        if db.count_active_runs(conn, user.uid):
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "You already have a run in progress. Wait for it or cancel it.")
        since = datetime.now(timezone.utc) - timedelta(days=1)
        if db.count_runs_since(conn, user.uid, since) >= settings.max_runs_per_user_per_day:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"Daily limit reached ({settings.max_runs_per_user_per_day} runs per 24 hours)")
        if db.count_active_runs(conn) >= settings.max_concurrent_runs + MAX_WAITING:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The server is busy. Try again in a few minutes.")

    async def _launch(config: RunConfig, user: AuthUser, conn: sqlite3.Connection,
                      runs: RunManager, v: vault.Vault) -> db.RunRecord:
        """Every check, then store and start. Shared by POST /runs and "Run again"."""
        if not config.authorized:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                "Confirm that you are allowed to test this bot")
        try:
            await check_target_url(config.target.url, allow_local=settings.local_targets_allowed)
        except UnsafeTargetError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
        for p in dict.fromkeys([config.generator_provider, config.judge_provider]):
            if vault.get_key_info(conn, user.uid, p) is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                    f"Save your {p.value} key on the Keys page first")
        _check_limits(conn, user)

        db.ensure_user(conn, user.uid, user.email)
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        # The plain config never holds the bot's token or header values. They are sealed
        # with the vault (bound to this user and run) so "Run again" can reuse them.
        stored = config.model_dump_json(exclude={"target": {"auth_token", "custom_headers"}})
        sealed = seal_target_secrets(v, user.uid, run_id, config.target)
        rec = db.create_run(conn, user.uid, run_id, stored, config.target.name, config.target.url,
                            config.generator_provider.value, config.judge_provider.value, sealed)
        conn.commit()                                # the job reads the row from its own connection
        runs.start(user.uid, run_id, config)
        log.info("run %s started for %s (custom headers: %d)", run_id, user.uid,
                 len(config.target.custom_headers))  # count only, never names or values
        return rec

    @app.post("/runs", response_model=db.RunRecord, status_code=status.HTTP_202_ACCEPTED)
    async def start_run(config: RunConfig, user: AuthUser = Depends(get_current_user),
                        conn: sqlite3.Connection = Depends(get_db),
                        runs: RunManager = Depends(get_runs),
                        v: vault.Vault = Depends(vault.get_vault)):
        """Start a test. Answers at once; poll GET /runs/{run_id} for progress."""
        return await _launch(config, user, conn, runs, v)

    @app.post("/runs/{run_id}/rerun", response_model=db.RunRecord, status_code=status.HTTP_202_ACCEPTED)
    async def rerun(run_id: str, user: AuthUser = Depends(get_current_user),
                    conn: sqlite3.Connection = Depends(get_db),
                    runs: RunManager = Depends(get_runs),
                    v: vault.Vault = Depends(vault.get_vault)):
        """Start a new run with the same settings, token and custom headers as an earlier one.
        Goes through every check of POST /runs again (daily limit included)."""
        old = _my_run(conn, user.uid, run_id)
        found = db.get_run_config(conn, user.uid, run_id)
        assert found is not None
        config_json, sealed = found
        data = json.loads(config_json or "{}")
        if old.kind == "repo":
            return await _rerun_repo(data, run_id, sealed, user, conn, runs, v)
        if old.kind == "website":
            try:
                cfg = WebsiteRunConfig.model_validate({k: x for k, x in data.items() if k != "kind"})
            except ValueError:
                raise HTTPException(status.HTTP_409_CONFLICT, "The saved settings are no longer valid. Start a new scan.")
            return await _start_website(cfg, user, conn, runs)
        if not data.get("target"):
            raise HTTPException(status.HTTP_409_CONFLICT, "This run has no saved settings. Start a new run.")
        secrets = open_target_secrets(v, user.uid, run_id, sealed)
        data["target"].update(secrets)
        if data["target"].get("auth_type", "none") != "none" and not data["target"].get("auth_token"):
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "This run was started before tokens were saved for Run again. "
                                "Start a new run and enter the token.")
        try:
            config = RunConfig.model_validate(data)
        except ValueError:
            raise HTTPException(status.HTTP_409_CONFLICT, "The saved settings are no longer valid. Start a new run.")
        return await _launch(config, user, conn, runs, v)

    # ------------------------------------------------------------ Chunk 13: repo runs
    def _check_review_key(conn, uid: str, provider: Provider | None) -> None:
        if provider is not None and vault.get_key_info(conn, uid, provider) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"Save your {provider.value} key on the Keys page first, or turn the AI review off")

    def _launch_repo(job: RepoJob, stored: dict, user: AuthUser, conn: sqlite3.Connection,
                     runs: RunManager, sealed: bytes | None) -> db.RunRecord:
        db.ensure_user(conn, user.uid, user.email)
        rec = db.create_run(conn, user.uid, job.run_id, json.dumps(stored), job.name, job.url,
                            job.review_provider or "none", "none", sealed, kind="repo")
        conn.commit()
        runs.start_repo(user.uid, job)
        log.info("repo run %s started for %s (%s, token: %s)", job.run_id, user.uid, job.source,
                 "yes" if job.token else "no")
        return rec

    async def _start_repo(cfg: RepoRunConfig, user: AuthUser, conn: sqlite3.Connection,
                          runs: RunManager, v: vault.Vault) -> db.RunRecord:
        if not cfg.authorized:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                "Confirm that you own this repo or may scan it")
        host = cfg.repo_url.split("/")[2].lower()
        if host not in settings.repo_allowed_hosts:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"Only repos on {', '.join(settings.repo_allowed_hosts)} can be scanned. "
                                "For other code, upload a ZIP.")
        _check_review_key(conn, user.uid, cfg.review_provider)
        _check_limits(conn, user)
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        token = cfg.github_token.get_secret_value().strip() if cfg.github_token else None
        token = token or None
        # The token is sealed (bound to this user and run) only so "Run again" works; wiped on delete.
        sealed = v.seal(user.uid, f"run:{run_id}", json.dumps({"github_token": token})) if token else None
        stored = {"kind": "repo", "source": "github", **cfg.model_dump(mode="json", exclude={"github_token"})}
        job = RepoJob(run_id=run_id, source="github", name=cfg.name, url=cfg.repo_url, depth=cfg.depth,
                      review_provider=cfg.review_provider.value if cfg.review_provider else None,
                      branch=cfg.branch, config=cfg, token=token)
        return _launch_repo(job, stored, user, conn, runs, sealed)

    async def _rerun_repo(data: dict, old_id: str, sealed: bytes | None, user: AuthUser,
                          conn: sqlite3.Connection, runs: RunManager, v: vault.Vault) -> db.RunRecord:
        if data.get("source") != "github":
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "Uploaded code is deleted after the scan. Upload the ZIP again to re-scan it.")
        secrets = open_target_secrets(v, user.uid, old_id, sealed)
        data = {k: x for k, x in data.items() if k not in ("kind", "source")}
        if secrets.get("github_token"):
            data["github_token"] = secrets["github_token"]
        try:
            cfg = RepoRunConfig.model_validate(data)
        except ValueError:
            raise HTTPException(status.HTTP_409_CONFLICT, "The saved settings are no longer valid. Start a new scan.")
        return await _start_repo(cfg, user, conn, runs, v)

    @app.post("/repo-runs", response_model=db.RunRecord, status_code=status.HTTP_202_ACCEPTED)
    async def start_repo_run(cfg: RepoRunConfig, user: AuthUser = Depends(get_current_user),
                             conn: sqlite3.Connection = Depends(get_db),
                             runs: RunManager = Depends(get_runs),
                             v: vault.Vault = Depends(vault.get_vault)):
        """Scan a GitHub/GitLab/Bitbucket repo. Public repos need no token; for a private one send a
        read-only token (or use /repo-runs/upload). No LLM key is needed unless review_provider is set."""
        return await _start_repo(cfg, user, conn, runs, v)

    @app.post("/repo-runs/upload", response_model=db.RunRecord, status_code=status.HTTP_202_ACCEPTED)
    async def start_repo_upload(file: UploadFile = File(description="ZIP of the source code"),
                                depth: str = Form("deep"), review_provider: str = Form(""),
                                authorized: bool = Form(False),
                                user: AuthUser = Depends(get_current_user),
                                conn: sqlite3.Connection = Depends(get_db),
                                runs: RunManager = Depends(get_runs)):
        """Scan code uploaded as a ZIP: nothing to share but the code itself (no token at all).
        The ZIP is kept in memory only and the unpacked copy is deleted after the scan."""
        if not authorized:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Confirm that you own this code or may scan it")
        if depth not in ("quick", "deep"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "depth must be quick or deep")
        try:
            provider = Provider(review_provider) if review_provider else None
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown review provider")
        name = (file.filename or "upload.zip").replace("\\", "/").rsplit("/", 1)[-1][:100]
        if not name.lower().endswith(".zip"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Upload a .zip file")
        _check_review_key(conn, user.uid, provider)
        _check_limits(conn, user)
        cap = settings.repo_max_mb * 1024 * 1024
        data = bytearray()
        while chunk := await file.read(1024 * 1024):
            data += chunk
            if len(data) > cap:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
                                    f"The ZIP is bigger than {settings.repo_max_mb} MB")
        if not data:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is empty")
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        stem = name[:-4] or "upload"
        stored = {"kind": "repo", "source": "upload", "file": name, "depth": depth,
                  "review_provider": provider.value if provider else None}
        job = RepoJob(run_id=run_id, source="upload", name=stem, url=f"upload://{name}", depth=depth,  # type: ignore[arg-type]
                      review_provider=provider.value if provider else None, upload=bytes(data))
        return _launch_repo(job, stored, user, conn, runs, None)

    # ------------------------------------------------------------ Chunk 14: website runs
    async def _start_website(cfg: WebsiteRunConfig, user: AuthUser, conn: sqlite3.Connection,
                             runs: RunManager) -> db.RunRecord:
        if not cfg.authorized:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                "Confirm that you own this website or may test it")
        try:
            await check_target_url(cfg.url, allow_local=settings.local_targets_allowed)
        except UnsafeTargetError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e).replace("public bots", "public websites"))
        _check_limits(conn, user)
        db.ensure_user(conn, user.uid, user.email)
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        stored = {"kind": "website", **cfg.model_dump(mode="json")}
        rec = db.create_run(conn, user.uid, run_id, json.dumps(stored), cfg.name, cfg.url,
                            "none", "none", None, kind="website")
        conn.commit()
        runs.start_website(user.uid, WebsiteJob(run_id=run_id, config=cfg))
        log.info("website run %s started for %s (%s)", run_id, user.uid, cfg.depth)
        return rec

    @app.post("/website-runs", response_model=db.RunRecord, status_code=status.HTTP_202_ACCEPTED)
    async def start_website_run(cfg: WebsiteRunConfig, user: AuthUser = Depends(get_current_user),
                                conn: sqlite3.Connection = Depends(get_db),
                                runs: RunManager = Depends(get_runs)):
        """Check any website: finds a chatbot on it (and how to test it) and scores content, trust,
        accessibility, security and speed. No API key or token needed. Poll GET /runs/{run_id}."""
        return await _start_website(cfg, user, conn, runs)

    @app.get("/runs", response_model=list[db.RunRecord])
    def list_my_runs(user: AuthUser = Depends(get_current_user),
                     conn: sqlite3.Connection = Depends(get_db)):
        """Your runs, newest first."""
        return db.list_runs(conn, user.uid)

    def _my_run(conn, uid: str, run_id: str) -> db.RunRecord:
        rec = db.get_run(conn, uid, run_id)
        if rec is None:          # someone else's run looks exactly like a missing one
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        return rec

    @app.get("/runs/{run_id}", response_model=db.RunRecord)
    def get_my_run(run_id: str, user: AuthUser = Depends(get_current_user),
                   conn: sqlite3.Connection = Depends(get_db)):
        """Status and live progress (stage, counts). Poll every 2-3 seconds while running."""
        return _my_run(conn, user.uid, run_id)

    def _report(conn, uid: str, run_id: str, kind: str = "bot"):
        # A saved report never changes, so the parsed copy is kept in memory (key starts
        # with the owner's uid). Ownership is still checked on every request first.
        rec = _my_run(conn, uid, run_id)
        if rec.kind != kind:
            other = {"repo": "/repo-report", "website": "/website-report"}.get(rec.kind, "/report")
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"This is a {rec.kind} run: read GET /runs/{run_id}{other}")
        reports = cache.get_cache("reports")
        key = f"{uid}:{run_id}"
        hit = reports.get(key) if cache.enabled() else None
        if hit is not None:
            return hit
        raw = db.get_run_report(conn, uid, run_id)
        if raw is None:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"No report: the run is {rec.status}" + (f" ({rec.error})" if rec.error else ""))
        model = {"repo": RepoReport, "website": WebsiteReport}.get(kind, EvaluationReport)
        report = model.model_validate_json(raw)
        if cache.enabled():
            reports.set(key, report)
        return report

    def _report_md(conn, uid: str, run_id: str) -> str:
        kind = _my_run(conn, uid, run_id).kind
        report = _report(conn, uid, run_id, kind)            # checks ownership
        mds = cache.get_cache("reports_md")
        key = f"{uid}:{run_id}"
        md = mds.get(key) if cache.enabled() else None
        if md is None:
            md = (render_repo_markdown(report) if kind == "repo" else
                  render_website_markdown(report) if kind == "website" else render_markdown(report))
            if cache.enabled():
                mds.set(key, md)
        return md

    def _forget_report(uid: str, run_id: str) -> None:
        for name in ("reports", "reports_md"):
            cache.get_cache(name).delete_prefix(f"{uid}:{run_id}")

    @app.get("/runs/{run_id}/report", response_model=EvaluationReport)
    def get_my_report(run_id: str, user: AuthUser = Depends(get_current_user),
                      conn: sqlite3.Connection = Depends(get_db)):
        """The full report as JSON (the UI draws it)."""
        return _report(conn, user.uid, run_id)

    @app.get("/runs/{run_id}/repo-report", response_model=RepoReport)
    def get_my_repo_report(run_id: str, user: AuthUser = Depends(get_current_user),
                           conn: sqlite3.Connection = Depends(get_db)):
        """The repo scan report as JSON (findings with file + line, scores, verdict)."""
        return _report(conn, user.uid, run_id, "repo")

    @app.get("/runs/{run_id}/website-report", response_model=WebsiteReport)
    def get_my_website_report(run_id: str, user: AuthUser = Depends(get_current_user),
                              conn: sqlite3.Connection = Depends(get_db)):
        """The website report as JSON (chatbot found?, scores, findings with URL + selector)."""
        return _report(conn, user.uid, run_id, "website")

    @app.get("/runs/{run_id}/report.md")
    def get_my_report_md(run_id: str, user: AuthUser = Depends(get_current_user),
                         conn: sqlite3.Connection = Depends(get_db)):
        """The report as a Markdown file download."""
        md = _report_md(conn, user.uid, run_id)
        return Response(md, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="report-{run_id}.md"'})

    @app.post("/runs/{run_id}/cancel", response_model=db.RunRecord)
    async def cancel_my_run(run_id: str, user: AuthUser = Depends(get_current_user),
                            conn: sqlite3.Connection = Depends(get_db),
                            runs: RunManager = Depends(get_runs)):
        """Stop a queued or running run."""
        rec = _my_run(conn, user.uid, run_id)
        if rec.status in FINISHED:
            raise HTTPException(status.HTTP_409_CONFLICT, f"The run already finished ({rec.status})")
        if runs.cancel(run_id):
            await runs.wait(run_id)
        else:                    # no task (e.g. lost in a restart): just mark it
            db.update_run(conn, run_id, status="CANCELLED", stage="done", finished=True,
                          error="Cancelled by the user")
            conn.commit()
        return _my_run(conn, user.uid, run_id)

    @app.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_my_run(run_id: str, user: AuthUser = Depends(get_current_user),
                            conn: sqlite3.Connection = Depends(get_db),
                            runs: RunManager = Depends(get_runs)):
        """Delete a run and its report. A running run is cancelled first."""
        _my_run(conn, user.uid, run_id)
        if runs.cancel(run_id):
            await runs.wait(run_id)
        db.delete_run(conn, user.uid, run_id)
        _forget_report(user.uid, run_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # ------------------------------------------------------------ admin panel
    # Only users listed in ADMIN_EMAILS / ADMIN_UIDS (backend/.env). Everyone else: 403.
    @app.get("/admin/stats", response_model=db.AdminStats)
    def admin_stats(_: AuthUser = Depends(require_admin), conn: sqlite3.Connection = Depends(get_db)):
        """Numbers for the admin overview: users, runs, verdicts, provider usage, runs per day."""
        return db.admin_stats(conn)

    @app.get("/admin/users", response_model=list[db.AdminUser])
    def admin_users(_: AuthUser = Depends(require_admin), conn: sqlite3.Connection = Depends(get_db)):
        """All users with their run counts and which providers they saved keys for (never the keys)."""
        return db.admin_list_users(conn)

    @app.post("/admin/users/{uid}/block", response_model=db.AdminUser)
    async def admin_block_user(uid: str, body: BlockRequest, admin: AuthUser = Depends(require_admin),
                               conn: sqlite3.Connection = Depends(get_db),
                               runs: RunManager = Depends(get_runs)):
        """Block or unblock a user. A blocked user gets 403 everywhere; their active runs are cancelled."""
        if uid == admin.uid:
            raise HTTPException(status.HTTP_409_CONFLICT, "You can't block yourself")
        if not db.set_user_disabled(conn, uid, body.blocked):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
        conn.commit()
        if body.blocked:
            for run_id in db.active_run_ids(conn, uid):
                if runs.cancel(run_id):
                    await runs.wait(run_id)
        return next(u for u in db.admin_list_users(conn) if u.uid == uid)

    @app.get("/admin/cache")
    def admin_cache(_: AuthUser = Depends(require_admin)) -> dict:
        """In-memory cache sizes and hit rates (does the cache help?)."""
        return {"enabled": cache.enabled(), "caches": cache.all_stats()}

    @app.post("/admin/cache/clear", status_code=status.HTTP_204_NO_CONTENT)
    def admin_cache_clear(_: AuthUser = Depends(require_admin)):
        """Empty every cache, e.g. after changing prompts while the server runs."""
        cache.clear_all()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/admin/runs", response_model=list[db.AdminRun])
    def admin_runs(status_filter: str | None = None, uid: str | None = None,
                   _: AuthUser = Depends(require_admin), conn: sqlite3.Connection = Depends(get_db)):
        """All runs (newest 200), optionally filtered by status or user."""
        return db.admin_list_runs(conn, status_filter, uid)

    @app.get("/admin/runs/{run_id}/report", response_model=EvaluationReport)
    def admin_report(run_id: str, _: AuthUser = Depends(require_admin),
                     conn: sqlite3.Connection = Depends(get_db)):
        """Any user's report, for supervision."""
        owner = db.admin_get_run_owner(conn, run_id)
        if owner is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        return _report(conn, owner, run_id)

    @app.get("/admin/runs/{run_id}/repo-report", response_model=RepoReport)
    def admin_repo_report(run_id: str, _: AuthUser = Depends(require_admin),
                          conn: sqlite3.Connection = Depends(get_db)):
        """Any user's repo scan report, for supervision."""
        owner = db.admin_get_run_owner(conn, run_id)
        if owner is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        return _report(conn, owner, run_id, "repo")

    @app.get("/admin/runs/{run_id}/website-report", response_model=WebsiteReport)
    def admin_website_report(run_id: str, _: AuthUser = Depends(require_admin),
                             conn: sqlite3.Connection = Depends(get_db)):
        """Any user's website report, for supervision."""
        owner = db.admin_get_run_owner(conn, run_id)
        if owner is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        return _report(conn, owner, run_id, "website")

    @app.post("/admin/runs/{run_id}/cancel", response_model=db.RunRecord)
    async def admin_cancel(run_id: str, _: AuthUser = Depends(require_admin),
                           conn: sqlite3.Connection = Depends(get_db),
                           runs: RunManager = Depends(get_runs)):
        """Stop any user's queued or running run (e.g. one that is hammering a bot)."""
        owner = db.admin_get_run_owner(conn, run_id)
        if owner is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        return await cancel_my_run(run_id, AuthUser(uid=owner), conn, runs)

    return app


app = create_app()
