"""Central configuration.

Everything tunable lives here, read from environment variables / .env.
Other modules never call os.getenv directly: they import get_settings().
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# backend/ folder. .env and relative paths are resolved from here, so commands work
# no matter which folder you run them from.
BACKEND_DIR = Path(__file__).resolve().parents[2]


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
    # Web API key: public (it ships in the frontend). Backend only uses it in dev scripts.
    firebase_web_api_key: str = ""
    # Sign-in providers whose email must be verified (Google/GitHub are trusted by Firebase).
    require_verified_email_for: list[str] = ["password"]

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
    response_cap_bytes: int = 64 * 1024
    stored_text_cap: int = 8192

    # ---- target safety (SSRF) ----
    # Local/private addresses (localhost, 192.168.x, 10.x ...) are blocked unless allowed.
    # Unset = allowed in dev (so the dummy bot on localhost works), blocked in prod.
    allow_local_targets: bool | None = None
    target_max_retries: int = Field(default=2, ge=0, le=5)

    # ---- server load protection ----
    max_concurrent_runs: int = Field(default=2, ge=1)
    max_runs_per_user_per_day: int = Field(default=5, ge=1)

    @model_validator(mode="after")
    def _prod_needs_secrets(self) -> "Settings":
        if self.app_env == "prod":
            missing = [
                name for name, val in {
                    "VAULT_MASTER_KEY": self.vault_master_key.get_secret_value(),
                    "FIREBASE_PROJECT_ID": self.firebase_project_id,
                    "FIREBASE_CREDENTIALS_PATH": self.firebase_credentials_path,
                }.items() if not val
            ]
            if missing:
                raise ValueError(f"Missing required settings in prod: {', '.join(missing)}")
        return self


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


@lru_cache
def get_settings() -> Settings:
    """Cached singleton: settings are read once per process."""
    return Settings()