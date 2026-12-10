"""LLM mode: one OpenAI-compatible /chat/completions call per message."""
import asyncio
import logging

import httpx

from chat_wrapper.config import SUGGESTED_MODELS, Settings

log = logging.getLogger("chat_wrapper.llm")


class UpstreamError(Exception):
    """The provider failed. `status` is what /chat answers with (429 stays 429 so the
    tester backs off and retries; anything else becomes 502)."""
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def pick_model(provider: str, available: list[str], wanted: str = "") -> str:
    if wanted:
        return wanted
    suggestions = SUGGESTED_MODELS.get(provider, [])
    for m in suggestions:
        if not available or m in available:
            return m
    if available:
        return available[0]
    raise UpstreamError(502, "Set LLM_MODEL: no model could be chosen for this provider")


class LLMBackend:
    def __init__(self, s: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.s = s
        if not s.llm_api_key.get_secret_value():
            log.warning("LLM_API_KEY is empty: the provider will refuse every call")
        self._client = httpx.AsyncClient(
            base_url=s.base_url, transport=transport, timeout=s.llm_timeout_s,
            headers={"Authorization": f"Bearer {s.llm_api_key.get_secret_value()}"},
        )
        self._model: str | None = s.llm_model or None
        self._model_lock = asyncio.Lock()
        self._slots = asyncio.Semaphore(s.max_concurrent)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def model(self) -> str:
        """LLM_MODEL, or the first suggested model the key can use (looked up once)."""
        if self._model:
            return self._model
        async with self._model_lock:
            if not self._model:
                available: list[str] = []
                try:
                    r = await self._client.get("/models")
                    if r.status_code == 200:
                        # Gemini lists "models/gemini-...", the others plain ids
                        available = [m["id"].removeprefix("models/") for m in r.json().get("data", [])
                                     if isinstance(m, dict) and "id" in m]
                except (httpx.HTTPError, ValueError):
                    log.debug("model: (httpx.HTTPError, ValueError) ignored", exc_info=True)
                self._model = pick_model(self.s.llm_provider, available)
                log.info("using model %s", self._model)
        return self._model

    async def reply(self, history: list[dict[str, str]], message: str, session_id: str | None = None) -> str:
        messages = [{"role": "system", "content": self.s.system_prompt}] if self.s.system_prompt else []
        messages += history + [{"role": "user", "content": message}]
        body = {"model": await self.model(), "messages": messages,
                "temperature": self.s.llm_temperature, "max_tokens": self.s.llm_max_tokens}
        async with self._slots:
            try:
                r = await self._client.post("/chat/completions", json=body)
            except httpx.TimeoutException:
                raise UpstreamError(504, "The model took too long to answer") from None
            except httpx.HTTPError:
                raise UpstreamError(502, "Couldn't reach the model provider") from None
        if r.status_code == 429:
            raise UpstreamError(429, "The model provider is rate limiting this key. Try again shortly.")
        if r.status_code in (401, 403):
            raise UpstreamError(502, "The model provider rejected LLM_API_KEY")
        if r.status_code >= 400:
            # never echo the provider's body: it can contain the request, and is not ours to show
            raise UpstreamError(502, f"The model provider answered HTTP {r.status_code}")
        try:
            content = r.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise UpstreamError(502, "The model provider sent an unexpected reply") from None
        return content if isinstance(content, str) else str(content or "")
