"""Central configuration.

Everything tunable lives here, read from environment variables / .env.
Other modules never call os.getenv directly: they import get_settings().
"""
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


# backend/ folder. .env and relative paths are resolved from here, so commands work
# no matter which folder you run them from. When the package is installed into
# site-packages (pip/uv), __file__ is deep inside .venv; fall back to cwd.
_PKG_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = _PKG_DIR if (_PKG_DIR / "pyproject.toml").exists() else Path.cwd()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # ---- app ----
    app_env: Literal["dev", "prod"] = "dev"
    data_dir: str = "data"
    cors_origins: list[str] = ["http://localhost:3000"]

    # ---- secrets (SecretStr prints as '**********', so it can't leak into logs) ----
    vault_master_key: SecretStr = SecretStr("")
    firebase_project_id: str = ""
    firebase_credentials_path: str = ""
    # Alternative for hosts without a file system you control (Railway, Render): paste the
    # whole service-account JSON (or its base64) into this variable. Wins over the path.
    firebase_credentials_json: SecretStr = SecretStr("")
    # Web API key: public (it ships in the frontend). Backend only uses it in dev scripts.
    firebase_web_api_key: str = ""
    # Sign-in providers whose email must be verified (Google/GitHub are trusted by Firebase).
    require_verified_email_for: list[str] = ["password"]

    # ---- app key: a shared secret between the Next.js server and this API ----
    # Every request (except /health) must send it as the X-API-Key header.
    # Empty = no check (allowed in dev only; prod refuses to start without it).
    # Generate: uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
    app_api_key: SecretStr = SecretStr("")

    # ---- in-memory cache (per process; cleared on restart) ----
    cache_enabled: bool = True
    cache_ttl_s: int = Field(default=3600, ge=1)      # LLM answers reused for 1 hour
    cache_max_items: int = Field(default=2000, ge=10)

    # ---- admin panel ----
    # Comma-separated, e.g. ADMIN_EMAILS=you@gmail.com,friend@gmail.com
    admin_emails: Annotated[list[str], NoDecode] = []
    admin_uids: Annotated[list[str], NoDecode] = []

    # ---- per-run hard limits (loop guards) ----
    max_turns: int = Field(default=30, ge=1, le=30)
    max_llm_calls: int = Field(default=40, ge=1)
    max_llm_attempts: int = Field(default=80, ge=1)
    max_target_attempts: int = Field(default=60, ge=1)
    graph_limit: int = Field(default=128, ge=10)
    run_deadline_s: int = Field(default=600, ge=30)
    finalize_reserve_s: int = Field(default=10, ge=1)

    # ---- timeouts and caps ----
    http_connect_timeout_s: float = 5
    http_read_timeout_s: float = 20
    llm_timeout_s: float = 30
    judge_retry_pause_s: float = Field(default=3.0, ge=0, le=30)   # wait before retrying a failed judge batch
    response_cap_bytes: int = 64 * 1024
    # Streaming (text/event-stream) replies carry progress events before the answer, so they
    # may be bigger; only the final answer is kept (stored_text_cap).
    stream_cap_bytes: int = Field(default=2 * 1024 * 1024, ge=1024)
    stored_text_cap: int = 8192

    # ---- target safety (SSRF) ----
    # Local/private addresses (localhost, 192.168.x, 10.x ...) are blocked unless allowed.
    # Unset = allowed in dev (so the dummy bot on localhost works), blocked in prod.
    allow_local_targets: bool | None = None
    target_max_retries: int = Field(default=2, ge=0, le=5)

    # ---- server load protection ----
    max_concurrent_runs: int = Field(default=2, ge=1)
    max_runs_per_user_per_day: int = Field(default=5, ge=1)

    # ---- repo evaluation (Chunk 13) ----
    # Only https links to these hosts can be cloned (no file://, ssh, or internal hosts).
    repo_allowed_hosts: Annotated[list[str], NoDecode] = ["github.com", "gitlab.com", "bitbucket.org"]
    repo_max_mb: int = Field(default=200, ge=1)               # whole repo / ZIP after unpacking
    repo_max_files: int = Field(default=5000, ge=10)          # files walked
    repo_max_file_kb: int = Field(default=1024, ge=1)         # bigger files are skipped
    repo_max_scan_mb: int = Field(default=40, ge=1)           # text read into memory in total
    repo_clone_timeout_s: int = Field(default=120, ge=5)
    repo_deadline_s: int = Field(default=300, ge=30)
    repo_osv_enabled: bool = True                             # known-CVE lookup on osv.dev
    repo_osv_url: str = "https://api.osv.dev"
    repo_work_dir: str = ""                                   # empty = <DATA_DIR>/repos

    # ---- website evaluation (Chunk 14) ----
    # "auto" = open the page in a headless browser (Playwright) when one is installed, else the
    # static checks only. "off" = never start a browser. The browser is found in this order:
    # WEBSITE_BROWSER_CHANNEL, Playwright's own Chromium, then the installed Chrome / Edge.
    website_render: Literal["auto", "off"] = "auto"
    website_browser_channel: str = ""                         # "chrome" / "msedge" / "" (auto)
    website_max_pages: int = Field(default=8, ge=1, le=30)    # deep scan; quick = the start page
    website_max_page_kb: int = Field(default=3072, ge=64)     # HTML read per page
    website_timeout_s: float = Field(default=20, ge=3, le=120)
    website_deadline_s: int = Field(default=240, ge=30)
    # Send one short "Hello" to a chat box found on the page, to learn its API (deep scan only,
    # the user can turn it off per run).
    website_chat_probe: bool = True

    @field_validator("repo_allowed_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json
                v = json.loads(v)
            else:
                v = v.split(",")
        return [x.strip().lower() for x in v if x and x.strip()]

    @field_validator("admin_emails", "admin_uids", mode="before")
    @classmethod
    def _split_list(cls, v):
        """Accept 'a@x.com,b@y.com' (easy to type in .env) as well as a JSON list."""
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json
                v = json.loads(v)
            else:
                v = [x for x in v.split(",")]
        return [x.strip().lower() if "@" in x else x.strip() for x in v if x and x.strip()]

    @model_validator(mode="after")
    def _prod_needs_secrets(self) -> "Settings":
        if self.app_env == "prod":
            missing = [
                name for name, val in {
                    "VAULT_MASTER_KEY": self.vault_master_key.get_secret_value(),
                    "FIREBASE_PROJECT_ID": self.firebase_project_id,
                    "FIREBASE_CREDENTIALS_PATH or FIREBASE_CREDENTIALS_JSON":
                        self.firebase_credentials_path
                        or self.firebase_credentials_json.get_secret_value(),
                    "APP_API_KEY": self.app_api_key.get_secret_value(),
                }.items() if not val
            ]
            if missing:
                raise ValueError(f"Missing required settings in prod: {', '.join(missing)}")
        return self


    def firebase_service_account(self) -> dict | None:
        """The service-account JSON from FIREBASE_CREDENTIALS_JSON (raw or base64), if set."""
        raw = self.firebase_credentials_json.get_secret_value().strip()
        if not raw:
            return None
        import base64
        import json
        if not raw.startswith("{"):
            raw = base64.b64decode(raw).decode("utf-8")
        return json.loads(raw)

    @property
    def local_targets_allowed(self) -> bool:
        if self.allow_local_targets is None:
            return self.app_env == "dev"
        return self.allow_local_targets

    def resolve(self, path: str) -> Path:
        """Turn a relative path from .env (e.g. '../secrets/x.json') into an absolute one."""
        p = Path(path)
        return p if p.is_absolute() else (BACKEND_DIR / p).resolve()

    @property
    def db_path(self) -> Path:
        return self.resolve(self.data_dir) / "app.db"

    @property
    def repo_dir(self) -> Path:
        """Where repos are cloned for a scan (each run gets its own folder, deleted after)."""
        return self.resolve(self.repo_work_dir) if self.repo_work_dir else self.resolve(self.data_dir) / "repos"


@lru_cache
def get_settings() -> Settings:
    """Cached singleton: settings are read once per process."""
    return Settings()