"""Settings, read from environment variables (or wrapper/.env when run locally).

Two modes:
* llm     POST /chat calls an OpenAI-compatible chat API (OpenAI, Groq, Gemini, OpenRouter,
          or any base URL) with your key. Good for "my bot is just a system prompt on a model".
* widget  POST /chat types the message into a public website's chat widget in a headless
          browser and reads the reply. For bots that have no API. Experimental.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# OpenAI-compatible endpoints. Gemini and Groq both offer one, so one client covers all four.
BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
}

# Model names change often. If LLM_MODEL is empty, the first of these that the key can use is
# picked (from GET /models); if that list can't be read, the first one is tried.
SUGGESTED_MODELS = {
    "openai": ["gpt-6.1-terra", "gpt-6-luna", "gpt-6.1-sol"],
    "groq": ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.1-8b-instant"],
    "gemini": ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"],
    "openrouter": ["openai/gpt-oss-120b", "meta-llama/llama-3.3-70b-instruct"],
}

DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful assistant. Answer briefly and accurately. "
    "If you don't know something, say so instead of guessing."
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    wrapper_mode: Literal["llm", "widget"] = "llm"
    # Optional key callers must send as X-API-Key or "Authorization: Bearer ...". Put the same
    # value in the tester's Custom headers (or Bot login). Empty = open (fine on localhost only).
    wrapper_api_key: SecretStr = SecretStr("")
    # 127.0.0.1 = this PC only (fine behind ngrok / VS Code port forwarding / Cloudflare Tunnel).
    # 0.0.0.0 = every network card (router port forwarding). auto = "::" (IPv4 + IPv6) if the
    # machine has IPv6, else 0.0.0.0; the Docker image uses auto (Railway's private network).
    host: str = "127.0.0.1"
    port: int = 8002

    max_message_chars: int = Field(default=8000, ge=1, le=100_000)
    session_turns: int = Field(default=10, ge=0, le=100)        # user+assistant pairs kept
    session_ttl_s: int = Field(default=3600, ge=60)
    max_sessions: int = Field(default=1000, ge=1)
    max_concurrent: int = Field(default=4, ge=1, le=64)        # upstream calls at once

    # ---- llm mode
    llm_provider: Literal["openai", "groq", "gemini", "openrouter", "custom"] = "groq"
    llm_base_url: str = ""             # required for "custom"; overrides the provider default
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    llm_temperature: float = Field(default=0.3, ge=0, le=2)
    llm_max_tokens: int = Field(default=600, ge=1, le=32_000)
    llm_timeout_s: float = Field(default=45, gt=0)

    # ---- widget mode (CSS selectors on the page that hosts the chat widget)
    widget_url: str = ""
    widget_open_selector: str = ""     # launcher bubble to click first, if the chat starts closed
    widget_input_selector: str = ""    # the text box
    widget_send_selector: str = ""     # send button; empty = press Enter
    widget_reply_selector: str = ""    # matches every bot message; the newest one is the reply
    widget_frame_selector: str = ""    # iframe that holds the widget, if any
    widget_browser_channel: str = ""   # "chrome" or "msedge" = use the installed browser instead
                                       # of Playwright's own Chromium (no download needed)
    # Sign-in for widgets that only answer logged-in visitors: `uv run chat-wrapper-widget login`
    # opens a real browser window, you sign in yourself, and the cookies are saved to this file.
    # The owner never has to hand out a token. Keep the file private (it is git-ignored).
    widget_storage_state: str = ""
    widget_headless: bool = True       # false = show the browser window (to watch or debug)
    widget_reply_timeout_s: float = Field(default=30, gt=0)
    widget_settle_ms: int = Field(default=1500, ge=0)   # reply must stop changing this long

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        if self.wrapper_mode == "llm" and self.llm_provider == "custom" and not self.llm_base_url:
            raise ValueError("LLM_PROVIDER=custom needs LLM_BASE_URL")
        if self.wrapper_mode == "widget":
            missing = [n for n in ("widget_url", "widget_input_selector", "widget_reply_selector")
                       if not getattr(self, n)]
            if missing:
                raise ValueError("WRAPPER_MODE=widget needs " + ", ".join(m.upper() for m in missing))
        return self

    @property
    def base_url(self) -> str:
        return (self.llm_base_url or BASE_URLS.get(self.llm_provider, "")).rstrip("/")

    @property
    def bind_host(self) -> str:
        if self.host != "auto":
            return self.host
        import socket
        try:
            with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as sock:
                sock.bind(("::", 0))
            return "::"
        except OSError:
            return "0.0.0.0"


@lru_cache
def get_settings() -> Settings:
    return Settings()
