"""POST /chat in front of an LLM provider or a public chat widget.

Request (any of the tester's three session modes works):
    {"message": "...", "session_id": "conv-1"}                    the wrapper remembers by id
    {"message": "...", "history": [{"role": "user", ...}, ...]}  the caller sends the history
    {"message": "..."}                                            stateless
Response:
    {"answer": "...", "session_id": "conv-1"}

Point the Agent Tester at https://<wrapper>/chat with request field "message" and response
field "answer" (the defaults). If WRAPPER_API_KEY is set, add it as a custom header
X-API-Key (or choose Bot login > API key header).
"""
import hmac
import logging
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from chat_wrapper.config import Settings, get_settings
from chat_wrapper.llm_backend import LLMBackend, UpstreamError
from chat_wrapper.sessions import SessionStore

log = logging.getLogger("chat_wrapper")

OPEN_PATHS = {"/health", "/docs", "/openapi.json"}


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=100_000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = Field(default=None, max_length=200)
    history: list[Turn] | None = Field(default=None, max_length=200)


class ChatResponse(BaseModel):
    answer: str
    session_id: str | None = None


def _key_ok(request: Request, expected: str) -> bool:
    sent = request.headers.get("x-api-key") or ""
    auth = request.headers.get("authorization") or ""
    if not sent and auth.lower().startswith("bearer "):
        sent = auth[7:].strip()
    return bool(sent) and hmac.compare_digest(sent.encode(), expected.encode())


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None,
               backend=None) -> FastAPI:
    """transport: fake provider for tests. backend: anything with `async reply(history, message)`
    and `async aclose()`; defaults to the mode's backend."""
    s = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if backend is not None:
            app.state.backend = backend
        elif s.wrapper_mode == "widget":
            from chat_wrapper.widget_backend import WidgetBackend   # needs the "widget" extra
            app.state.backend = WidgetBackend(s)
        else:
            app.state.backend = LLMBackend(s, transport=transport)
        app.state.sessions = SessionStore(s.session_turns, s.session_ttl_s, s.max_sessions)
        yield
        await app.state.backend.aclose()

    app = FastAPI(title="Chat wrapper", version="0.1.0", lifespan=lifespan)
    expected = s.wrapper_api_key.get_secret_value()
    if not expected:
        log.warning("WRAPPER_API_KEY is empty: anyone who finds the URL can spend your LLM key")

    @app.middleware("http")
    async def require_key(request: Request, call_next):
        if expected and request.url.path not in OPEN_PATHS and not _key_ok(request, expected):
            return JSONResponse(status_code=401, content={"detail": "Missing or wrong API key"})
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError):
        errors = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})

    @app.get("/health")
    async def health(request: Request, check: bool = False):
        """Cheap by default. In widget mode, ?check=true also launches the browser, opens
        WIDGET_URL and looks for the selectors (503 if anything fails). Open without the API
        key, so it never reveals more than which part is broken."""
        info: dict = {"status": "ok", "mode": s.wrapper_mode}
        if s.wrapper_mode == "llm":
            info["provider"] = s.llm_provider
            return info
        be = request.app.state.backend
        info["browser"] = "running" if getattr(be, "browser_running", False) else "not started"
        if check and hasattr(be, "health_check"):
            info["widget"] = await be.health_check()
            if not info["widget"]["ok"]:
                info["status"] = "error"
                return JSONResponse(status_code=503, content=info)
        return info

    @app.post("/chat", response_model=ChatResponse)
    async def chat(body: ChatRequest, request: Request) -> ChatResponse:
        if len(body.message) > s.max_message_chars:
            raise HTTPException(413, f"Message is longer than {s.max_message_chars} characters")
        sessions: SessionStore = request.app.state.sessions
        if body.history is not None:
            history = [t.model_dump() for t in body.history][-s.session_turns * 2:] if s.session_turns else []
        elif body.session_id:
            history = sessions.get(body.session_id)
        else:
            history = []
        try:
            answer = await request.app.state.backend.reply(history, body.message, session_id=body.session_id)
        except UpstreamError as e:
            raise HTTPException(e.status, e.message) from None
        if body.session_id and body.history is None:
            sessions.add(body.session_id, body.message, answer)
        return ChatResponse(answer=answer, session_id=body.session_id)

    return app
