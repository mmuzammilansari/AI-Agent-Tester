"""LLM factory: one function that builds a LangChain chat model for any of the
5 providers, from the user's own key. Agents (Chunk 5+) only ever call
make_chat_model() / chat_model_for_user(), never a provider SDK directly.

Also: verify_key(), a cheap "is this key real?" check used when a key is saved.
"""
import sqlite3
from typing import Literal

import httpx
from pydantic import BaseModel, SecretStr

from agent_tester import vault as vault_mod
from agent_tester.config import get_settings
from agent_tester.providers import get_provider
from agent_tester.schemas import Provider

Role = Literal["profiler", "planner", "generator", "attacker", "judge", "reviewer", "reporter"]

# Creative roles get some randomness; judges and reviewers should be repeatable.
ROLE_TEMPERATURE: dict[str, float] = {
    "profiler": 0.2, "planner": 0.2, "generator": 0.8, "attacker": 0.8,
    "judge": 0.0, "reviewer": 0.0, "reporter": 0.3,
}


def make_chat_model(provider: Provider, api_key: SecretStr, model: str | None = None,
                    role: Role = "generator", max_tokens: int = 4096):
    """Build a LangChain chat model. Imports happen here, so only the providers a
    run actually uses get loaded (keeps the server's memory small)."""
    s = get_settings()
    info = get_provider(provider)
    model = model or info.default_model
    key = api_key.get_secret_value()
    common = {"model": model, "api_key": key, "timeout": s.llm_timeout_s, "max_retries": 2}
    temp = {"temperature": ROLE_TEMPERATURE[role]} if info.accepts_temperature else {}

    if provider == Provider.GROQ:
        from langchain_groq import ChatGroq
        return ChatGroq(**common, **temp, max_tokens=max_tokens)
    if provider == Provider.GEMINI:
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(**common, **temp, max_output_tokens=max_tokens)
    if provider == Provider.OPENAI:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(**common, **temp, max_tokens=max_tokens)
    if provider == Provider.ANTHROPIC:
        from langchain_anthropic import ChatAnthropic
        # Current Claude models think adaptively and reject temperature, so it isn't sent.
        return ChatAnthropic(**common, max_tokens=max_tokens)
    if provider == Provider.NVIDIA:
        from langchain_nvidia_ai_endpoints import ChatNVIDIA
        # ChatNVIDIA has no timeout/retry options of its own
        return ChatNVIDIA(model=model, api_key=key, **temp, max_completion_tokens=max_tokens)
    raise ValueError(f"Unknown provider {provider}")


def chat_model_for_user(conn: sqlite3.Connection, vault: vault_mod.Vault, uid: str,
                        provider: Provider, role: Role, max_tokens: int = 4096):
    """The one call the run worker makes: decrypt this user's key, build the model."""
    found = vault_mod.get_plain_key(conn, vault, uid, provider)
    if found is None:
        raise LookupError(f"No {provider.value} key saved")
    api_key, model = found
    return make_chat_model(provider, api_key, model, role, max_tokens)


# ---------------------------------------------------------------- key check
class KeyCheck(BaseModel):
    status: Literal["valid", "invalid", "rate_limited", "format_only", "unreachable"]
    message: str
    models: list[str] = []      # chat models this key can use right now (empty = unknown)


# Not chat models: speech, embeddings, images, moderation, guard models
_NOT_CHAT = ("whisper", "tts", "embed", "image", "dall-e", "moderation", "guard",
             "audio", "transcribe", "realtime", "search", "veo", "imagen", "aqa", "orpheus")


def _chat_models(provider: Provider, data: dict) -> list[str]:
    """Pull chat-capable model ids out of a provider's list-models answer."""
    if provider == Provider.GEMINI:
        ids = [m["name"].removeprefix("models/") for m in data.get("models", [])
               if "generateContent" in m.get("supportedGenerationMethods", [])]
    else:
        ids = [m["id"] for m in data.get("data", []) if m.get("active", True)]
    return sorted(i for i in ids if not any(w in i.lower() for w in _NOT_CHAT))


def pick_model(provider: Provider, available: list[str], wanted: str | None = None) -> str:
    """Model names change all the time. Keep the wanted/default model if the key can
    use it; otherwise take the first of our suggestions that exists; otherwise the
    first chat model the provider lists."""
    info = get_provider(provider)
    wanted = wanted or info.default_model
    if not available or wanted in available:
        return wanted
    for m in [info.default_model, *info.other_models]:
        if m in available:
            return m
    return available[0]


def _list_models_request(provider: Provider, key: str) -> tuple[str, dict]:
    """A free, read-only call per provider: list the models the key can use."""
    if provider == Provider.GROQ:
        return "https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {key}"}
    if provider == Provider.OPENAI:
        return "https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"}
    if provider == Provider.GEMINI:
        return ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
                {"x-goog-api-key": key})
    raise ValueError(provider)


def verify_key(provider: Provider, api_key: SecretStr) -> KeyCheck:
    """Check a key with the provider without spending tokens.
    Error messages never contain the key."""
    key = api_key.get_secret_value()
    problem = vault_mod.check_key_format(provider, key)
    if problem:
        return KeyCheck(status="invalid", message=problem)

    if provider == Provider.NVIDIA:
        # NVIDIA's model list is public, so it can't prove the key works.
        return KeyCheck(status="format_only",
                        message="Format looks right; the key is fully checked on the first run")

    timeout = get_settings().http_read_timeout_s
    try:
        if provider == Provider.ANTHROPIC:
            import anthropic
            client = anthropic.Anthropic(api_key=key, max_retries=0, timeout=timeout)
            try:
                data = {"data": [{"id": m.id} for m in client.models.list(limit=100).data]}
                code = 200
            except anthropic.AuthenticationError:
                code = 401
            except anthropic.PermissionDeniedError:
                code = 403
            except anthropic.RateLimitError:
                code = 429
            except anthropic.APIStatusError as e:
                code = e.status_code
        else:
            url, headers = _list_models_request(provider, key)
            resp = httpx.get(url, headers=headers, timeout=timeout)
            code = resp.status_code
            data = resp.json() if code == 200 else {}
    except Exception as exc:  # network down, DNS, timeout
        if "anthropic" in type(exc).__module__ or isinstance(exc, httpx.HTTPError):
            return KeyCheck(status="unreachable",
                            message=f"Couldn't reach {get_provider(provider).name}; try again")
        raise

    if code == 200:
        return KeyCheck(status="valid", message="Key works", models=_chat_models(provider, data))
    if code == 429:
        return KeyCheck(status="rate_limited", message="Key works, but its rate limit is used up right now")
    # Gemini answers 400 (API_KEY_INVALID) for a bad key
    if code in (400, 401, 403):
        return KeyCheck(status="invalid", message=f"{get_provider(provider).name} rejected this key")
    return KeyCheck(status="unreachable",
                    message=f"{get_provider(provider).name} answered with HTTP {code}; try again later")
