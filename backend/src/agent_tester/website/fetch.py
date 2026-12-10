"""Safe HTTP for the website scan.

Every URL (and every redirect hop) goes through the SSRF check first, so a public site can't
bounce the scanner to 127.0.0.1, 169.254.169.254 or the host's own network. Bodies are read
up to a size cap, and nothing is ever executed: this is plain HTTP. The browser part
(render.py) uses the same check for every request the page makes.
"""
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin

import httpx

from agent_tester.config import Settings
from agent_tester.ssrf import UnsafeTargetError, check_target_url

UrlCheck = Callable[[str], Awaitable[None]]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36 ProbelabSiteCheck/1.0")
MAX_REDIRECTS = 5


@dataclass
class Fetched:
    url: str                                      # final URL after redirects
    status: int | None
    headers: httpx.Headers = field(default_factory=httpx.Headers)
    body: bytes = b""
    elapsed_ms: float = 0                         # time to the response headers (TTFB-ish)
    redirects: list[str] = field(default_factory=list)
    error: str | None = None                      # "blocked", "timeout", "tls", "connect", ...
    error_text: str = ""
    truncated: bool = False
    set_cookies: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 300

    @property
    def text(self) -> str:
        ctype = self.headers.get("content-type", "")
        enc = "utf-8"
        if "charset=" in ctype:
            enc = ctype.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
        try:
            return self.body.decode(enc, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()


def default_check(settings: Settings) -> UrlCheck:
    cache: dict[str, None] = {}

    async def check(url: str) -> None:
        host = httpx.URL(url).host
        if host in cache:
            return
        await check_target_url(url, allow_local=settings.local_targets_allowed)
        cache[host] = None
    return check


class SafeFetcher:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None,
                 url_check: UrlCheck | None = None):
        self.settings = settings
        self.check = url_check or default_check(settings)
        self.max_bytes = settings.website_max_page_kb * 1024
        self.requests = 0
        self.client = httpx.AsyncClient(
            transport=transport, follow_redirects=False, verify=True,
            timeout=httpx.Timeout(settings.website_timeout_s, connect=min(10.0, settings.website_timeout_s)),
            headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                     "Accept-Language": "en", "Accept-Encoding": "gzip, deflate"})

    async def __aenter__(self) -> "SafeFetcher":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.client.aclose()

    async def get(self, url: str, method: str = "GET", max_bytes: int | None = None,
                  follow: bool = True) -> Fetched:
        cap = max_bytes or self.max_bytes
        hops: list[str] = []
        cookies: list[str] = []
        current = url
        started = time.monotonic()
        for _ in range(MAX_REDIRECTS + 1):
            try:
                await self.check(current)
            except UnsafeTargetError as e:
                return Fetched(current, None, redirects=hops, error="blocked", error_text=str(e))
            self.requests += 1
            try:
                async with self.client.stream(method, current) as r:
                    elapsed = (time.monotonic() - started) * 1000
                    cookies += r.headers.get_list("set-cookie")
                    if follow and r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        hops.append(current)
                        current = urljoin(current, r.headers["location"])
                        continue
                    body = bytearray()
                    truncated = False
                    if method != "HEAD":
                        async for chunk in r.aiter_bytes():
                            body += chunk
                            if len(body) > cap:
                                truncated = True
                                del body[cap:]
                                break
                    return Fetched(current, r.status_code, r.headers, bytes(body), round(elapsed, 1),
                                   hops, truncated=truncated, set_cookies=cookies)
            except httpx.TimeoutException:
                return Fetched(current, None, redirects=hops, error="timeout",
                               error_text=f"No answer within {self.settings.website_timeout_s:.0f} s")
            except httpx.ConnectError as e:
                msg = str(e)
                kind = "tls" if ("CERTIFICATE" in msg.upper() or "SSL" in msg.upper()) else "connect"
                return Fetched(current, None, redirects=hops, error=kind, error_text=msg[:200])
            except httpx.HTTPError as e:
                return Fetched(current, None, redirects=hops, error="http", error_text=f"{type(e).__name__}")
        return Fetched(current, None, redirects=hops, error="redirects", error_text="Too many redirects")
