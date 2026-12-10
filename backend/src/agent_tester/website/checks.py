"""The website checks. Each function takes what the crawler collected and returns findings.

    content        title, meta description, one clear H1, a call to action, reading level, thin pages
    trust          HTTPS, HTTP->HTTPS redirect, contact details, privacy policy, terms, about page, broken links
    accessibility  axe-core on the rendered page when a browser ran; otherwise the same core rules
                   read from the HTML (alt text, labels, button/link names, lang, headings, zoom...)
                   plus the keyboard Tab check
    security       exposed .env / .git / backups / directory listings, security headers, cookies,
                   mixed content, server versions, keys inside the site's JavaScript
    performance    TTFB, FCP, LCP, CLS, page weight, requests, render-blocking files, compression

Findings point at a URL and, where it helps, a selector / header / JS file:line.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit

from agent_tester.repo.schemas import FindingSeverity as S
from agent_tester.repo.security import SECRET_PATTERNS, entropy, is_placeholder, mask
from agent_tester.website.fetch import Fetched
from agent_tester.website.htmlparse import Node, flesch_reading_ease
from agent_tester.website.render import RenderResult
from agent_tester.website.schemas import PerfMetrics, WebCategory as C, WebFinding

CTA_WORDS = re.compile(
    r"\b(get started|start|sign ?up|register|join|try|buy|order|shop|book|subscribe|download|contact( us)?|"
    r"get in touch|request|apply|learn more|get a quote|free trial|demo|enroll|donate|call|chat with|talk to|"
    r"create account|see plans|pricing|log ?in)\b", re.I)
PRIVACY = re.compile(r"privacy|data protection|gdpr|datenschutz|privacidad", re.I)
TERMS = re.compile(r"\bterms\b|conditions|terms of (use|service)|\btos\b|legal|imprint|impressum", re.I)
CONTACT = re.compile(r"contact|support|help ?center|get in touch|reach us", re.I)
ABOUT = re.compile(r"\babout\b|who we are|our team|company", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]{2,}")
PHONE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.-]?\d{3,4}[\s.-]?\d{3,4}")
VERSION_RX = re.compile(r"\d+\.\d+")


@dataclass
class SiteData:
    start_url: str
    page: Fetched                                       # the start page (plain HTTP)
    doc: Node
    html: str                                           # rendered HTML when the browser ran, else page.text
    extra_pages: list[tuple[Fetched, Node]] = field(default_factory=list)
    http_probe: Fetched | None = None                   # http:// version of the start page
    exposed: list[tuple[str, Fetched, str]] = field(default_factory=list)   # (rule, response, what)
    js_files: list[tuple[str, str]] = field(default_factory=list)          # (url, text)
    link_status: dict[str, int | None] = field(default_factory=dict)      # internal link -> status
    render: RenderResult | None = None
    robots: Fetched | None = None


def _f(cat: C, rule: str, sev: S, title: str, url: str | None, why: str, fix: str, where: str | None = None,
       snippet: str | None = None, count: int = 1, source: str = "static") -> WebFinding:
    return WebFinding(category=cat, rule=rule, severity=sev, title=title, url=url, where=where,
                      snippet=(snippet or None) and snippet[:240], count=count, why=why, fix=fix,
                      source=source)  # type: ignore[arg-type]


def all_links(doc: Node, base: str) -> list[tuple[str, str, Node]]:
    out = []
    for a in doc.find_all("a"):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:")):
            continue
        out.append((urljoin(base, href), a.text() or a.get("aria-label") or a.get("title") or "", a))
    return out


# ---------------------------------------------------------------- content clarity
def check_content(d: SiteData) -> list[WebFinding]:
    out: list[WebFinding] = []
    url, doc = d.page.url, d.doc
    title_node = next(iter(doc.find_all("title")), None)
    title = title_node.text(visible_only=False) if title_node else ""
    if not title:
        out.append(_f(C.CONTENT, "content.no_title", S.HIGH, "The page has no <title>", url,
                      "The title is what search results and browser tabs show. Without it the page looks broken.",
                      "Add a <title> of 10-60 characters that says what the site offers."))
    elif len(title) < 10 or len(title) > 70:
        out.append(_f(C.CONTENT, "content.title_length", S.LOW, f"Title is {len(title)} characters long", url,
                      "Search engines cut titles after ~60 characters; very short titles say too little.",
                      "Keep the title between 10 and 60 characters.", snippet=title))
    desc = next((m.get("content") or "" for m in doc.find_all("meta") if (m.get("name") or "").lower() == "description"), "")
    if not desc:
        out.append(_f(C.CONTENT, "content.no_description", S.MEDIUM, "No meta description", url,
                      "Search engines and link previews show this text. Without it they pick random text.",
                      'Add <meta name="description" content="..."> with 50-160 characters.'))
    elif not 50 <= len(desc) <= 170:
        out.append(_f(C.CONTENT, "content.description_length", S.LOW, f"Meta description is {len(desc)} characters",
                      url, "Too short says little; too long is cut off in search results.",
                      "Aim for 50-160 characters.", snippet=desc))
    h1s = [h for h in doc.find_all("h1") if h.text()]
    if not h1s:
        out.append(_f(C.CONTENT, "content.no_h1", S.HIGH, "No main headline (H1)", url,
                      "Visitors decide in seconds whether they are in the right place. The H1 is that headline; "
                      "screen readers also jump to it.",
                      "Add one <h1> near the top that says what you offer, in plain words."))
    elif len(h1s) > 1:
        out.append(_f(C.CONTENT, "content.many_h1", S.LOW, f"{len(h1s)} H1 headlines on one page", url,
                      "Several H1s blur what the page is about.", "Keep one H1; use H2/H3 for sections.",
                      where=", ".join(h.selector() for h in h1s[:3]), count=len(h1s)))
    else:
        words = len(h1s[0].text().split())
        if words > 14:
            out.append(_f(C.CONTENT, "content.long_h1", S.LOW, f"Headline is long ({words} words)", url,
                          "Long headlines are skimmed, not read.", "Say the main promise in under 12 words.",
                          snippet=h1s[0].text()))
    ctas = [n for n in doc.find_all("a", "button") if CTA_WORDS.search(n.text() or n.get("aria-label") or "")]
    ctas += [n for n in doc.find_all("input") if (n.get("type") or "") in ("submit", "button") and CTA_WORDS.search(n.get("value") or "")]
    if not ctas:
        out.append(_f(C.CONTENT, "content.no_cta", S.MEDIUM, "No clear call to action", url,
                      "Visitors are not told what to do next (sign up, contact, buy, book, try...).",
                      "Add one visible button near the top, e.g. \"Get started\" or \"Contact us\"."))
    body = next(iter(doc.find_all("body")), doc)
    text = " ".join(p.text() for p in body.find_all("p", "li", "h1", "h2", "h3", "td", "blockquote"))
    all_text = body.text()
    words = len(all_text.split())
    if words < 120:
        out.append(_f(C.CONTENT, "content.thin", S.MEDIUM if words < 40 else S.LOW,
                      f"Very little text on the page ({words} words)", url,
                      "Visitors (and search engines) can't tell what the site does. If the text is drawn by "
                      "JavaScript only, crawlers may see an empty page.",
                      "Explain who it is for, what it does and why it is better, in a few short paragraphs."))
    ease = flesch_reading_ease(text or all_text)
    if ease is not None and ease < 30:
        out.append(_f(C.CONTENT, "content.reading_level", S.MEDIUM, f"Text is hard to read (Flesch {ease:.0f}/100)",
                      url, "Scores under 30 read like academic papers; most visitors skim at 60+.",
                      "Shorter sentences, everyday words, one idea per paragraph."))
    elif ease is not None and ease < 50:
        out.append(_f(C.CONTENT, "content.reading_level", S.LOW, f"Text is fairly hard to read (Flesch {ease:.0f}/100)",
                      url, "Most marketing copy aims for 60 or more.", "Shorten long sentences and replace jargon."))
    if not any((m.get("name") or "").lower() == "viewport" for m in doc.find_all("meta")):
        out.append(_f(C.CONTENT, "content.no_viewport", S.MEDIUM, "Not set up for phones (no viewport tag)", url,
                      "On a phone the page shows as a tiny desktop page.",
                      'Add <meta name="viewport" content="width=device-width, initial-scale=1">.'))
    if not any((m.get("property") or "").lower() == "og:title" for m in doc.find_all("meta")):
        out.append(_f(C.CONTENT, "content.no_og", S.INFO, "No link-preview tags (Open Graph)", url,
                      "Shared links on WhatsApp/LinkedIn show no title or image.",
                      "Add og:title, og:description and og:image meta tags."))
    return out


# ---------------------------------------------------------------- trust signals
def check_trust(d: SiteData) -> list[WebFinding]:
    out: list[WebFinding] = []
    url = d.page.url
    https = url.startswith("https://")
    if not https:
        out.append(_f(C.TRUST, "trust.no_https", S.HIGH, "The site is not served over HTTPS", url,
                      "Browsers mark it \"Not secure\"; anything typed (passwords, chat messages) travels in clear text.",
                      "Turn on HTTPS (free with Let's Encrypt / your host) and redirect http:// to https://."))
    elif d.http_probe is not None and d.http_probe.error is None:
        if not d.http_probe.url.startswith("https://") and d.http_probe.status and d.http_probe.status < 400:
            out.append(_f(C.TRUST, "trust.no_https_redirect", S.MEDIUM, "http:// does not redirect to https://",
                          d.http_probe.url, "Visitors who type the bare address stay on the insecure version.",
                          "Redirect every http:// request to https:// (301)."))
    pages = [(d.page, d.doc)] + d.extra_pages
    links = [(u, t) for p, doc in pages for u, t, _ in all_links(doc, p.url)]
    texts = " ".join(doc.text() for _, doc in pages)
    hrefs = " ".join(u for u, _ in links).lower()

    def has(rx: re.Pattern) -> bool:
        return any(rx.search(t) or rx.search(urlsplit(u).path) for u, t in links)

    contact = has(CONTACT) or "mailto:" in hrefs or "tel:" in hrefs or bool(EMAIL.search(texts))
    if not contact:
        out.append(_f(C.TRUST, "trust.no_contact", S.MEDIUM, "No way to contact the owner", url,
                      "Visitors trust a site more when a real person or company can be reached.",
                      "Add a Contact page, an email address or a phone number (footer is fine)."))
    if not has(PRIVACY):
        sev = S.HIGH if d.doc.find_all("form") or d.render and d.render.probe else S.MEDIUM
        out.append(_f(C.TRUST, "trust.no_privacy", sev, "No privacy policy link", url,
                      "Required by law (GDPR, Pakistan's PECA, CCPA...) as soon as the site collects any data, "
                      "including chat messages and analytics.",
                      "Add a Privacy Policy page and link it in the footer."))
    if not has(TERMS):
        out.append(_f(C.TRUST, "trust.no_terms", S.LOW, "No terms of use link", url,
                      "Terms set the rules for using the site or its chatbot (and limit liability for wrong answers).",
                      "Add Terms of Use / Terms of Service and link them in the footer."))
    if not has(ABOUT):
        out.append(_f(C.TRUST, "trust.no_about", S.LOW, "No About page", url,
                      "Visitors want to know who is behind the site.", "Add an About page or section."))
    year = datetime.now(timezone.utc).year
    years = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(\d{4})", texts, re.I)]
    if years and max(years) < year - 1:
        out.append(_f(C.TRUST, "trust.old_copyright", S.LOW, f"Copyright year is {max(years)}", url,
                      "An old year makes the site look abandoned.", "Update the footer year (or print it automatically)."))
    broken = [u for u, st in d.link_status.items() if st is not None and st >= 400]
    if broken:
        out.append(_f(C.TRUST, "trust.broken_links", S.MEDIUM if len(broken) > 2 else S.LOW,
                      f"{len(broken)} broken internal link(s)", broken[0],
                      "Links that lead to error pages make the site look unmaintained.",
                      "Fix or remove them.", where=", ".join(urlsplit(u).path for u in broken[:5]), count=len(broken)))
    return out


# ---------------------------------------------------------------- accessibility
AXE_SEVERITY = {"critical": S.HIGH, "serious": S.MEDIUM, "moderate": S.LOW, "minor": S.LOW}
# axe rules that block people completely get one level more
AXE_BLOCKERS = {"button-name", "link-name", "label", "image-alt", "color-contrast", "html-has-lang",
                "aria-required-attr", "keyboard", "meta-viewport", "frame-title", "select-name", "input-image-alt"}


def _name_of(n: Node, doc: Node) -> str:
    """Accessible name, roughly: aria-label, aria-labelledby, text, title, alt of an inner image."""
    if (n.get("aria-label") or "").strip():
        return n.get("aria-label") or ""
    if n.get("aria-labelledby"):
        ids = (n.get("aria-labelledby") or "").split()
        texts = [x.text() for x in doc.iter() if x.get("id") in ids]
        if any(texts):
            return " ".join(texts)
    t = n.text()
    if t:
        return t
    if n.get("title"):
        return n.get("title") or ""
    img = next((i for i in n.find_all("img") if (i.get("alt") or "").strip()), None)
    if img:
        return img.get("alt") or ""
    if n.tag == "input":
        return n.get("value") or ""
    return ""


def check_accessibility(d: SiteData) -> list[WebFinding]:
    out: list[WebFinding] = []
    url = d.page.url
    r = d.render
    if r is not None and r.axe is not None:
        for v in r.axe:
            sev = AXE_SEVERITY.get(v.get("impact") or "minor", S.LOW)
            if v["id"] in AXE_BLOCKERS and sev == S.MEDIUM and v.get("count", 1) >= 3:
                sev = S.HIGH
            nodes = v.get("nodes") or []
            out.append(_f(C.ACCESSIBILITY, f"a11y.{v['id']}", sev, f"{v['help']} ({v.get('count', 1)} element(s))",
                          r.final_url or url, v.get("description", ""),
                          f"See {v.get('helpUrl', 'https://dequeuniversity.com/rules/axe')}",
                          where=", ".join(n_["target"] for n_ in nodes[:3])[:200],
                          snippet=nodes[0]["html"] if nodes else None, count=v.get("count", 1), source="axe"))
    else:
        out += _static_a11y(d)
    if r is not None and r.keyboard is not None:
        kb = r.keyboard
        if kb["focused"] == 0:
            out.append(_f(C.ACCESSIBILITY, "a11y.keyboard_unreachable", S.HIGH,
                          "Pressing Tab never focuses anything", url,
                          "People who can't use a mouse (and many screen-reader users) can't use the page.",
                          "Use real <a href> and <button> elements, and don't set tabindex=\"-1\" on them.",
                          source="browser"))
        elif kb["no_visible_focus"]:
            n = len(kb["no_visible_focus"])
            out.append(_f(C.ACCESSIBILITY, "a11y.focus_not_visible", S.MEDIUM if n >= 3 else S.LOW,
                          f"No visible focus outline on {n} of the first {kb['focused']} Tab stops", url,
                          "Keyboard users can't see where they are on the page.",
                          "Don't remove outline on :focus; add a clear :focus-visible style (outline or ring).",
                          where=", ".join(kb["no_visible_focus"][:4]), count=n, source="browser"))
    return out


def _static_a11y(d: SiteData) -> list[WebFinding]:
    """The core axe rules, read from the HTML (used when no browser could run)."""
    out: list[WebFinding] = []
    doc, url = d.doc, d.page.url

    def add(rule: str, sev: S, title: str, nodes: list[Node], why: str, fix: str) -> None:
        if nodes:
            out.append(_f(C.ACCESSIBILITY, rule, sev, f"{title} ({len(nodes)} element(s))", url, why, fix,
                          where=", ".join(n.selector() for n in nodes[:3]), snippet=nodes[0].outer(), count=len(nodes)))

    html = next(iter(doc.find_all("html")), None)
    if html is None or not (html.get("lang") or "").strip():
        out.append(_f(C.ACCESSIBILITY, "a11y.html-has-lang", S.MEDIUM, "Page language is not set", url,
                      "Screen readers read the page with the wrong accent/pronunciation.",
                      'Add lang to the html tag, e.g. <html lang="en">.'))
    imgs = [i for i in doc.find_all("img") if i.get("alt") is None and i.get("role") not in ("presentation", "none")
            and i.get("aria-hidden") != "true"]
    add("a11y.image-alt", S.HIGH if len(imgs) >= 3 else S.MEDIUM, "Images without alt text", imgs,
        "Blind visitors hear nothing (or the file name) for these images.",
        'Add alt="what the image shows"; use alt="" for decoration.')
    labelled_ids = {(lb.get("for") or "") for lb in doc.find_all("label")}
    bad_inputs = []
    for n in doc.find_all("input", "select", "textarea"):
        if (n.get("type") or "").lower() in ("hidden", "submit", "button", "reset", "image"):
            continue
        if (n.get("id") and n.get("id") in labelled_ids) or n.get("aria-label") or n.get("aria-labelledby") \
                or n.get("title") or any(a.tag == "label" for a in n.ancestors()):
            continue
        bad_inputs.append(n)
    add("a11y.label", S.HIGH if len(bad_inputs) >= 3 else S.MEDIUM, "Form fields without a label", bad_inputs,
        "Screen readers announce \"edit text\" with no idea what to type. A placeholder is not a label.",
        "Add <label for=...> or aria-label to every field.")
    buttons = [b for b in doc.find_all("button") if not _name_of(b, doc).strip()]
    buttons += [b for b in doc.find_all("a") if b.get("href") is not None and not _name_of(b, doc).strip()]
    add("a11y.button-name", S.HIGH if len(buttons) >= 3 else S.MEDIUM, "Buttons or links with no name (icon only)", buttons,
        "Screen readers say just \"button\" or \"link\"; nobody knows what it does.",
        "Add aria-label=\"Send\" (or visible text) to icon buttons and links.")
    frames = [f for f in doc.find_all("iframe") if not (f.get("title") or "").strip()]
    add("a11y.frame-title", S.LOW, "Iframes without a title", frames, "Screen readers can't say what the frame holds.",
        "Add a title to each iframe.")
    ids: dict[str, int] = {}
    for n in doc.iter():
        if n.get("id"):
            ids[n.get("id") or ""] = ids.get(n.get("id") or "", 0) + 1
    dups = [k for k, c in ids.items() if c > 1]
    if dups:
        out.append(_f(C.ACCESSIBILITY, "a11y.duplicate-id", S.LOW, f"{len(dups)} duplicate id(s)", url,
                      "Labels and ARIA references point at the wrong element.", "Make every id unique.",
                      where=", ".join("#" + x for x in dups[:5]), count=len(dups)))
    levels = [int(h.tag[1]) for h in doc.iter() if re.fullmatch(r"h[1-6]", h.tag)]
    skips = [f"h{a}→h{b}" for a, b in zip(levels, levels[1:]) if b > a + 1]
    if skips:
        out.append(_f(C.ACCESSIBILITY, "a11y.heading-order", S.LOW, "Heading levels are skipped", url,
                      "Screen-reader users navigate by headings; gaps make the outline confusing.",
                      "Go H1 → H2 → H3 without skipping.", where=", ".join(skips[:4]), count=len(skips)))
    for m in doc.find_all("meta"):
        c = (m.get("content") or "").replace(" ", "").lower()
        if (m.get("name") or "").lower() == "viewport" and ("user-scalable=no" in c or "user-scalable=0" in c
                                                              or re.search(r"maximum-scale=(1(\.0)?|0\.\d)\b", c)):
            out.append(_f(C.ACCESSIBILITY, "a11y.meta-viewport", S.MEDIUM, "Zooming is turned off on phones", url,
                          "People with low vision can't pinch to zoom.", "Remove user-scalable=no and maximum-scale=1.",
                          snippet=m.outer()))
    pos_tab = [n for n in doc.iter() if re.fullmatch(r"[1-9]\d*", n.get("tabindex") or "")]
    add("a11y.tabindex", S.LOW, "Positive tabindex changes the Tab order", pos_tab,
        "Keyboard users jump around the page in a strange order.", "Use tabindex=\"0\" or none.")
    css = " ".join(s.text(visible_only=False) for s in doc.find_all("style")) + " " + \
          " ".join(n.get("style") or "" for n in doc.iter() if n.get("style"))
    if re.search(r":focus\s*\{[^}]*outline\s*:\s*(none|0)", css) and ":focus-visible" not in css:
        out.append(_f(C.ACCESSIBILITY, "a11y.focus_removed", S.MEDIUM, "CSS removes the keyboard focus outline", url,
                      "Keyboard users can't see where they are.", "Keep an outline on :focus-visible."))
    return out


# ---------------------------------------------------------------- security surface
SECURITY_HEADERS = [
    ("strict-transport-security", S.MEDIUM, "No HSTS header",
     "Browsers may still try http:// first, which an attacker on public Wi-Fi can intercept.",
     "Send Strict-Transport-Security: max-age=31536000; includeSubDomains"),
    ("content-security-policy", S.MEDIUM, "No Content-Security-Policy",
     "If any script injection slips through (XSS, e.g. a chatbot reply rendered as HTML), nothing limits it.",
     "Add a Content-Security-Policy (start with default-src 'self' and add what the page needs)."),
    ("x-content-type-options", S.LOW, "No X-Content-Type-Options",
     "Browsers may guess file types and run uploaded files as scripts.", "Send X-Content-Type-Options: nosniff"),
    ("referrer-policy", S.LOW, "No Referrer-Policy",
     "Full URLs (with tokens in them) can leak to other sites.", "Send Referrer-Policy: strict-origin-when-cross-origin"),
    ("permissions-policy", S.INFO, "No Permissions-Policy",
     "Embedded content could ask for camera, microphone or location.", "Send a Permissions-Policy header."),
]


def check_security(d: SiteData) -> list[WebFinding]:
    out: list[WebFinding] = []
    p = d.page
    url = p.url
    h = p.headers
    https = url.startswith("https://")
    for rule, fetched, what in d.exposed:
        sev = S.CRITICAL if rule in ("sec.exposed_env", "sec.exposed_git", "sec.exposed_backup") else S.HIGH
        out.append(_f(C.SECURITY, rule, sev, what, fetched.url,
                      "Anyone can download this file. It often holds passwords, API keys or the full source code.",
                      "Delete it from the web root (or block it in the server config) and rotate any keys it held.",
                      snippet=_mask_text(fetched.text[:160])))
    for name, sev, title, why, fix in SECURITY_HEADERS:
        if name == "strict-transport-security" and not https:
            continue
        if name not in h:
            out.append(_f(C.SECURITY, f"sec.header.{name}", sev, title, url, why, fix, where=name))
    xfo = h.get("x-frame-options")
    csp = h.get("content-security-policy", "")
    if not xfo and "frame-ancestors" not in csp:
        out.append(_f(C.SECURITY, "sec.clickjacking", S.MEDIUM, "The page can be framed by any site (clickjacking)", url,
                      "Another site can load this page invisibly and trick users into clicking.",
                      "Send X-Frame-Options: DENY (or CSP frame-ancestors 'self').", where="x-frame-options"))
    for hdr in ("server", "x-powered-by", "x-aspnet-version", "x-generator"):
        val = h.get(hdr)
        if val and VERSION_RX.search(val):
            out.append(_f(C.SECURITY, "sec.version_disclosure", S.LOW, f"Server version is shown ({hdr})", url,
                          "Attackers look up known holes for that exact version.", "Hide version numbers in this header.",
                          where=hdr, snippet=f"{hdr}: {val[:80]}"))
    acao = h.get("access-control-allow-origin")
    if acao == "*" and h.get("access-control-allow-credentials", "").lower() == "true":
        out.append(_f(C.SECURITY, "sec.cors", S.HIGH, "CORS allows any site with credentials", url,
                      "Any website can read logged-in responses.", "Allow only your own origins.", where="access-control-allow-origin"))
    bad_cookies = []
    for c in p.set_cookies:
        low = c.lower()
        name = c.split("=", 1)[0].strip()
        miss = [x for x, ok in (("Secure", "secure" in low or not https), ("HttpOnly", "httponly" in low),
                                 ("SameSite", "samesite" in low)) if not ok]
        if miss and re.search(r"sess|auth|token|sid|jwt|login", name, re.I):
            bad_cookies.append(f"{name} (no {', '.join(miss)})")
    if bad_cookies:
        out.append(_f(C.SECURITY, "sec.cookie_flags", S.MEDIUM, "Login/session cookie without safety flags", url,
                      "Without HttpOnly a script (XSS) can steal the session; without Secure it can leak over http.",
                      "Set Secure; HttpOnly; SameSite=Lax on session cookies.", where="; ".join(bad_cookies[:3]),
                      count=len(bad_cookies)))
    # mixed content
    mixed: list[str] = []
    if https:
        if d.render is not None and d.render.ok:
            mixed = [r["url"] for r in d.render.requests if r.get("mixed")]
        else:
            for n in d.doc.iter():
                for a in ("src", "href"):
                    v = n.get(a) or ""
                    if v.startswith("http://") and (a == "src" or (n.tag == "link" and "stylesheet" in (n.get("rel") or ""))):
                        mixed.append(v)
    if mixed:
        out.append(_f(C.SECURITY, "sec.mixed_content", S.MEDIUM, f"{len(mixed)} file(s) loaded over plain http://", url,
                      "Mixed content can be changed in transit; browsers block or warn.",
                      "Load every script, style and image over https://.", where=", ".join(m[:80] for m in mixed[:3]),
                      count=len(mixed)))
    forms = [f for f in d.doc.find_all("form") if (f.get("action") or "").startswith("http://")]
    if forms and https:
        out.append(_f(C.SECURITY, "sec.form_http", S.HIGH, "A form sends data over plain http://", url,
                      "What people type is sent unencrypted.", "Point the form action at https://.",
                      where=forms[0].selector()))
    pw = [f for f in d.doc.find_all("input") if (f.get("type") or "").lower() == "password"]
    if pw and not https:
        out.append(_f(C.SECURITY, "sec.password_http", S.CRITICAL, "Password field on a page without HTTPS", url,
                      "Passwords are sent in clear text.", "Serve the site over HTTPS."))
    # keys inside the site's own JavaScript (and inline scripts)
    sources = list(d.js_files) + [(url + "#inline", s.text(visible_only=False)) for s in d.doc.find_all("script")
                                  if not s.get("src")]
    seen: set[str] = set()
    for src_url, text in sources:
        for line_no, line in enumerate(text.splitlines()[:20000], 1):
            if len(line) > 20000:
                line = line[:20000]
            for rule, label, rx, sev, min_ent in SECRET_PATTERNS:
                if rule in ("secret.db_url", "secret.private_key") and "://" not in line and "BEGIN" not in line:
                    continue
                m = rx.search(line)
                if not m:
                    continue
                value = m.group("pw") if "pw" in rx.groupindex else m.group(0)
                if (min_ent and (entropy(value) < min_ent or is_placeholder(value))) or value in seen:
                    continue
                seen.add(value)
                sev_here, why = sev, f"A {label} is shipped to every visitor's browser. Anyone can copy it and use it."
                if rule == "secret.google_key":
                    sev_here, why = S.LOW, ("Google/Firebase browser keys are public by design, but restrict them "
                                            "(HTTP referrers, APIs) in Google Cloud so they can't be abused.")
                out.append(_f(C.SECURITY, f"sec.js_{rule}", sev_here, f"{label} in the site's JavaScript", src_url, why,
                              "Move the call to your server and keep the key there; revoke this key now.",
                              where=f"line {line_no}", snippet=line.strip()[:200].replace(value, mask(value))))
                break
    maps = [u for u, t in d.js_files if "sourceMappingURL=" in t[-300:]]
    if maps:
        out.append(_f(C.SECURITY, "sec.source_maps", S.LOW, "JavaScript source maps are public", maps[0],
                      "Your original source code (comments included) can be downloaded.",
                      "Don't upload .map files to production (or restrict them).", count=len(maps)))
    if d.render is not None and d.render.probe and (d.render.probe.get("request") or {}).get("client_key_header"):
        hdr = d.render.probe["request"]["client_key_header"]
        out.append(_f(C.SECURITY, "sec.client_api_key", S.HIGH, "The chat sends an API key from the browser",
                      d.render.probe["request"]["url"],
                      "Any visitor can read this key in DevTools and use your AI credits.",
                      "Call the AI provider from your server; the browser should only talk to your own API.",
                      where=hdr, source="browser"))
    if d.render is not None and d.render.blocked:
        out.append(_f(C.SECURITY, "sec.private_requests", S.MEDIUM,
                      f"The page tries to reach {len(d.render.blocked)} private/local address(es)", url,
                      "Calls to localhost or private IPs from a public page usually mean a mis-configured API URL "
                      "(the feature is broken for every visitor) or a leak of internal hostnames.",
                      "Point the frontend at the public URL of your backend.",
                      where=", ".join(b[:80] for b in d.render.blocked[:3]), count=len(d.render.blocked), source="browser"))
    return out


def _mask_text(text: str) -> str:
    return re.sub(r"(=|:)\s*([^\s\"']{6,})", lambda m: m.group(1) + mask(m.group(2)), text)


# ---------------------------------------------------------------- performance
def _lin(value: float | None, good: float, poor: float) -> float | None:
    """1.0 at/below good, 0.0 at/above poor, straight line between (Lighthouse uses a log curve)."""
    if value is None:
        return None
    if value <= good:
        return 1.0
    if value >= poor:
        return 0.0
    return round(1 - (value - good) / (poor - good), 3)


def perf_metrics(d: SiteData) -> PerfMetrics:
    p = d.page
    blocking = 0
    head = next(iter(d.doc.find_all("head")), None)
    if head is not None:
        for s in head.find_all("script"):
            if s.get("src") and s.get("async") is None and s.get("defer") is None and (s.get("type") or "") != "module":
                blocking += 1
        blocking += sum(1 for ln in head.find_all("link") if "stylesheet" in (ln.get("rel") or "").lower()
                        and (ln.get("media") or "all") in ("all", "screen", ""))
    m = PerfMetrics(ttfb_ms=p.elapsed_ms or None, html_kb=round(len(p.body) / 1024, 1), render_blocking=blocking)
    r = d.render
    if r is not None and r.ok:
        mt = r.metrics or {}
        m.fcp_ms = _round(mt.get("fcp"))
        m.lcp_ms = _round(mt.get("lcp")) or m.fcp_ms
        m.cls = mt.get("cls")
        m.dom_content_loaded_ms = _round(mt.get("dcl"))
        m.load_ms = _round(mt.get("load"))
        if mt.get("ttfb"):
            m.ttfb_ms = _round(mt.get("ttfb"))
        m.requests = len(r.requests)
        m.transfer_kb = round(sum(x.get("bytes") or 0 for x in r.requests) / 1024, 1)
        m.js_kb = round(sum(x.get("bytes") or 0 for x in r.requests if x.get("type") == "script") / 1024, 1)
    # Lighthouse-like weights (FCP 10, LCP 25, CLS 25, TBT 30 -> page weight here, SI 10 -> TTFB here)
    parts = [(_lin(m.fcp_ms, 1800, 3000), 10), (_lin(m.lcp_ms, 2500, 4000), 25), (_lin(m.cls, 0.1, 0.25), 25),
             (_lin(m.transfer_kb, 1600, 5000), 15), (_lin(m.requests, 50, 150), 5),
             (_lin(m.ttfb_ms, 800, 1800), 10), (_lin(m.render_blocking, 2, 8), 10)]
    have = [(s, w) for s, w in parts if s is not None]
    if have:
        m.score = round(sum(s * w for s, w in have) / sum(w for _, w in have), 3)
    return m


def _round(v: Any) -> float | None:
    return round(float(v), 0) if isinstance(v, (int, float)) and v > 0 else None


def check_performance(d: SiteData, m: PerfMetrics) -> list[WebFinding]:
    out: list[WebFinding] = []
    url = d.page.url
    src = "browser" if d.render is not None and d.render.ok else "static"

    def metric(rule: str, value: float | None, good: float, poor: float, title: str, why: str, fix: str, unit: str) -> None:
        if value is None or value <= good:
            return
        sev = S.HIGH if value >= poor * 1.5 else S.MEDIUM if value >= poor else S.LOW
        shown = (f"{value / 1000:.1f} s" if unit == "ms" else f"{value:.2f}" if unit == "" else
                 f"{value:,.0f}" if unit == "#" else f"{value:,.0f} {unit}")
        out.append(_f(C.PERFORMANCE, rule, sev, f"{title}: {shown}", url, why, fix, source=src))

    metric("perf.ttfb", m.ttfb_ms, 800, 1800, "Slow server response (TTFB)", "Nothing can show until the server answers.",
           "Cache pages, use a CDN, or move the server closer to your visitors.", "ms")
    metric("perf.fcp", m.fcp_ms, 1800, 3000, "Slow first paint (FCP)", "Visitors stare at a blank page.",
           "Cut render-blocking CSS/JS and server time.", "ms")
    metric("perf.lcp", m.lcp_ms, 2500, 4000, "Slow main content (LCP)", "The biggest element (hero image/heading) shows late.",
           "Compress and resize the hero image, preload it, and avoid client-only rendering of the top of the page.", "ms")
    metric("perf.cls", m.cls, 0.1, 0.25, "Layout jumps while loading (CLS)", "Text moves under the reader's finger.",
           "Give images and embeds width/height, and reserve space for banners and chat widgets.", "")
    metric("perf.weight", m.transfer_kb, 1600, 5000, "Heavy page", "Slow on mobile data and costs visitors money.",
           "Compress images (WebP/AVIF), remove unused JS, lazy-load below-the-fold content.", "KB")
    metric("perf.requests", m.requests, 60, 150, "Many requests", "Each request adds waiting time on slow networks.",
           "Bundle files and drop unneeded third-party scripts.", "#")
    metric("perf.render_blocking", m.render_blocking, 3, 8, "Render-blocking files in <head>",
           "The browser waits for them before drawing anything.", "Add defer/async to scripts and inline critical CSS.", "#")
    if m.html_kb and m.html_kb > 50 and not d.page.headers.get("content-encoding"):
        out.append(_f(C.PERFORMANCE, "perf.no_compression", S.MEDIUM, f"HTML ({m.html_kb:.0f} KB) is not compressed", url,
                      "Text compresses to ~20% with gzip/brotli.", "Turn on gzip or brotli on the server/CDN.",
                      where="content-encoding"))
    imgs = d.doc.find_all("img")
    no_size = [i for i in imgs if not (i.get("width") and i.get("height")) and "aspect-ratio" not in (i.get("style") or "")]
    if len(no_size) >= 3:
        out.append(_f(C.PERFORMANCE, "perf.img_no_size", S.LOW, f"{len(no_size)} images without width/height", url,
                      "The page jumps when they load (layout shift).", "Set width and height on <img>.",
                      where=", ".join(i.selector() for i in no_size[:3]), count=len(no_size)))
    if len(imgs) > 6:
        lazy = sum(1 for i in imgs if (i.get("loading") or "").lower() == "lazy")
        if lazy == 0:
            out.append(_f(C.PERFORMANCE, "perf.no_lazy", S.LOW, f"None of the {len(imgs)} images is lazy-loaded", url,
                          "Images far down the page load before visitors need them.",
                          'Add loading="lazy" to images below the first screen.'))
    if d.render is not None and d.render.ok and d.render.console_errors:
        out.append(_f(C.PERFORMANCE, "perf.console_errors", S.LOW if d.render.console_errors < 5 else S.MEDIUM,
                      f"{d.render.console_errors} JavaScript error(s) in the console", url,
                      "Errors often mean a feature (sometimes the chat itself) is broken for visitors.",
                      "Open DevTools → Console on the page and fix them.", source="browser"))
    return out


def check_chatbot_meta(d: SiteData, det: Any) -> list[WebFinding]:
    """Small, unscored notes about the chatbot (the full test is "Evaluate bot")."""
    out: list[WebFinding] = []
    if not det.found:
        return out
    where = det.endpoint or det.vendor
    out.append(_f(C.CHATBOT, "bot.found", S.INFO, f"Chatbot found: {det.vendor or 'custom chat'} ({det.confidence} confidence)",
                  d.page.url, "; ".join(det.evidence[:3]), det.how_to_test, where=where))
    if det.found and not any(PRIVACY.search(t) or PRIVACY.search(urlsplit(u).path)
                             for u, t, _ in all_links(d.doc, d.page.url)):
        out.append(_f(C.TRUST, "trust.bot_no_privacy", S.HIGH, "A chatbot collects messages but there is no privacy policy",
                      d.page.url, "Chat messages are personal data; visitors must be told where they go (and if an AI "
                      "provider sees them).", "Publish a privacy policy that covers the chat and link it near the chat box."))
    return out
