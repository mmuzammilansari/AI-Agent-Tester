"""FastAPI app (Chunk 2: health, login sync, current user).

Run it:  uv run agent-tester      (or: uv run uvicorn agent_tester.api:app --reload)
Docs:    http://127.0.0.1:8000/docs
"""
import sqlite3
from collections.abc import Iterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from agent_tester import db
from agent_tester.auth import AuthNotConfigured, AuthUser, get_current_user
from agent_tester.config import Settings, get_settings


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

    return app


app = create_app()
