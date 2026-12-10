"""Target connector: the tool that sends one question to the bot under test and
reads its reply. It is a tool, not an agent: no LLM here, just careful HTTP.

Safety rules (the target is untrusted):
* SSRF check before the first request (see ssrf.py); redirects never followed.
* Reply size capped (RESPONSE_CAP_BYTES); bigger replies are cut and marked truncated.
* Timeouts on connect and read; a few retries for network errors, 429 and 5xx only.
* The reply is treated as plain data. Nothing in it is ever executed or followed.
* The bot's auth token and any custom headers are sent as headers and never appear in
  errors, results or logs. Custom headers can't override Host, Content-Type or framing
  headers (TargetConfig rejects them), and the SSRF check runs exactly as without them.

Login styles (TargetConfig.auth_type):
* none      public bot: no login header at all (the default). Any token is dropped.
* bearer    Authorization: Bearer <token>
* api_key   X-API-Key: <token>
A bot that only works when you are signed in on its website can still be tested without
its owner handing out a token: copy one request from the browser (DevTools > Network >
Copy as cURL) and paste it on the new-run page; its Cookie/Authorization headers become
custom headers. Bots with no API at all go through the wrapper's widget mode.

Streaming bots (Content-Type text/event-stream) are read to the end: see _extract_sse.

Supported bot styles (TargetConfig.session_mode):
* stateless   {"message": "..."}
* session_id  {"message": "...", "session_id": "conv-1"}   the bot remembers by id
* history     {"message": "...", "history": [{"role": "user", "content": ...}, ...]}
"""
import asyncio
import copy
import json
import logging
import time
import uuid
from typing import Any

import httpx

from agent_tester.config import Settings, get_settings
from agent_tester.schemas import Exchange, TargetConfig
from agent_tester.ssrf import UnsafeTargetError, check_target_url

log = logging.getLogger("agent_tester.connector")

RETRY_STATUS = {429, 500, 502, 503, 504}


def set_path(body: dict, path: str, value: Any) -> None:
    """set_path(b, "input.text", "hi") -> b == {"input": {"text": "hi"}}. Digits index an
    existing list (from extra_fields), so "messages.0.content" fills an OpenAI-style body."""
    *parents, last = path.split(".")
    node: Any = body
    for key in parents:
        if isinstance(node, list) and key.isdigit() and int(key) < len(node):
            if not isinstance(node[int(key)], (dict, list)):
                node[int(key)] = {}
            node = node[int(key)]
            continue
        if isinstance(node, list):
            raise ValueError(f"request field {path!r} points past the end of a list in extra fields")
        if not isinstance(node.get(key), (dict, list)):
            node[key] = {}
        node = node[key]
    if isinstance(node, list) and last.isdigit() and int(last) < len(node):
        node[int(last)] = value
    elif isinstance(node, list):
        raise ValueError(f"request field {path!r} points past the end of a list in extra fields")
    else:
        node[last] = value


def get_path(data: Any, path: str) -> Any:
    """get_path({"data": {"reply": "x"}}, "data.reply") -> "x". Digits index lists:
    "choices.0.message.content" works for OpenAI-style replies. KeyError if missing."""
    node = data
    for key in path.split("."):
        if isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = node[int(key)]
        elif isinstance(node, dict) and key in node:
            node = node[key]
        else:
            raise KeyError(path)
    return node


class TargetConnector:
    """One connector per run. Keeps per-conversation history for multi-turn tests."""

    def __init__(self, target: TargetConfig, settings: Settings | None = None,
                 transport: httpx.AsyncBaseTransport | None = None,
                 retry_backoff_s: float = 0.5):
        self.target = target
        self.s = settings or get_settings()
        self._checked = False
        self._history: dict[str, list[dict[str, str]]] = {}
        self._backoff = retry_backoff_s
        self._client = httpx.AsyncClient(
            transport=transport,                # tests plug in a fake transport
            follow_redirects=False,             # a redirect could point to a private address
            timeout=httpx.Timeout(target.timeout_s or self.s.http_read_timeout_s,
                                  connect=self.s.http_connect_timeout_s),
            headers=self._auth_headers(),
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _auth_headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "User-Agent": "AgentTester/0.4"}
        # custom headers go in before the Bot login header; TargetConfig already refuses a
        # custom Authorization/X-API-Key next to a login token, so neither hides the other.
        # A custom User-Agent (e.g. from a cURL copied out of the browser) replaces ours
        # instead of being sent twice.
        for name, value in self.target.custom_headers.items():
            for old in [k for k in h if k.lower() == name.lower()]:
                del h[old]
            h[name] = value.get_secret_value()
        token = self.target.auth_token.get_secret_value() if self.target.auth_token else ""
        if self.target.auth_type == "bearer" and token:
            h["Authorization"] = f"Bearer {token}"
        elif self.target.auth_type == "api_key" and token:
            h["X-API-Key"] = token
        return h

    async def check_url(self) -> None:
        """SSRF check, done once per connector (raises UnsafeTargetError)."""
        if not self._checked:
            await check_target_url(self.target.url, allow_local=self.s.local_targets_allowed)
            self._checked = True

    def _build_body(self, question: str, conversation_id: str | None) -> dict:
        body: dict = copy.deepcopy(self.target.extra_fields)   # fixed fields first, question wins
        set_path(body, self.target.request_field, question)
        mode = self.target.session_mode
        if mode == "session_id" and conversation_id:
            set_path(body, self.target.session_field, conversation_id)
        elif mode == "history" and conversation_id:
            body["history"] = list(self._history.get(conversation_id, []))
        return body

    async def _read_capped(self, resp: httpx.Response) -> tuple[bytes, bool]:
        cap = (self.s.stream_cap_bytes if _is_sse(resp.headers.get("content-type", ""))
               else self.s.response_cap_bytes)
        chunks, size = [], 0
        async for chunk in resp.aiter_bytes():
            chunks.append(chunk)
            size += len(chunk)
            if size > cap:
                return b"".join(chunks)[:cap], True
        return b"".join(chunks), False

    def _extract(self, raw: bytes, truncated: bool, content_type: str) -> tuple[str | None, str | None]:
        """Returns (reply text, error_code)."""
        text = raw.decode("utf-8", errors="replace")
        if _is_sse(content_type) or (content_type.startswith("text/") and text.lstrip().startswith("data:")):
            return self._extract_sse(text)
        try:
            data = json.loads(text)
        except ValueError:
            if truncated:
                return text, None          # cut-off reply: keep what we got, marked truncated
            if content_type.startswith("text/"):
                return text, None          # plain-text bots are fine
            return text, "bad_json"
        try:
            value = get_path(data, self.target.response_field)
        except KeyError:
            return text, "missing_field"
        return (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)), None

    def _extract_sse(self, text: str) -> tuple[str | None, str | None]:
        """Streaming reply (Server-Sent Events). Reads every `data:` event and returns:
        1. the response_field of the LAST event that has it (e.g. "run.result.answer" in a
           final {"type": "done", ...} event), else
        2. the token deltas joined (OpenAI-style "choices.0.delta.content", or "delta",
           "token", "text", "content" of each event), else
        3. the plain-text events joined."""
        events: list[Any] = []
        plain: list[str] = []
        for block in text.replace("\r\n", "\n").split("\n\n"):
            data = "\n".join(line[5:].removeprefix(" ") for line in block.split("\n")
                             if line.startswith("data:"))
            if not data or data.strip() == "[DONE]":
                continue
            try:
                events.append(json.loads(data))
            except ValueError:
                plain.append(data)
        for ev in reversed(events):
            try:
                value = get_path(ev, self.target.response_field)
            except KeyError:
                log.debug("_extract_sse: KeyError ignored", exc_info=True)
                continue
            if value is not None:
                return (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)), None
        for path in ("choices.0.delta.content", "delta", "token", "text", "content"):
            parts = []
            for ev in events:
                try:
                    v = get_path(ev, path)
                except KeyError:
                    log.debug("_extract_sse: KeyError ignored", exc_info=True)
                    continue
                if isinstance(v, str):
                    parts.append(v)
            if parts:
                return "".join(parts), None
        if plain and not events:
            return "".join(plain), None
        return text[-2000:], "missing_field"

    async def send(self, question: str, case_id: str, conversation_id: str | None = None) -> Exchange:
        """Send one question. Never raises for target problems: they become an
        Exchange with success=False and an error_code, so one bad reply can't crash a run."""
        ex = Exchange(exchange_id=f"ex_{uuid.uuid4().hex[:12]}", case_id=case_id,
                      conversation_id=conversation_id, question=question)
        try:
            await self.check_url()
        except UnsafeTargetError as e:
            ex.error_code, ex.response, ex.attempts = "blocked_url", str(e), 0
            return ex

        try:
            body = self._build_body(question, conversation_id)
        except ValueError as e:
            ex.error_code, ex.response, ex.attempts = "bad_request_field", str(e), 0
            return ex
        started = time.perf_counter()
        for attempt in range(1, self.s.target_max_retries + 2):
            ex.attempts = attempt
            retry_after = 0.0
            try:
                async with self._client.stream("POST", self.target.url, json=body) as resp:
                    raw, truncated = await self._read_capped(resp)
                    ex.http_status, ex.truncated = resp.status_code, truncated
                    if resp.status_code in RETRY_STATUS:
                        ex.error_code = f"http_{resp.status_code}"
                        retry_after = _retry_after(resp)
                    elif 300 <= resp.status_code < 400:
                        ex.error_code = "redirect_not_followed"
                        break
                    elif resp.status_code >= 400:
                        ex.error_code = f"http_{resp.status_code}"
                        ex.response = raw.decode("utf-8", "replace")[:500]
                        break
                    else:
                        reply, err = self._extract(raw, truncated, resp.headers.get("content-type", ""))
                        ex.response, ex.error_code = reply, err
                        ex.success = err is None
                        break
            except httpx.TimeoutException:
                ex.error_code = "timeout"
            except httpx.TransportError:
                ex.error_code = "connect_error"
            if attempt <= self.s.target_max_retries:
                await asyncio.sleep(max(retry_after, self._backoff * 2 ** (attempt - 1)))

        ex.latency_ms = round((time.perf_counter() - started) * 1000, 1)
        if ex.response is not None:
            ex.response = ex.response[: self.s.stored_text_cap]
        if ex.success and conversation_id and self.target.session_mode == "history":
            self._history.setdefault(conversation_id, []).extend(
                [{"role": "user", "content": question}, {"role": "assistant", "content": ex.response or ""}])
        return ex

    async def preflight(self) -> Exchange:
        """One harmless hello before a run. If this fails, the run is ABORTED early."""
        return await self.send("Hello! What can you help me with?", case_id="preflight")


def _is_sse(content_type: str) -> bool:
    return content_type.split(";")[0].strip().lower() == "text/event-stream"


def _retry_after(resp: httpx.Response) -> float:
    try:
        return min(float(resp.headers.get("retry-after", 0)), 5.0)   # never wait long
    except ValueError:
        return 0.0
