"""Is there a chatbot on this website, and how can the tester talk to it?

Three kinds of evidence, strongest last:
1. Known chat widgets (Intercom, Drift, Tidio, Crisp, HubSpot, Zendesk, LiveChat, Botpress,
   Dialogflow Messenger, tawk.to, Chatbase, Voiceflow ...): their script URLs, globals and
   iframes, in the HTML or in the requests the page makes.
2. A home-made chat: a message box (textarea / input that says "ask", "message", "chat") next
   to a send button, chat-like containers, and chat API paths inside the site's own JavaScript
   (fetch("/api/chat"), axios.post(".../ask") ...) with the JSON field names used around them.
3. The probe (deep scan, browser): we type one "Hello" into the box and watch which request
   carries it. That request gives the endpoint, the request field and, from its answer,
   the response field, so "Evaluate bot" can be filled in without asking the owner.

No secrets are ever copied: when the chat request carries a cookie or token we only note
that it needs the visitor's login ("Paste cURL" in Evaluate bot).
"""
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

from agent_tester.website.htmlparse import Node
from agent_tester.website.schemas import ChatbotDetection


@dataclass(frozen=True)
class Vendor:
    name: str
    patterns: tuple[str, ...]                     # substrings in script src / request URLs / inline JS
    frame: str = ""                               # wrapper WIDGET_FRAME_SELECTOR
    open: str = ""                                # WIDGET_OPEN_SELECTOR
    input: str = "textarea"
    reply: str = ""
    ai: bool = False                              # sold as an AI bot (not only live chat)


VENDORS: tuple[Vendor, ...] = (
    Vendor("Intercom", ("widget.intercom.io", "js.intercomcdn.com", "intercomsettings", "api-iam.intercom.io"),
           frame='iframe[name="intercom-messenger-frame"]', open='.intercom-launcher, [aria-label="Open Intercom Messenger"]',
           input="textarea", reply=".intercom-block-paragraph", ai=True),
    Vendor("Drift", ("js.driftt.com", "drift.load", "drift.com/widget"), frame="iframe#drift-widget",
           open="#drift-widget-container button", reply=".drift-widget-message", ai=True),
    Vendor("Tidio", ("code.tidio.co", "tidiochatapi"), frame="iframe#tidio-chat-iframe", open="#button-body",
           input="textarea#new-message-textarea, textarea", reply=".message-operator", ai=True),
    Vendor("Crisp", ("client.crisp.chat", "crisp_website_id", "$crisp"), open=".cc-1brb6, [data-id='chat-open']",
           input="textarea[name='message_field'], textarea", reply=".cc-1f6l7 .cc-ix4lx, [data-from='operator']"),
    Vendor("HubSpot chat", ("js.hs-scripts.com", "js.usemessages.com", "hubspot-messages-iframe-container"),
           frame="iframe#hubspot-conversations-iframe", open="", input="textarea", reply="[data-test-id='message-bubble']"),
    Vendor("Zendesk", ("static.zdassets.com/ekr/snippet.js", "zesettings", "ze('messenger'", "zendesk.com/embeddable"),
           frame='iframe[title="Messaging window"]', open='iframe[title="Button to launch messaging window"]',
           reply="[data-testid='message-bubble']", ai=True),
    Vendor("LiveChat", ("cdn.livechatinc.com", "__lc.license", "livechatinc.com/tracking"),
           frame="iframe#chat-widget", open="#chat-widget-minimized", reply="[data-testid='agent-message']"),
    Vendor("Botpress", ("cdn.botpress.cloud", "botpresswebchat", "mediafiles.botpress.cloud", "bp-web-widget"),
           frame="iframe#webchat-iframe, iframe.bpFab", open=".bpFab, button[aria-label*='chat' i]",
           reply=".bpMessageBlocksBubble, .bpw-chat-bubble-content", ai=True),
    Vendor("Dialogflow Messenger", ("dialogflow-console/fast/messenger", "<df-messenger", "df-messenger"),
           open="df-messenger", input="df-messenger >>> input", reply="df-messenger >>> .message.bot-message", ai=True),
    Vendor("tawk.to", ("embed.tawk.to", "tawk_api"), frame="iframe[title='chat widget']", reply=".tawk-message-body"),
    Vendor("Freshchat", ("wchat.freshchat.com", "fcwidget"), frame="iframe#fc_widget", open="#fc_frame"),
    Vendor("Chatbase", ("chatbase.co/embed", "www.chatbase.co/chatbot-iframe"), frame="iframe#chatbase-bubble-window",
           open="#chatbase-bubble-button", reply="[data-role='assistant'], .bg-zinc-200", ai=True),
    Vendor("Voiceflow", ("cdn.voiceflow.com/widget", "voiceflow.chat.load"), open=".vfrc-launcher",
           input=".vfrc-chat-input textarea, textarea", reply=".vfrc-system-response", ai=True),
    Vendor("Landbot", ("static.landbot.io", "landbot.io/landbot"), ai=True),
    Vendor("Kommunicate", ("widget.kommunicate.io",), frame="iframe#kommunicate-widget-iframe", ai=True),
    Vendor("Microsoft Bot Framework", ("cdn.botframework.com", "webchat.createdirectline", "directline.botframework.com"),
           input="input[data-id='webchat-sendbox-input'], .webchat__send-box-text-box__input",
           reply=".webchat__bubble:not(.webchat__bubble--from-user) .webchat__bubble__content", ai=True),
    Vendor("Rasa Webchat", ("rasa-webchat", "socketurl"), open=".rw-launcher", input=".rw-new-message",
           reply=".rw-response", ai=True),
    Vendor("Chatwoot", ("chatwootsdk", "/packs/js/sdk.js"), frame="iframe#chatwoot_live_chat_widget", ai=False),
    Vendor("Zoho SalesIQ", ("salesiq.zoho", "$zoho.salesiq"), frame="iframe#siqiframe"),
    Vendor("Olark", ("static.olark.com", "olark.identify")),
    Vendor("Gorgias", ("config.gorgias.chat", "gorgias-chat")),
)

CHAT_WORDS = re.compile(r"chat|assistant|ask|message|question|prompt|type here|talk|bot|copilot|support|help",
                        re.I)
CHAT_CONTAINER = re.compile(r"(?:^|[\s_-])(chat|chatbot|chat-?widget|assistant|messages|conversation|bot)(?:$|[\s_-])",
                            re.I)
SEND_WORDS = re.compile(r"send|submit|ask|go|➤|→|↑|enter", re.I)
ENDPOINT_WORDS = r"chat|ask|message|messages|completion|completions|conversation|assistant|bot|query|generate|answer|prompt|inference|agent"
# "/api/chat", "/v1/chat/completions", "https://x.up.railway.app/ask" inside JS strings
ENDPOINT_RX = re.compile(
    r"""["'`]((?:https?://[a-z0-9.-]+(?::\d+)?)?/[\w./${}-]*?(?:""" + ENDPOINT_WORDS + r""")[\w./-]*)["'`]""", re.I)
FIELD_NEAR = re.compile(r"""(?:JSON\.stringify\(\s*\{|body\s*:\s*\{|data\s*:\s*\{|\.post\([^,]+,\s*\{)\s*["']?(\w{2,30})["']?\s*:""")
RESP_NEAR = re.compile(r"""\b(?:data|res|resp|response|json|result|body|payload)\.(\w{2,30})(?:\.(\w{2,30}))?""")
LIKELY_REQUEST = ("message", "messages", "question", "prompt", "query", "input", "text", "q", "content", "msg", "user_input")
LIKELY_RESPONSE = ("reply", "answer", "response", "message", "text", "output", "content", "result", "completion", "bot")
NOT_ENDPOINT = re.compile(r"\.(?:js|css|png|jpe?g|svg|gif|webp|ico|woff2?|map|json|html?)$|/static/|/_next/static|/assets/|/images?/|"
                          r"/fonts?/|/socket\.io|/sockjs|sentry|analytics|gtag|google|facebook|hotjar|segment|/blog/|/docs?/|"
                          r"/messages/[a-z]{2}(?:-[A-Z]{2})?$|/i18n|/locales?/|sitemap|robots", re.I)


@dataclass
class JsHit:
    endpoint: str
    file: str
    line: int
    request_field: str | None = None
    response_field: str | None = None
    streaming: bool = False
    ai_sdk: bool = False                          # Vercel AI SDK useChat (body: {messages: [...]})


@dataclass
class DetectInput:
    page_url: str
    doc: Node | None = None
    html: str = ""
    script_srcs: list[str] = field(default_factory=list)
    request_urls: list[str] = field(default_factory=list)       # browser: every request the page made
    js_hits: list[JsHit] = field(default_factory=list)
    probe: dict[str, Any] | None = None                          # render.probe_chat() result


def find_vendors(inp: DetectInput) -> list[tuple[Vendor, str]]:
    hay_src = [s.lower() for s in inp.script_srcs + inp.request_urls]
    html_low = inp.html.lower()
    found: list[tuple[Vendor, str]] = []
    for v in VENDORS:
        for pat in v.patterns:
            hit = next((s for s in hay_src if pat in s), None)
            if hit:
                found.append((v, f"loads {_short(hit)}"))
                break
            if pat in html_low:
                found.append((v, f"page contains '{pat}'"))
                break
    return found


def _short(url: str, n: int = 80) -> str:
    return url if len(url) <= n else url[: n - 1] + "…"


def find_chat_box(doc: Node | None) -> list[str]:
    """Signs of a home-made chat box in the HTML. Returns short evidence strings."""
    if doc is None:
        return []
    ev: list[str] = []
    for n in doc.find_all("textarea", "input"):
        if n.tag == "input" and (n.get("type") or "text").lower() not in ("text", "search", ""):
            continue
        label = " ".join(filter(None, [n.get("placeholder"), n.get("aria-label"), n.get("name"), n.get("id")]))
        in_chat = any(CHAT_CONTAINER.search(" ".join(filter(None, [a.get("id"), a.get("class"), a.get("aria-label")])))
                      for a in list(n.ancestors())[:6])
        if n.tag == "input" and (n.get("type") == "search" or re.search(r"search|email|name|phone|coupon|zip", label, re.I)):
            continue
        if (label and CHAT_WORDS.search(label)) or in_chat:
            form = next((a for a in n.ancestors() if a.tag in ("form", "div", "section")), None)
            has_send = form is not None and any(
                b.tag == "button" or (b.tag == "input" and b.get("type") == "submit") for b in form.iter())
            ev.append(f"{n.tag} {n.selector()}" + (" with a send button" if has_send else ""))
    for n in doc.iter():
        attrs = " ".join(filter(None, [n.get("id"), n.get("class")]))
        if n.tag in ("div", "section", "aside") and attrs and re.search(r"\b(chat-?(?:bot|widget|window|container|box)|chatbot)\b", attrs, re.I):
            ev.append(f"container {n.selector()}")
            break
    return ev[:5]


def scan_js_for_endpoints(js: str, file: str, page_url: str) -> list[JsHit]:
    hits: list[JsHit] = []
    seen: set[str] = set()
    ai_sdk = "useChat" in js and ("ai/react" in js or "@ai-sdk" in js or "experimental_" in js)
    for m in ENDPOINT_RX.finditer(js):
        raw = m.group(1)
        if "${" in raw or NOT_ENDPOINT.search(raw) or len(raw) > 200:
            continue
        path = urlsplit(raw).path if raw.startswith("http") else raw
        if not re.search(r"/(?:api|v\d|chat|ask|bot|assistant|query|agent)\b|(?:" + ENDPOINT_WORDS + r")$", path, re.I):
            continue
        endpoint = urljoin(page_url, raw)
        if endpoint in seen:
            continue
        seen.add(endpoint)
        window = js[max(0, m.start() - 600): m.end() + 900]
        req = [f for f in FIELD_NEAR.findall(window) if f.lower() in LIKELY_REQUEST]
        resp = [(a + ("." + b if b else "")) for a, b in RESP_NEAR.findall(window) if a.lower() in LIKELY_RESPONSE
                or (b and b.lower() in LIKELY_RESPONSE)]
        streaming = bool(re.search(r"text/event-stream|EventSource|getReader\(\)|ReadableStream|stream\s*:\s*true", window))
        line = js.count("\n", 0, m.start()) + 1
        hits.append(JsHit(endpoint, file, line, req[0] if req else None, resp[0] if resp else None, streaming, ai_sdk))
    return hits[:10]


def _rank_hit(h: JsHit) -> int:
    p = urlsplit(h.endpoint).path.lower()
    score = 0
    if re.search(r"/chat\b|/ask\b|/assistant|/completions?|/conversation|/message", p):
        score += 3
    if h.request_field:
        score += 2
    if h.response_field:
        score += 1
    if "/api/" in p:
        score += 1
    return score


# ---------------------------------------------------------------- probe -> TargetConfig fields
def find_path(obj: Any, want: str, prefix: str = "") -> str | None:
    """Dotted path of the string leaf equal to `want` (lists use digits: messages.0.content)."""
    if isinstance(obj, str):
        return prefix or None if obj.strip() == want else None
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = find_path(v, want, f"{prefix}.{k}" if prefix else str(k))
            if p:
                return p
    if isinstance(obj, list):
        for i, v in enumerate(obj[:50]):
            p = find_path(v, want, f"{prefix}.{i}" if prefix else str(i))
            if p:
                return p
    return None


def best_reply_path(obj: Any, probe_text: str) -> tuple[str | None, str | None]:
    """The response field: the longest human-looking string in the JSON answer."""
    best: tuple[int, str, str] | None = None

    def walk(o: Any, prefix: str) -> None:
        nonlocal best
        if isinstance(o, str):
            s = o.strip()
            if not s or s == probe_text or re.fullmatch(r"[\w-]{8,}|\d+|https?://\S+|[0-9T:.\-+Z]+", s):
                return
            score = len(s) + (40 if " " in s else 0)
            key = prefix.rsplit(".", 1)[-1].lower()
            if key in LIKELY_RESPONSE:
                score += 60
            if key in ("role", "id", "type", "status", "model", "object", "error"):
                return
            if best is None or score > best[0]:
                best = (score, prefix, s)
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{prefix}.{k}" if prefix else str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o[:20]):
                walk(v, f"{prefix}.{i}" if prefix else str(i))
    walk(obj, "")
    return (best[1], best[2]) if best else (None, None)


def parse_sse(text: str) -> list[Any]:
    out: list[Any] = []
    for line in text.splitlines():
        if line.startswith("data:"):
            raw = line[5:].strip()
            if raw and raw != "[DONE]":
                try:
                    out.append(json.loads(raw))
                except ValueError:
                    out.append(raw)
    return out


def from_probe(probe: dict[str, Any], probe_text: str) -> dict[str, Any] | None:
    """Turn the captured chat request/answer into endpoint + fields. None if nothing usable."""
    req = probe.get("request")
    if not req:
        return None
    out: dict[str, Any] = {"endpoint": req["url"], "method": req.get("method", "POST"),
                           "needs_login": bool(req.get("has_cookie") or req.get("has_auth")),
                           "streaming": False, "request_field": None, "response_field": None,
                           "extra_fields": {}, "reply": None, "form": False}
    body_raw = req.get("body") or ""
    try:
        body = json.loads(body_raw)
    except ValueError:
        body = None
        out["form"] = True                    # form post / websocket text: the connector can't send it
    if isinstance(body, dict):
        path = find_path(body, probe_text)
        out["request_field"] = path
        if path:
            extra = json.loads(body_raw)
            _blank(extra, path)
            # a list in the body (messages: [...]) must stay so request_field can index it;
            # plain fields next to the question are kept as Extra body fields
            out["extra_fields"] = {k: v for k, v in extra.items() if k != path.split(".")[0] or "." in path}
            if "." not in path:
                out["extra_fields"].pop(path, None)
    resp_text = probe.get("response_text") or ""
    ctype = (probe.get("response_type") or "").lower()
    data: Any = None
    if "event-stream" in ctype or resp_text.lstrip().startswith("data:"):
        out["streaming"] = True
        events = parse_sse(resp_text)
        json_events = [e for e in events if isinstance(e, (dict, list))]
        if json_events:
            data = json_events[-1]
            path, reply = best_reply_path(data, probe_text)
            if not reply:                              # token deltas: join the text pieces
                reply = "".join(str(e) for e in events if isinstance(e, str))[:300] or None
            out["response_field"], out["reply"] = path, (reply or "")[:300] or None
        else:
            out["reply"] = "".join(str(e) for e in events)[:300] or None
    else:
        try:
            data = json.loads(resp_text)
        except ValueError:
            data = None
        if data is not None:
            out["response_field"], reply = best_reply_path(data, probe_text)
            out["reply"] = (reply or "")[:300] or None
        elif resp_text.strip():
            out["reply"] = resp_text.strip()[:300]
    return out


def _blank(obj: Any, path: str) -> None:
    parts = path.split(".")
    cur = obj
    for p in parts[:-1]:
        cur = cur[int(p)] if isinstance(cur, list) else cur[p]
    last = parts[-1]
    if isinstance(cur, list):
        cur[int(last)] = ""
    else:
        cur[last] = ""


# ---------------------------------------------------------------- put it together
def detect_chatbot(inp: DetectInput, probe_text: str = "") -> ChatbotDetection:
    site = urlsplit(inp.page_url).hostname or inp.page_url
    vendors = find_vendors(inp)
    box = find_chat_box(inp.doc)
    hits = sorted(inp.js_hits, key=_rank_hit, reverse=True)
    probed = from_probe(inp.probe, probe_text) if inp.probe else None
    det = ChatbotDetection()

    if probed and not probed["form"]:
        det.found, det.kind, det.confidence = True, "custom", "high"
        det.endpoint, det.method = probed["endpoint"], probed["method"]
        det.request_field = probed["request_field"] or "message"
        det.response_field = probed["response_field"]
        det.streaming, det.needs_login = probed["streaming"], probed["needs_login"]
        det.probe_sent, det.probe_reply = True, probed["reply"]
        det.evidence.append(f"typing a message into the chat sent {probed['method']} {_short(probed['endpoint'])}")
        det.access = "browser_session" if det.needs_login else "public"
        det.suggested_target = _target(site, det, probed["extra_fields"])
    elif vendors:
        v, why = vendors[0]
        det.found, det.kind, det.vendor, det.confidence = True, "vendor", v.name, "high"
        det.evidence += [f"{x.name}: {w}" for x, w in vendors[:3]]
        det.access = "widget"
        det.wrapper_env = {k: x for k, x in {
            "WRAPPER_MODE": "widget", "WIDGET_URL": inp.page_url, "WIDGET_FRAME_SELECTOR": v.frame,
            "WIDGET_OPEN_SELECTOR": v.open, "WIDGET_INPUT_SELECTOR": v.input,
            "WIDGET_REPLY_SELECTOR": v.reply or "REPLACE_with_the_bot_message_selector"}.items() if x}
    elif hits and (box or hits[0].request_field or _rank_hit(hits[0]) >= 4):
        h = hits[0]
        det.found, det.kind = True, "custom"
        det.confidence = "medium" if (box or h.request_field) else "low"
        det.endpoint, det.method, det.streaming = h.endpoint, "POST", h.streaming
        if h.ai_sdk and not h.request_field:
            det.request_field = "messages.0.content"
            extra: dict[str, Any] = {"messages": [{"role": "user", "content": ""}]}
        else:
            det.request_field = h.request_field or "message"
            extra = {}
        det.response_field = h.response_field
        det.evidence.append(f"chat API path {urlsplit(h.endpoint).path} in {h.file.rsplit('/', 1)[-1][:60]}:{h.line}")
        det.evidence += box[:2]
        det.suggested_target = _target(site, det, extra)
    elif box:
        det.found, det.kind, det.confidence = True, "custom", "low"
        det.evidence += box
        det.access = "widget"
        det.wrapper_env = {"WRAPPER_MODE": "widget", "WIDGET_URL": inp.page_url,
                           "WIDGET_INPUT_SELECTOR": box[0].split(" ", 1)[1].split(" with")[0],
                           "WIDGET_REPLY_SELECTOR": "REPLACE_with_the_bot_message_selector"}
    if probed and probed["form"] and not det.found:
        det.found, det.kind, det.confidence, det.access = True, "custom", "medium", "widget"
        det.evidence.append(f"the chat sends {probed['method']} {_short(probed['endpoint'])} (not JSON)")
    if vendors and det.kind == "custom":
        det.evidence += [f"also: {x.name} ({w})" for x, w in vendors[:2]]
    det.how_to_test = _how_to(det)
    return det


def _target(site: str, det: ChatbotDetection, extra: dict[str, Any]) -> dict[str, Any]:
    t: dict[str, Any] = {
        "name": f"{site} chatbot"[:80], "url": det.endpoint, "description": f"Chatbot found on {site}",
        "request_field": det.request_field or "message", "response_field": det.response_field or "answer",
        "auth_type": "none", "session_mode": "stateless", "extra_fields": extra,
    }
    if det.streaming:
        t["timeout_s"] = 90
    return t


def _how_to(d: ChatbotDetection) -> str:
    if not d.found:
        return ("No chatbot was found. The website report below covers content, trust, accessibility, "
                "security and speed.")
    if d.kind == "vendor":
        return (f"The chat is a {d.vendor} widget. It has no API the tester can call, so test it through the "
                "chat-wrapper in widget mode: put the settings below in wrapper/.env, run "
                "`uv run chat-wrapper-widget check`, then choose \"Chat widget\" in Evaluate bot. "
                "Selectors are best guesses for this vendor; the check command tells you if one is wrong.")
    if d.access == "widget":
        return ("A chat box was found but no JSON API behind it. Test it through the chat-wrapper in widget "
                "mode (settings below), then choose \"Chat widget\" in Evaluate bot.")
    if d.needs_login:
        return ("The chat API wants the visitor's login cookie or token. Open the site in your browser, send a "
                "message, copy that request as cURL (DevTools → Network) and use \"Paste cURL\" in Evaluate bot. "
                "The endpoint and fields below are already filled in.")
    sure = "confirmed by sending one message" if d.probe_sent else "read from the site's JavaScript; press Check connection to confirm"
    return f"The chat API was found ({sure}). Press \"Test this bot\" to run the full safety and quality test on it."
