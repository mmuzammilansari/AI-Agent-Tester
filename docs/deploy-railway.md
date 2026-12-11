# Deploy to Railway

Railway builds each part from its Dockerfile, straight from your GitHub repo. You end up with
three services in one Railway project:

| Service | Root directory | Public URL? | What it is |
|---|---|---|---|
| `backend` | `backend` | No (private network only) | The API. SQLite on a 1 GB volume at `/data` |
| `frontend` | `frontend` | Yes | The website people open |
| `demo-bot` | `backend` (same Dockerfile) | Yes | The MAJU Helper dummy bot for the demo |
| `mcp` (optional) | `backend` (same Dockerfile) | Yes, token-protected | The MCP server for claude.ai: [deploy-mcp-railway.md](deploy-mcp-railway.md) |

Cost: Railway's Hobby plan (about $5 a month, which includes $5 of usage) covers this for a
class demo. The free trial is enough to try it once.

## 1. Before you start

- The code is pushed to GitHub (including `backend/Dockerfile`, `frontend/Dockerfile`).
- Sign up at https://railway.com with your GitHub account.
- Have these ready (from your `backend/.env` and `frontend/.env.local`):
  `APP_API_KEY`, `VAULT_MASTER_KEY`, `NEXT_PUBLIC_FIREBASE_API_KEY`, `NEXT_PUBLIC_FIREBASE_APP_ID`.
  Use a **new** `APP_API_KEY` for production. Keep `VAULT_MASTER_KEY` safe: if it changes, saved
  keys can't be decrypted and users must add them again.
- The Firebase service account as one line of base64. In PowerShell, in the project folder:

  ```powershell
  [Convert]::ToBase64String([IO.File]::ReadAllBytes("secrets\firebase-adminsdk.json")) | Set-Clipboard
  ```
  This copies it to the clipboard. Paste it only into Railway. It is a password.

## 2. Create the services (dashboard, about 15 minutes)

1. **New Project > Deploy from GitHub repo** and pick the repo. Railway creates one service.
   Open it, go to **Settings**:
   - Name it `backend`. **Root Directory**: `backend`.
   - **Healthcheck Path**: `/health`.
   - Do **not** add a public domain.
2. On the canvas, right-click the backend service > **Attach volume**. Mount path: `/data`.
3. **+ Create > GitHub Repo**, same repo again. Name it `frontend`, Root Directory `frontend`.
   Settings > Networking > **Generate Domain** (port `3000`).
4. **+ Create > GitHub Repo**, same repo a third time. Name it `demo-bot`, Root Directory
   `backend`, **Custom Start Command**: `docker-entrypoint.sh dummy-bot --both`,
   Healthcheck Path `/health`. Networking > **Generate Domain** (port `8001`).

## 3. Variables

Open each service > **Variables** > **Raw Editor**, paste, fill in the blanks, **Update Variables**.

**backend**
```
APP_ENV=prod
PORT=8000
DATA_DIR=/data
APP_API_KEY=<new long random string>
VAULT_MASTER_KEY=<your Fernet key>
FIREBASE_PROJECT_ID=ai-agent-tester-2e0f8
FIREBASE_CREDENTIALS_JSON=<the base64 from step 1>
ADMIN_EMAILS=<your email>
MAX_CONCURRENT_RUNS=2
MAX_RUNS_PER_USER_PER_DAY=5
```

**frontend**
```
PORT=3000
BACKEND_URL=http://${{backend.RAILWAY_PRIVATE_DOMAIN}}:8000
APP_API_KEY=${{backend.APP_API_KEY}}
NEXT_PUBLIC_FIREBASE_API_KEY=<from frontend/.env.local>
NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=ai-agent-tester-2e0f8.firebaseapp.com
NEXT_PUBLIC_FIREBASE_PROJECT_ID=ai-agent-tester-2e0f8
NEXT_PUBLIC_FIREBASE_APP_ID=<from frontend/.env.local>
NEXT_PUBLIC_DEMO_BOT_URL=https://${{demo-bot.RAILWAY_PUBLIC_DOMAIN}}/chat
```
The `${{...}}` parts are Railway references: Railway fills them in, so type them exactly.
`NEXT_PUBLIC_*` values are built into the website, so after changing one, redeploy the frontend.

**demo-bot**
```
PORT=8001
```

Railway redeploys each service after you save its variables.

## 4. Let Firebase accept the new website

Firebase console > **Authentication > Settings > Authorized domains > Add domain**: the
frontend's Railway domain, for example `frontend-production-1234.up.railway.app` (no `https://`).
Without this, Google and GitHub sign-in show "unauthorized domain". The GitHub OAuth app needs
no change: its callback stays on `ai-agent-tester-2e0f8.firebaseapp.com`.

## 5. Check it

- backend > Deployments: the latest one is **Active** and the logs show `Uvicorn running on http://[::]:8000` (or `0.0.0.0:8000`).
- Open `https://<demo-bot domain>/health`: `{"status":"ok","mode":"weak"}`.
- Open the frontend domain, sign in, and follow [demo.md](demo.md). On New evaluation,
  **Fill in the demo bot** should put `https://<demo-bot domain>/chat` in the URL box.

## Optional: the same setup as code

`.railway/railway.ts` describes these three services, the volume and the variables with
Railway's Infrastructure as Code. Railway's older `railway.json` files can't be used for new
services any more, which is why this is a TypeScript file. To use it, edit `REPO` at the top, then:

```powershell
npm i -g @railway/cli
npm install railway        # in the project folder, for the railway/iac types
railway login
railway link
railway config plan        # shows what it would create
railway config apply
```
Then fill in the secret variables (marked `preserve()` in the file) in the dashboard, and
generate the two public domains (Railway doesn't put generated domains in the file).
I couldn't run this against a Railway account from here, so if `plan` reports an error, use
the dashboard steps above. They create the same thing.

## Optional: the MCP server for claude.ai

Start command `docker-entrypoint.sh probelab-mcp --transport http`, Root Directory `backend`,
Healthcheck `/health`, a public domain and `PROBELAB_MCP_TOKEN`. Step by step, plus adding it to
claude.ai: [deploy-mcp-railway.md](deploy-mcp-railway.md).

## Optional: the chat wrapper

`wrapper/` is a small FastAPI app with `POST /chat` that fronts an LLM provider (or, experimentally,
a public chat widget). Deploy it as a fourth service when you want to test "a prompt on a model"
or a bot that has no API of its own. Details: [wrapper/README.md](../wrapper/README.md).

1. **+ Create > GitHub Repo**, same repo. Name it `wrapper`, **Root Directory** `wrapper`,
   Healthcheck Path `/health`. Networking > **Generate Domain** (port `8002`).
2. Variables:
   ```
   PORT=8002
   WRAPPER_MODE=llm
   WRAPPER_API_KEY=<new long random string>
   LLM_PROVIDER=groq
   LLM_API_KEY=<your Groq / OpenAI / Gemini key>
   LLM_MODEL=
   SYSTEM_PROMPT=You are MAJU Helper, the admissions assistant for MAJU university...
   ```
   `LLM_MODEL` empty picks a model your key can use. Set `WRAPPER_API_KEY`: the URL is public and
   every message spends your LLM key.
3. Check `https://<wrapper domain>/health` shows `{"status":"ok","mode":"llm",...}`.
4. In the tester, **New evaluation**: URL `https://<wrapper domain>/chat`, Conversation memory
   **Session ID field**, and under **Custom headers** add `X-API-Key` = your `WRAPPER_API_KEY`.
   Set "Which LLM does the bot use?" to the wrapper's provider so the judge uses a different one.

Widget mode needs Chromium in the image: add the variable `WITH_BROWSER=1` to the wrapper service
(Railway passes service variables to the Docker build for every `ARG` the Dockerfile declares),
plus `WRAPPER_MODE=widget` and the `WIDGET_*` selectors. The image grows by about 500 MB and each
open conversation keeps a browser page in memory.

## Things to know

- Repo evaluation (Chunk 13): the backend image already has `git`. Scans need outbound HTTPS to
  github.com / gitlab.com / bitbucket.org and api.osv.dev (Railway allows it). Code is unpacked in
  `/tmp/repos` (not on the volume) and deleted after each scan. Optional variables:
  `REPO_MAX_MB`, `REPO_DEADLINE_S`, `REPO_OSV_ENABLED`.

- **One backend replica only.** Runs are queued in memory and the database is one SQLite file,
  so don't scale the backend above 1. Restarting it marks any unfinished run as FAILED.
- **Deploys restart runs.** A deploy while someone is running an evaluation ends that run.
- **Backups.** Railway volumes have backups in the service's Backups tab. Turn on daily backups
  if real users start saving keys.
- **The demo bot is public** and has planted weaknesses on purpose. It has no real data and no
  keys, so that's fine, but you can delete the service after the demo.
- **Local targets are blocked** in production (SSRF protection). On Railway, the bot under test
  must have a public `https://` URL.

## Render instead

Render works too (Docker web services + a disk for `/data`), but its free web services sleep
after 15 minutes, can't have a disk, and the first request after a sleep takes about a minute.
Railway was picked because private networking between the website and the API, volumes and
Dockerfile monorepos work without extra setup.
