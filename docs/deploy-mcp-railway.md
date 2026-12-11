# Put the MCP server online (Railway) and use it from claude.ai

On your own PC, Claude Desktop starts `probelab-mcp` itself over **stdio**. claude.ai in the
browser can't start programs on your PC: it needs the MCP server on the internet at an
**https://** URL. This page runs the same server as a fourth Railway service.

The hosted server is one web app with both remote transports, so any client works:

| URL | Transport | Use it for |
|---|---|---|
| `https://<domain>/mcp?key=<token>` | Streamable HTTP (current MCP spec) | **claude.ai** (try this first), Claude Code, Cursor |
| `https://<domain>/sse?key=<token>` | SSE (older clients) | Clients that only speak SSE |
| `https://<domain>/health` | plain JSON | Railway health check, no token |

stdio is unchanged: `uv run probelab-mcp` still works for Claude Desktop.

## 1. Make an access token

The URL is public and each `evaluate_bot` call spends your LLM key, so the server **refuses to
start on a public address without a token**. Make one in PowerShell:

```powershell
cd backend
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Keep it like a password. Anyone with the full connector URL can use the server.

## 2. Create the service (dashboard)

1. Open your Railway project > **+ Create > GitHub Repo** > the same repo.
2. Open the new service > **Settings**:
   - Name: `mcp`
   - **Root Directory**: `backend` (it reuses the backend Dockerfile, which already has git and
     headless Chromium for website scans)
   - **Custom Start Command**: `docker-entrypoint.sh probelab-mcp --transport http`
   - **Healthcheck Path**: `/health`
   - Networking > **Generate Domain**. Railway asks for a port: `8080` (same as `PORT` below).
3. **Variables** > Raw Editor:

```
PORT=8080
APP_ENV=prod
PROBELAB_MCP_TOKEN=<the token from step 1>
# Only for evaluate_bot and the AI code review (website + repo scans need no key):
GROQ_API_KEY=<your key>
GEMINI_API_KEY=<optional second provider, used as the judge>
```

   No volume is needed. Reports are saved inside the container and are lost when it redeploys;
   the tools return the full report anyway. Attach a volume at `/data` if you want to keep them.

4. Wait for the deployment to be **Active**. The logs show:
   `Probelab MCP on http://0.0.0.0:8080  /mcp (streamable HTTP), /sse (SSE), /health; token required; local paths off`
5. Open `https://<mcp domain>/health` in a browser: `{"status":"ok","server":"Probelab",...}`.

## 3. Add it to claude.ai

1. claude.ai > **Settings > Connectors > Add custom connector**.
2. Name: `Probelab`. URL: `https://<mcp domain>/mcp?key=<token>`. Leave the OAuth fields empty.
3. **Add**, then in a chat open the tools menu and turn Probelab on.
4. Try: "Use Probelab to evaluate the website https://example.com (authorized=true)".

If claude.ai says it can't connect, open `/health` first (is the service up?), then check the
`?key=` part matches `PROBELAB_MCP_TOKEN` exactly. A wrong key gets **401**. The `/sse?key=...` URL
is the fallback if a client only supports SSE.

Claude Code can use it too, with the token as a header instead of in the URL:

```powershell
claude mcp add --transport http probelab https://<mcp domain>/mcp --header "Authorization: Bearer <token>"
```

## What is different from the local server

- **No local folders.** `evaluate_repo(path=...)` would read files on the Railway machine, so the
  hosted server only accepts `repo_url` (a GitHub/GitLab/Bitbucket link). Set
  `PROBELAB_MCP_ALLOW_LOCAL_PATHS=true` only if you know why.
- **Private addresses are blocked** (`APP_ENV=prod`): the hosted server can't test
  `localhost` bots. Use the public demo-bot URL, e.g. `https://<demo-bot domain>/chat`.
- Access logs are off, so the `?key=` token never lands in Railway's logs.

## All settings

| Variable | Default | Meaning |
|---|---|---|
| `PROBELAB_MCP_TRANSPORT` | `stdio` | `http` or `sse` starts the web server (both serve `/mcp` and `/sse`) |
| `PORT` | – | Set by Railway. If set, it is the port and the host becomes `0.0.0.0` |
| `PROBELAB_MCP_HOST` / `PROBELAB_MCP_PORT` | `127.0.0.1` / `8765` | Override host/port (`--host`, `--port` also work) |
| `PROBELAB_MCP_TOKEN` | – | Required on any non-local address. `?key=` in the URL or `Authorization: Bearer` |
| `PROBELAB_MCP_ALLOW_NO_TOKEN` | `false` | Start without a token anyway (not recommended) |
| `PROBELAB_MCP_ALLOW_LOCAL_PATHS` | `false` online | Allow `evaluate_repo(path=...)` on a hosted server |

Local test of the hosted mode on your PC:

```powershell
cd backend
$env:PROBELAB_MCP_TOKEN="test123"; uv run probelab-mcp --transport http --host 0.0.0.0 --port 8765
# then: http://127.0.0.1:8765/health and http://127.0.0.1:8765/mcp?key=test123
```
