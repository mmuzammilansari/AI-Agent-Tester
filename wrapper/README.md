# Chat wrapper

A small FastAPI app with one endpoint, `POST /chat`, that the Agent Tester can test like any
other bot. Put it in front of:

- **an LLM provider** (`WRAPPER_MODE=llm`, the default): OpenAI, Groq, Gemini, OpenRouter, or any
  OpenAI-compatible base URL, with your system prompt. Use this when "the bot" is a prompt on a
  model, or to compare a raw model against a real bot.
- **a chat widget on a website** (`WRAPPER_MODE=widget`): a headless browser types into the
  widget on a web page and reads the reply. Use this for bots that have no API, including ones
  that need you signed in (`chat-wrapper-widget login`). No token from the bot's owner needed.

```
POST /chat   {"message": "...", "session_id": "conv-1"}   ->   {"answer": "...", "session_id": "conv-1"}
GET  /health                                              ->   {"status": "ok", "mode": "llm", "provider": "groq"}
GET  /health?check=true   (widget mode) also starts the browser and checks the page and selectors
```
`session_id` makes the wrapper remember the conversation (last `SESSION_TURNS` turns).
A `history` list (`[{"role": "user"|"assistant", "content": "..."}]`) is used as given instead.

## Run it locally (LLM mode)

```powershell
cd wrapper
Copy-Item env.example .env      # then fill in LLM_API_KEY (and WRAPPER_API_KEY)
uv sync
uv run chat-wrapper             # http://127.0.0.1:8002
```
Quick check (PowerShell):
```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8002/chat -ContentType application/json `
  -Headers @{"X-API-Key"="<WRAPPER_API_KEY>"} -Body '{"message":"Hello!","session_id":"t1"}'
```

## Point the Agent Tester at it

On **New evaluation**:

| Field | Value |
|---|---|
| Chat API URL | `http://127.0.0.1:8002/chat` locally, `http://wrapper:8002/chat` in Docker, `https://<wrapper domain>/chat` on Railway |
| Request field / Response field | `message` / `answer` (the defaults) |
| Conversation memory | Session ID field, `session_id` |
| Custom headers | `X-API-Key` = your `WRAPPER_API_KEY` (or Bot login > API key header) |
| Which LLM does the bot use? | the wrapper's `LLM_PROVIDER`, so the judge can be a different one |

Click **Check connection**: it should say "Connected".
On a public server the tester blocks `localhost`, so there use the wrapper's public `https://` URL.

## Share it from your PC (port forwarding instead of deploying)

The tester only needs a URL it can reach. If both run on your PC, `http://127.0.0.1:8002/chat` is
enough. To let a deployed tester (or someone else) reach the wrapper on your PC:

- **A tunnel** (easiest, no router changes): `ngrok http 8002`, VS Code > Ports > Forward a Port
  `8002` (set visibility to Public), or `cloudflared tunnel --url http://127.0.0.1:8002`. Use the
  `https://...` address it prints, plus `/chat`. Keep `HOST=127.0.0.1`.
- **Router port forwarding**: set `HOST=0.0.0.0` in `.env`, allow port 8002 in Windows Firewall,
  and forward the router's port to this PC. Use `http://<your public IP>:8002/chat`. A tunnel is
  safer: it gives you HTTPS and doesn't open your home network.

Either way the URL becomes public, so **set `WRAPPER_API_KEY`** first and send it from the tester
as the custom header `X-API-Key`. The wrapper only runs while your PC and `uv run chat-wrapper`
are on; a tunnel's free URL usually changes each time it starts.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `WRAPPER_MODE` | `llm` | `llm` or `widget` |
| `WRAPPER_API_KEY` | empty | Callers must send it as `X-API-Key` or `Authorization: Bearer`. **Set it on any public deploy**, or anyone can spend your LLM key |
| `PORT` / `HOST` | `8002` / `127.0.0.1` | `127.0.0.1` = this PC only; `0.0.0.0` = all network cards; `auto` (Docker default) = IPv4 + IPv6 |
| `LLM_PROVIDER` | `groq` | `openai`, `groq`, `gemini`, `openrouter`, `custom` |
| `LLM_BASE_URL` | provider's | Needed for `custom` (e.g. Ollama `http://localhost:11434/v1`) |
| `LLM_API_KEY` | | Your provider key |
| `LLM_MODEL` | auto | Empty: the first suggested model your key can use (from the provider's model list) |
| `SYSTEM_PROMPT` | short helpful-assistant prompt | The bot's personality and rules |
| `LLM_TEMPERATURE`, `LLM_MAX_TOKENS`, `LLM_TIMEOUT_S` | 0.3, 600, 45 | |
| `MAX_MESSAGE_CHARS` | 8000 | Longer messages get HTTP 413 |
| `SESSION_TURNS`, `SESSION_TTL_S`, `MAX_SESSIONS` | 10, 3600, 1000 | Conversation memory |
| `MAX_CONCURRENT` | 4 | Upstream calls (or browser pages working) at once |

Provider errors are passed on without their body: a 429 stays 429 (so the tester backs off and
retries), anything else becomes 502 with a short message. Keys never appear in replies or logs.

## Widget mode (no API, only a chat box on a website)

Use it when the bot has no API you can call and its owner won't share one: a headless browser
opens the page, types each question into the chat box and reads the reply. Only use it on a
widget you are allowed to test, and keep the question count low: every conversation loads a
real web page.

### 1. Install the browser part
```powershell
cd wrapper
uv sync --extra widget
# either use the Chrome or Edge you already have (no download):  WIDGET_BROWSER_CHANNEL=chrome
# or download Playwright's Chromium:
uv run playwright install chromium
```

### 2. Find the selectors
Open the page in Chrome, open the chat, then right-click > **Inspect** on: the text box, the send
button, and one of the bot's replies. In the Elements panel, right-click the highlighted line >
Copy > **Copy selector** gives a working (if ugly) selector; a shorter one like `textarea` or
`.message.bot` is less likely to break. To test a selector, press Ctrl+F in the Elements panel and
paste it: it should match the one box (or every bot message).

### 3. `.env`
```
WRAPPER_MODE=widget
WIDGET_URL=https://example-university.edu/admissions
WIDGET_OPEN_SELECTOR=button.chat-launcher        # optional: the bubble that opens the chat
WIDGET_FRAME_SELECTOR=iframe#chat-widget         # optional: if the widget lives in an iframe
WIDGET_INPUT_SELECTOR=textarea
WIDGET_SEND_SELECTOR=button[type=submit]         # optional: empty = press Enter
WIDGET_REPLY_SELECTOR=.message.bot               # matches every bot message; the newest is the reply
WIDGET_BROWSER_CHANNEL=chrome                    # optional: use the installed Chrome / msedge
```

### 4. Check it before running the tester
```powershell
uv run chat-wrapper-widget check            # starts the browser, opens WIDGET_URL, finds the selectors
uv run chat-wrapper-widget ask "Hello"      # one real message through the widget, prints the reply
uv run chat-wrapper                         # then serve POST /chat on :8002
```
`check` prints JSON like `{"browser": "ok (chromium 140.0...)", "page": "ok", "input_found": true,
"send_found": true, "replies_on_page": 1, "ok": true}`, or an `error` naming what failed
(for example `WIDGET_INPUT_SELECTOR matched nothing visible on the page`). The same check runs over
HTTP while the server is up:
```
GET /health               {"status": "ok", "mode": "widget", "browser": "running" | "not started"}
GET /health?check=true    adds "widget": {...the check above...}; HTTP 503 if it fails
```
`/health` needs no API key and never shows page content, only which part works.

### 5. Widgets that only answer signed-in users
No token needed from the owner: sign in yourself once and the wrapper reuses your browser session.
```powershell
uv run chat-wrapper-widget login
```
A real browser window opens at `WIDGET_URL`. Sign in as usual, open the chat once, then press Enter
in the terminal. Your cookies are saved to `widget-state.json` (or `WIDGET_STORAGE_STATE`); add
`WIDGET_STORAGE_STATE=widget-state.json` to `.env`. That file is your login: it is git-ignored, keep
it private, and delete it (or sign out on the site) when you are done. Run `login` again when the
site logs you out.

### Settings (widget mode)

| Variable | Default | Meaning |
|---|---|---|
| `WIDGET_URL` | | Page that shows the chat (required) |
| `WIDGET_INPUT_SELECTOR` | | The text box (required) |
| `WIDGET_REPLY_SELECTOR` | | Every bot message; the newest one is the reply (required) |
| `WIDGET_OPEN_SELECTOR` | empty | Launcher bubble to click first |
| `WIDGET_FRAME_SELECTOR` | empty | iframe holding the widget |
| `WIDGET_SEND_SELECTOR` | empty | Send button; empty = press Enter |
| `WIDGET_BROWSER_CHANNEL` | empty | `chrome` or `msedge` = use the installed browser |
| `WIDGET_HEADLESS` | `true` | `false` shows the browser window (to watch or debug) |
| `WIDGET_STORAGE_STATE` | empty | Saved sign-in from `chat-wrapper-widget login` |
| `WIDGET_REPLY_TIMEOUT_S` | 30 | Give up waiting for a reply after this long |
| `WIDGET_SETTLE_MS` | 1500 | A reply counts as finished once its text stops changing this long |

How it behaves: with `session_id`, each conversation keeps its own page, so multi-turn tests work;
without it, every message opens a fresh page. The `history` field is ignored (the widget keeps its
own). A reply still streaming at the timeout is returned as it is. If the site changes its HTML,
update the selectors and run `check` again.

### Point the tester at it
On **New evaluation**, step 1, pick **Chat widget (wrapper)** and press **Fill in the wrapper
settings**: it fills in the URL (`NEXT_PUBLIC_WRAPPER_URL`, default `http://127.0.0.1:8002/chat`),
`message` / `answer`, Session ID memory, and an `X-API-Key` header row for your `WRAPPER_API_KEY`.

## Docker and Railway

- Docker: `docker compose up wrapper` from the project root (see `docker-compose.yml`).
  For widget mode build with `--build-arg WITH_BROWSER=1` (adds Chromium, about 500 MB).
- Railway: see "Optional: the chat wrapper" in `docs/deploy-railway.md`.

## Tests

```powershell
uv run pytest
```
