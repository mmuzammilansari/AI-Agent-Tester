"""FastAPI app.
Chunk 2: health, login sync, current user.  Chunk 3: provider guide + API-key vault.

Run it:  uv run agent-tester      (or: uv run uvicorn agent_tester.api:app --reload)
Docs:    http://127.0.0.1:8000/docs
"""
import sqlite3
from collections.abc import Iterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from agent_tester import db, llm, vault
from agent_tester.connector import TargetConnector
from agent_tester.auth import AuthNotConfigured, AuthUser, get_current_user
from agent_tester.config import Settings, get_settings
from agent_tester.providers import PROVIDERS, ProviderInfo
from agent_tester.schemas import Provider, TargetConfig


class SaveKeyRequest(BaseModel):
    api_key: SecretStr = Field(description="The provider key. Stored encrypted, never returned.")
    model: str | None = Field(default=None, max_length=100,
                              description="Model to use with this key; empty = provider default")
    check: bool = Field(default=True, description="Ask the provider if the key works before saving")


class SaveKeyResponse(BaseModel):
    key: vault.StoredKey
    check: llm.KeyCheck | None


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
}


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


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db(get_settings().db_path)   # create tables on startup
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Agent Tester API", version="0.2.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,     # only our Next.js app, never "*"
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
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

    @app.post("/auth/session", response_model=db.UserRecord)
    def start_session(user: AuthUser = Depends(get_current_user),
                      conn: sqlite3.Connection = Depends(get_db)):
        """Call once right after sign-in. Creates the user row on first login."""
        return db.upsert_user(conn, user.uid, user.email, user.name, user.provider)

    @app.get("/me", response_model=db.UserRecord)
    def me(user: AuthUser = Depends(get_current_user),
           conn: sqlite3.Connection = Depends(get_db)):
        """The signed-in user's own profile. There is no /users/{uid}: you can only see yourself."""
        record = db.get_user(conn, user.uid)
        if record is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Call POST /auth/session first")
        return record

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

    return app


app = create_app()
