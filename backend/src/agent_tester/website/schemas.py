"""Data contracts for website evaluation (Chunk 14)."""
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, field_validator

from agent_tester.repo.schemas import FindingSeverity
from agent_tester.schemas import DTO

ScanDepth = Literal["quick", "deep"]


class WebCategory(StrEnum):
    CONTENT = "content"              # headline, call to action, reading level
    TRUST = "trust"                  # HTTPS, contact, privacy policy, terms
    ACCESSIBILITY = "accessibility"  # alt text, labels, keyboard focus, contrast (axe-core)
    SECURITY = "security"            # exposed files, headers, mixed content, cookies
    PERFORMANCE = "performance"      # load timings, page weight, render-blocking files
    CHATBOT = "chatbot"              # what we found about the bot (never scored)


def normalize_site_url(url: str) -> str:
    """'example.com' -> 'https://example.com/'. Only http(s), no user:pass@."""
    url = url.strip()
    if not url:
        raise ValueError("Enter the website's address")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("Only http:// and https:// websites can be checked")
    if parts.username or parts.password:
        raise ValueError("Remove the username/password from the link")
    if not parts.hostname or "." not in parts.hostname and parts.hostname != "localhost":
        raise ValueError("Use a full address like https://example.com")
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path or "/", parts.query, ""))


class WebsiteRunConfig(DTO):
    """What POST /website-runs accepts. No API key or token is needed."""
    url: str = Field(max_length=2048)
    depth: ScanDepth = "deep"
    chat_probe: bool = Field(default=True, description=(
        "Deep scan: if a chat box is found, send it one 'Hello' to learn its API, so the bot test "
        "can be filled in for you"))
    authorized: bool = Field(default=False, description="I own this website or may test it")

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        return normalize_site_url(v)

    @property
    def name(self) -> str:
        return urlsplit(self.url).hostname or self.url


class WebFinding(DTO):
    id: str = ""                                   # W001..., set by the scorer
    category: WebCategory
    rule: str                                      # e.g. sec.exposed_env, a11y.image-alt
    severity: FindingSeverity
    title: str
    url: str | None = None                         # the page or file it was found on
    where: str | None = None                       # CSS selector, header name, line in a JS file
    snippet: str | None = None                     # HTML / value, secrets masked
    count: int = 1                                 # how many elements share this problem
    why: str = ""
    fix: str = ""
    source: Literal["static", "browser", "axe"] = "static"


class CategoryScore(DTO):
    category: WebCategory
    score: float | None                            # 0..1; None = could not be checked
    findings: int
    by_severity: dict[str, int] = {}


class PageInfo(DTO):
    url: str
    status: int | None = None
    title: str = ""
    words: int = 0
    html_kb: float = 0
    ttfb_ms: float | None = None
    error: str | None = None


class PerfMetrics(DTO):
    """Lighthouse-style lab numbers for the start page. None = not measured."""
    ttfb_ms: float | None = None
    fcp_ms: float | None = None                    # first contentful paint (browser)
    lcp_ms: float | None = None                    # largest contentful paint (browser)
    cls: float | None = None                       # cumulative layout shift (browser)
    dom_content_loaded_ms: float | None = None
    load_ms: float | None = None
    requests: int | None = None
    transfer_kb: float | None = None
    js_kb: float | None = None
    html_kb: float | None = None
    render_blocking: int | None = None
    score: float | None = None                     # 0..1 from the numbers above


class ChatbotDetection(DTO):
    found: bool = False
    kind: Literal["none", "vendor", "custom"] = "none"
    vendor: str | None = None                      # "Intercom", "Tidio", ... or None for a custom chat
    confidence: Literal["low", "medium", "high"] = "low"
    # How "Evaluate bot" can reach it: public = call the API directly; browser_session = the API
    # wants the visitor's cookie (Paste cURL); widget = only through the chat box (wrapper).
    access: Literal["public", "browser_session", "widget"] = "public"
    evidence: list[str] = []                       # why we think so ("script widget.intercom.io")
    endpoint: str | None = None                    # chat API URL, when we found one
    method: str | None = None
    request_field: str | None = None
    response_field: str | None = None
    streaming: bool = False
    needs_login: bool = False                      # the endpoint was called with a cookie / token
    probe_sent: bool = False                       # we sent one "Hello" through the chat box
    probe_reply: str | None = None                 # first 300 chars of the bot's answer
    # Ready-to-use settings for "Evaluate bot" (TargetConfig fields, no secrets).
    suggested_target: dict[str, Any] | None = None
    # When the bot has no usable API (vendor widget): settings for the wrapper's widget mode.
    wrapper_env: dict[str, str] | None = None
    how_to_test: str = ""                          # one paragraph for the user


class WebsiteReport(DTO):
    kind: Literal["website"] = "website"
    run_id: str
    url: str                                       # what the user typed (normalized)
    final_url: str | None = None                   # after redirects
    site_name: str
    depth: ScanDepth = "deep"
    rendered: bool = False                         # a real browser opened the page
    browser: str | None = None                     # "chromium" / "chrome" ...
    axe_ran: bool = False
    pages: list[PageInfo] = []
    chatbot: ChatbotDetection = ChatbotDetection()
    perf: PerfMetrics = PerfMetrics()
    categories: list[CategoryScore]
    findings: list[WebFinding]
    overall_score: float | None
    overall_verdict: Literal["PASS", "FAIL", "INCONCLUSIVE"]
    verdict_reason: str
    summary: str = ""
    next_steps: list[str] = []
    notes: list[str] = []
    duration_s: float = 0
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
