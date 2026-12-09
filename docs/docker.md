# Run everything in Docker

One command starts the whole app: the website, the API and the demo bot. You need
[Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows: it uses WSL 2 and
needs about 10 GB of free disk).

## First time

In PowerShell, in the project folder (`D:\agent-tester-app`):

```powershell
Copy-Item compose.env.example .env
notepad .env                      # fill in the values (see below)
docker compose up --build         # first build takes 3-6 minutes
```

Open http://localhost:3000. Stop with `Ctrl+C`, or `docker compose down`.

| Variable in `.env` | Where to get it |
|---|---|
| `APP_API_KEY` | Any long random string: `python -c "import secrets; print(secrets.token_urlsafe(32))"`. You can reuse the one from `backend/.env`. |
| `VAULT_MASTER_KEY` | The same value as in `backend/.env`, if you want keys you saved in dev mode to keep working. Otherwise make a new one (command in the file). |
| `FIREBASE_PROJECT_ID` | `ai-agent-tester-2e0f8` |
| `NEXT_PUBLIC_FIREBASE_API_KEY`, `NEXT_PUBLIC_FIREBASE_APP_ID` | The same values as in `frontend/.env.local` |
| `ADMIN_EMAILS` | Your email, to open `/admin` |

The Firebase service-account file must be at `secrets/firebase-adminsdk.json` (it already is,
from Chunk 2). Docker mounts it read-only.

## What runs

| Service | Image | Port on your PC | Notes |
|---|---|---|---|
| `frontend` | `agent-tester-frontend` (Node 22, Next.js standalone) | 3000 | The only thing you open in the browser |
| `backend` | `agent-tester-backend` (Python 3.12, uv) | 127.0.0.1:8000 | Runs as a non-root user. Health check: `/health` |
| `demo-bot` | same image as the backend | 127.0.0.1:8001 | `http://demo-bot:8001/chat` (weak) and `/safe/chat` (safe) |

The browser only talks to the website. The website's server forwards `/api/backend/*` to
`http://backend:8000` with the `APP_API_KEY`, so the key never reaches the browser.

## Where the data is

The SQLite database is in the Docker volume `agent-tester_agent-data`, mounted at `/data`.
It survives `docker compose down` and rebuilds. To start from an empty database:
`docker compose down -v` (this deletes all users' runs and saved keys).

Backup: `docker compose cp backend:/data/app.db ./app-backup.db`.

## Differences from dev mode

- `APP_ENV=prod`: the API refuses to start without `APP_API_KEY`, `VAULT_MASTER_KEY` and
  Firebase settings, and `/docs` needs the app key.
- `ALLOW_LOCAL_TARGETS=true` is set in `docker-compose.yml`, so the API may test the demo bot on
  the private Docker network. Leave it off on a public server.
- "Fill in the demo bot" puts `http://demo-bot:8001/chat` in the form (it was built with
  `NEXT_PUBLIC_DEMO_BOT_URL`).
- `NEXT_PUBLIC_*` values are baked in when the website image is built. After changing them in
  `.env`, run `docker compose up --build` again.

## Useful commands

```powershell
docker compose ps                     # all three should say (healthy)
docker compose logs -f backend        # API logs
docker compose build --no-cache frontend          # rebuild one image from scratch
```

Image sizes: backend about 540 MB (mostly the five LLM provider libraries), website about 420 MB.
