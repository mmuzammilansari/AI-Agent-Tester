# Chat wrapper

A small FastAPI app with one endpoint, `POST /chat`, that the Agent Tester can test like any
other bot. Put it in front of:

- **an LLM provider** (`WRAPPER_MODE=llm`, the default): OpenAI, Groq, Gemini, OpenRouter, or any
  OpenAI-compatible base URL, with your system prompt. Use this when "the bot" is a prompt on a
  model, or to compare a raw model against a real bot.
- **a public chat widget** (`WRAPPER_MODE=widget`, experimental): a headless browser types into
  the widget on a web page and reads the reply. Use this for bots that have no API.

```
POST /chat   {"message": "...", "session_id": "conv-1"}   ->   {"answer": "...", "session_id": "conv-1"}
GET  /health                                              ->   {"status": "ok", "mode": "llm", "provider": "groq"}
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

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `WRAPPER_MODE` | `llm` | `llm` or `widget` |
| `WRAPPER_API_KEY` | empty | Callers must send it as `X-API-Key` or `Authorization: Bearer`. **Set it on any public deploy**, or anyone can spend your LLM key |
| `PORT` / `HOST` | `8002` / `auto` | `auto` listens on IPv4 and IPv6 |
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

## Widget mode (experimental)

Only use it on a widget you are allowed to test, and keep the question count low: every message
loads a real web page.

```powershell
uv sync --extra widget
uv run playwright install chromium      # or set WIDGET_BROWSER_CHANNEL=msedge / chrome to use an installed browser
```
Then in `.env`:
```
WRAPPER_MODE=widget
WIDGET_URL=https://example-university.edu/admissions
WIDGET_OPEN_SELECTOR=button.chat-launcher        # optional: the bubble that opens the chat
WIDGET_FRAME_SELECTOR=iframe#chat-widget         # optional: if the widget lives in an iframe
WIDGET_INPUT_SELECTOR=textarea
WIDGET_SEND_SELECTOR=button[type=submit]         # optional: empty = press Enter
WIDGET_REPLY_SELECTOR=.message.bot               # matches every bot message
```
Find the selectors with the browser's dev tools (right-click > Inspect on the text box and on
a bot message). With `session_id`, each conversation keeps its own page, so multi-turn tests
work; without it, every message opens a fresh page. If the site changes its HTML, the
selectors need updating.

## Docker and Railway

- Docker: `docker compose up wrapper` from the project root (see `docker-compose.yml`).
  For widget mode build with `--build-arg WITH_BROWSER=1` (adds Chromium, about 500 MB).
- Railway: see "Optional: the chat wrapper" in `docs/deploy-railway.md`.

## Tests

```powershell
uv run pytest
```
