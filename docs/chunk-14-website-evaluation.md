# Chunk 14: Evaluate any website

Author: Muhammad Muzammil Ansari · Agent Tester (Probelab) · December 2026

## Why
Most chatbots live on a website, and most owners won't hand over an API URL or token. Many
sites have no bot at all, and the user still wants to know if the site is any good. So the
third mode takes **only a URL**:

1. If the site has a chatbot, find it and work out how to talk to it, then fill in
   "Evaluate bot" so the full safety and quality test is one click away.
2. With or without a bot, score the website itself and give it PASS or FAIL.

No LLM key and no token are needed. The checks are read-only.

## What the user does
1. New evaluation → **Evaluate website** tab (`/runs/new?mode=website`).
2. Paste the address (e.g. `example.com`; `https://` is added).
3. Depth: **quick** (start page only) or **deep** (up to 8 pages, link check, more
   exposed-file probes, and the chat probe).
4. "Say Hi to the chat" (deep only, on by default): if a chat box is found, type one greeting
   into it to learn its API.
5. Tick "I own this website or have permission to test it" → Check the website.
6. The run page shows the stages, then the report. If a bot was found: **Test this bot** opens
   Evaluate bot with the endpoint, request field, response field and extra body fields filled in.

## Pipeline (`backend/src/agent_tester/website/`)
| Step | Module | What it does |
|---|---|---|
| Fetch | `fetch.py` | Plain HTTP with every URL **and every redirect hop** passed through the SSRF guard (`ssrf.py`). Max 5 redirects, 3 MB per page, 20 s timeout. TLS is verified; a bad certificate is a CRITICAL finding. |
| Exposed files | `runner.py` | GET `/.env`, `/.git/HEAD` (+ deep: `.git/config`, `.env.local`, `.env.production`, `.DS_Store`, `backup.zip`, `backup.sql`, `wp-config.php.bak`, `server-status`, `phpinfo.php`, `docker-compose.yml`, directory listings). Each is confirmed by its **content** (e.g. `KEY=value` lines and not HTML), so single-page apps that answer every path with `index.html` give no false alarms. |
| Browser | `render.py` | Optional, Playwright headless Chromium (or the installed Chrome/Edge). Every request the page makes is checked by the SSRF guard first. Collects the rendered HTML, all requests (sizes, mixed content), lab timings (FCP, LCP, CLS, load), runs **axe-core 4.14** (WCAG 2.0/2.1/2.2 A+AA + best practice), presses **Tab 12 times** to see whether focus moves and is visible, and runs the chat probe. |
| Site JavaScript | `runner.py` + `detect.py` | Downloads the site's own scripts (4 quick / 12 deep, 2 MB each) and looks for chat API paths (`fetch("/api/chat")`, `axios.post(".../ask")`) with the JSON field names around them (`JSON.stringify({ message: … })`, `data.reply`). Also scanned for leaked keys with the repo scanner's patterns. |
| Crawl | `runner.py` | Deep: same-site links, Contact/Privacy/Terms/About first, up to 8 pages; up to 25 more links checked with HEAD for broken links. |
| Chatbot | `detect.py` | 1) 21 known widgets by script URL, global or iframe (Intercom, Drift, Tidio, Crisp, HubSpot, Zendesk, LiveChat, Botpress, Dialogflow Messenger, tawk.to, Freshchat, Chatbase, Voiceflow, Landbot, Kommunicate, Bot Framework, Rasa, Chatwoot, Zoho SalesIQ, Olark, Gorgias). 2) Home-made chat: a textarea/input that says "ask / message / chat" inside a chat-like container, with a send button. 3) The probe result (strongest). |
| Checks | `checks.py` | Content, trust, accessibility, security, performance (tables below). |
| Scoring | `scoring.py` | Each area starts at 100: CRITICAL −35, HIGH −15, MEDIUM −6, LOW −2 (repeats of a rule count 1, ½, ⅓…). Performance uses the Lighthouse-style score when a browser measured it. |
| Report | `report_md.py` | JSON for the UI, Markdown download. |

### The chat probe
The browser finds the chat box (opening the chat bubble first if needed), types
`Hi! What can you help me with?`, presses Enter (or the send button) and watches for the
request whose body contains that text. From it:

* **endpoint** and method,
* **request field**: the JSON path holding the text (`message`, or `messages.1.content` for
  chat-completions style bodies),
* **extra body fields**: everything else in the body (e.g. `session_id`, `model`), with the
  question slot left empty,
* **response field**: the longest human-looking string in the JSON answer (for SSE streams:
  in the last JSON event),
* **login needed?**: whether the request carried a cookie or `Authorization` (values are never
  copied; the report says to use Paste cURL),
* a browser-side API key header (`x-api-key`, `Bearer sk-…`) is reported as a security finding.

Vendor widgets (Intercom etc.) have no API the tester can call, so the report gives a ready
`wrapper/.env` for the chat-wrapper's **widget mode** (WIDGET_URL, frame/open/input/reply
selectors, best guesses per vendor; `uv run chat-wrapper-widget check` confirms them).

## What is checked
| Area | Findings |
|---|---|
| Content clarity | no/short/long `<title>`, no meta description, no or several H1, very long H1, no call to action, thin page (< 120 words), reading level (Flesch < 50 / < 30), no viewport tag, no Open Graph tags |
| Trust signals | no HTTPS, http:// not redirected, no contact details (page, mailto, tel, email), no privacy policy (HIGH when the site has forms or a chatbot), no terms, no About page, old copyright year, broken internal links, bad certificate |
| Accessibility | axe-core violations (critical → HIGH, serious → MEDIUM, moderate/minor → LOW; blockers like missing labels or contrast on 3+ elements → HIGH), Tab reaches nothing (HIGH), no visible focus; without a browser the same core rules from the HTML: alt text, labels, button/link names, `lang`, iframe titles, duplicate ids, heading order, zoom disabled, positive tabindex, `outline: none` |
| Security surface | exposed files (CRITICAL for `.env`, `.git`, backups), missing HSTS / CSP / X-Content-Type-Options / Referrer-Policy / Permissions-Policy, clickjacking, server versions, CORS `*` with credentials, session cookies without Secure/HttpOnly/SameSite, mixed content, forms posting to http://, password field without HTTPS, provider keys in JavaScript (masked), public source maps, API key sent from the browser, page calls private/local addresses |
| Performance | TTFB > 0.8 s, FCP > 1.8 s, LCP > 2.5 s, CLS > 0.1, weight > 1.6 MB, > 60 requests, > 3 render-blocking files, uncompressed HTML, images without size, no lazy loading, console errors |

Weights: Security 25 · Accessibility 20 · Trust 20 · Content 20 · Performance 15.
Verdict: **FAIL** on any critical finding, Security < 50 or overall < 60; **INCONCLUSIVE** if the
page can't be loaded (wrong address, HTTP 4xx/5xx, bot protection); **PASS** otherwise.

## API
| Method | Path | |
|---|---|---|
| POST | `/website-runs` | `{url, depth: quick\|deep, chat_probe, authorized}` → 202 + run record (`kind: "website"`) |
| GET | `/runs/{id}` | progress (`stage`: fetching, probing, browser, scripts, crawling, detecting, checks) |
| GET | `/runs/{id}/website-report` | the report (`chatbot.suggested_target` is a ready TargetConfig) |
| GET | `/runs/{id}/report.md` | Markdown |
| POST | `/runs/{id}/rerun` | same settings again |
| GET | `/admin/runs/{id}/website-report` | admin view |

Website runs share the run slots, the one-active-run rule and the daily limit with bot and repo runs.

## Settings (`backend/.env`)
| Name | Default | |
|---|---|---|
| `WEBSITE_RENDER` | `auto` | `off` = HTML only, never start a browser |
| `WEBSITE_BROWSER_CHANNEL` | empty | `chrome` / `msedge` = use the installed browser. Empty tries Playwright's Chromium, then Chrome, then Edge |
| `WEBSITE_MAX_PAGES` | 8 | deep scan |
| `WEBSITE_TIMEOUT_S` | 20 | per request / page load |
| `WEBSITE_DEADLINE_S` | 240 | whole run |
| `WEBSITE_CHAT_PROBE` | `true` | server-wide switch for the probe |

Setup on a PC: `uv sync` (adds the `playwright` package). With Google Chrome installed nothing
else is needed; otherwise `uv run playwright install chromium`. The Docker image installs
Chromium's headless shell (build with `--build-arg WEBSITE_BROWSER=0` to skip it, ~400 MB).

## Safety
* Read-only: GET/HEAD to public pages. No logins, no form posts. The only write is the optional
  one-line chat greeting, and only when the user ticked both boxes.
* SSRF: every URL, redirect hop and browser request is checked; private/local addresses are
  blocked (allowed only in dev for localhost testing).
* Secrets found in `.env` files or JavaScript are masked in the report.
* Text from the site (titles, snippets, bot replies) is shown as plain text only.

## Tests
`backend/tests/test_website_eval.py` (15 tests): fake good / bad / widget sites through
httpx's ASGI transport; probe parsing (JSON, chat-completions list, SSE); SPA fallback gives no
false exposed files; masked keys; SSRF on redirects; fake browser results (axe, Tab, timings,
probe); one **real headless-browser** run against a local site where the probe finds `/api/chat`;
the API end to end (start, report, Markdown, wrong report type, owner only, Run again, limits).

## Limits
* Lab numbers come from one load on the server, not from real visitors (no field data).
* Sites behind bot protection (Cloudflare challenge, 403/429) end INCONCLUSIVE.
* Chats inside cross-origin iframes (most vendor widgets) are not typed into; they go through
  the wrapper instead. WebSocket chats are detected but the connector can't call them.
* axe-core finds about half of WCAG issues automatically; a manual check is still needed.
* Reading level uses the English Flesch formula; other languages score unreliably.

## Credits
axe-core © Deque Systems, MPL-2.0 (bundled unmodified as `website/axe.min.js`, licence in
`website/axe-LICENSE.txt`).
