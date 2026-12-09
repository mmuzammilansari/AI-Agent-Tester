# Agent Tester

Agent Tester is a multi-agent black-box tester for chatbots. It is being built in
chunks (see `docs/PLAN.md`). Done so far: Chunk 1 (config and data contracts) and
Chunk 2 (FastAPI with Firebase login check and per-user data scoping) and Chunk 3
(encrypted API-key vault, LLM factory for 5 providers, and a get-your-key guide) and
Chunk 4 (target connector with SSRF guard, and a dummy bot with planted weaknesses) and
Chunk 5 (LangGraph supervisor running the full pipeline with mock agents) and
Chunks 6-8 (real LLM agents: profiler, planner, generator, 3 judges with evidence checks,
adaptive attacker, reviewer, reporter) and Chunks 9-10 (scoring, Markdown/JSON report,
/runs API with a background job queue) and Chunk 11 (the Next.js website in `frontend/`).
Each chunk has a guide in `docs/`.

## Backend setup

Requirements: Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```powershell
cd backend
uv sync
Copy-Item .env.example .env
uv run pytest -q
uv run python scripts/demo_chunk1.py
uv run python scripts/demo_chunk2.py   # needs Firebase settings in .env
uv run python scripts/demo_chunk3.py groq   # needs VAULT_MASTER_KEY in .env
uv run dummy-bot                       # terminal 1: fake bot on http://127.0.0.1:8001/chat
uv run python scripts/demo_chunk4.py   # terminal 2
uv run python scripts/demo_chunk5.py   # full pipeline, mock agents (add --safe for a PASS)
uv run python scripts/demo_chunk8.py --gen groq --judge groq   # real run with your keys
uv run python scripts/demo_chunk9.py   # scoring + Markdown report (mock agents, free)
uv run python scripts/demo_chunk10.py --gen groq --judge groq   # real run through the API
uv run python scripts/check_backend.py   # checks every backend part (see docs/backend-check.md)
uv run agent-tester                    # API on http://127.0.0.1:8000/docs
```

Put the Firebase service-account JSON in `secrets/firebase-adminsdk.json` (git-ignored).

The `.env` file is for local settings and must not contain credentials in source
control. Production settings require `VAULT_MASTER_KEY`, `FIREBASE_PROJECT_ID`,
and `FIREBASE_CREDENTIALS_PATH`.

See `backend/src/agent_tester/config.py` for settings and
`backend/src/agent_tester/schemas.py` for the shared data contracts.

## Website setup (Chunk 11)

Requirements: Node.js 20+.

```powershell
cd frontend
Copy-Item env.local.example .env.local   # fill in NEXT_PUBLIC_FIREBASE_API_KEY
npm install
npm run dev                               # http://localhost:3000 (backend must be running)
```
Firebase console setup (Google + GitHub sign-in) is in `docs/chunk-11-frontend.md`.
Admin panel: add `ADMIN_EMAILS=you@gmail.com` to `backend/.env` (see `docs/admin-panel.md`).
