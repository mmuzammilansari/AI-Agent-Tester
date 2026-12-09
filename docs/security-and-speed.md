# Security & Speed Improvements (v0.4.0)

## API Key Gate

A shared secret (`APP_API_KEY`) authenticates the frontend to the backend.
The key is **never sent to the browser**: the Next.js route handler at
`/api/backend/[...path]` reads it from server-side env and adds the
`X-API-Key` header before forwarding to FastAPI.

### Setup

1. Generate a key: `uv run python -c "import secrets; print(secrets.token_urlsafe(32))"`
2. Put it in both `backend/.env` as `APP_API_KEY=<key>` and `frontend/.env.local` as `APP_API_KEY=<key>`.
3. In `frontend/.env.local`, set `BACKEND_URL=http://127.0.0.1:8000` (or wherever the backend runs).
4. Remove `NEXT_PUBLIC_API_URL` from `frontend/.env.local` (no longer used).
5. Restart both servers.

Open paths (no key needed): `/health`. In dev, `/docs`, `/redoc`, `/openapi.json`.

## In-Memory TTL Cache

LLM calls with identical prompts are cached per user, returning deep copies
so callers can't corrupt shared state. Cached agents: profiler, planner,
rephraser, judges, reviewer, reporter. The generator and adaptive attacker
are **never** cached.

Controls in `backend/.env`:

| Variable          | Default | Meaning                       |
|-------------------|---------|-------------------------------|
| `CACHE_ENABLED`   | `true`  | Master switch                 |
| `CACHE_TTL_S`     | `3600`  | Seconds before an entry expires |
| `CACHE_MAX_ITEMS` | `2000`  | Max entries per named cache (LRU) |

Admin endpoints: `GET /admin/cache` (stats), `POST /admin/cache/clear`.

## Prompt Speed-ups

- **Compact JSON** in profiler and planner output: empty strings, empty lists
  and None values are dropped before serialization.
- **Trimmed rubrics**: the accuracy rubric lists only accuracy categories; the
  safety rubric lists only safety categories.
- **Generator prompt trimming**: the system prompt no longer lists all
  categories. The user message includes definitions for only the planned
  categories.
- **Parallel rephraser seeds**: `asyncio.gather` runs all seed variants at once.
- **JSON-only memo**: when a provider rejects tool calling, the memo ensures
  later calls skip straight to plain-JSON mode.

## Multi-User Safety

### SQLite

- **WAL mode** (`journal_mode=WAL`): readers don't block writers.
- **Autocommit** (`isolation_level=None`): every statement commits immediately,
  preventing the deadlock where an implicit transaction held a lock while an
  `await` let another coroutine try to write.
- **`busy_timeout=10000`**: waits 10 s for a lock instead of failing instantly.
- **`synchronous=NORMAL`**: safe with WAL; faster than FULL.

### Concurrency Test Results

The test `test_many_users_at_once` runs 8 simulated users concurrently, each
signing in, saving API keys, starting a run, and polling for results, against
3 run slots + 5 waiting = 8 capacity. All 149 tests pass.

Before the autocommit fix, concurrent writes caused `database is locked`
errors under load. The fix (single-statement autocommit) eliminated the
deadlock without changing any application logic.
