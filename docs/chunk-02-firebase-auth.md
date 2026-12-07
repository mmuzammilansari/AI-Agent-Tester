# Chunk 2: Firebase login check + uid scoping

## What this chunk adds
The backend can now tell who is calling it. The Next.js app (Chunk 11) will sign users in
with Firebase (Google/GitHub) and send the Firebase **ID token** on every request.
FastAPI checks that token and gets the user's **uid**. Every table that belongs to a user
stores that uid, and every query filters by it.

```
Next.js --(Google/GitHub)--> Firebase --> ID token
Next.js --Authorization: Bearer <ID token>--> FastAPI
FastAPI --firebase-admin verifies signature, expiry, project--> uid
FastAPI --SELECT ... WHERE uid = ?--> SQLite
```

## New and changed files
| File | What it does |
|------|--------------|
| `backend/src/agent_tester/auth.py` | Verifies the token and builds `AuthUser` |
| `backend/src/agent_tester/db.py` | SQLite setup and the `users` table |
| `backend/src/agent_tester/api.py` | FastAPI app: `/health`, `POST /auth/session`, `GET /me` |
| `backend/src/agent_tester/config.py` | `.env` is now found from any folder; new `FIREBASE_WEB_API_KEY`; `resolve()` and `db_path` |
| `backend/src/agent_tester/__init__.py` | `uv run agent-tester` now starts the server |
| `backend/tests/test_auth.py`, `test_db.py` | 13 new tests (26 in total) |
| `backend/scripts/demo_chunk2.py` | Real Firebase check, end to end, without a frontend |
| `secrets/firebase-adminsdk.json` | Service-account key (git-ignored, never commit) |

## Functions, one by one

**auth.py**
- `AuthUser`: the signed-in user (uid, email, name, provider). Built only from a verified token.
- `TokenVerifier`: an interface with one method, `verify(token) -> claims`. Tests plug in a fake one, so they run without the internet.
- `FirebaseVerifier`: the real one. On first use it checks the key file exists and belongs to `FIREBASE_PROJECT_ID`, then starts firebase-admin once per process. `verify()` calls `auth.verify_id_token`, which checks the signature, expiry, issuer and project.
- `get_verifier()`: FastAPI dependency, built once (`lru_cache`).
- `claims_to_user()`: turns token claims into `AuthUser`. Email/password accounts must have a verified email; Google and GitHub are trusted (GitHub often shows `email_verified=false`).
- `get_current_user()`: the dependency you add to any endpoint to make it login-only. Missing, fake, expired or revoked token gives 401; Firebase unreachable gives 503. Errors never echo the token.
- `require_owner(resource_uid, user)`: use before returning any row that has an owner. Returns 404, not 403, so nobody can learn that someone else's run exists.

**db.py**
- `init_db()`: creates `data/app.db` and the tables on startup.
- `connect()`: opens a connection, commits on success, rolls back on error, always closes.
- `upsert_user()`: creates the user on first login, updates email/name/last login after that.
- `get_user()`: reads one user by uid.

**api.py**
- `GET /health`: public, for Docker/Railway health checks.
- `POST /auth/session`: the frontend calls it once after sign-in; creates the user row.
- `GET /me`: your own profile. There is no `/users/{uid}` endpoint, on purpose.

## The uid-scoping rule (use it in every later chunk)
1. Never take a user id from the request body, URL or query string. Only from `get_current_user`.
2. Every user-owned table has a `uid` column.
3. Every db function for those tables takes `uid` as a required argument and puts it in `WHERE`.
4. When loading a row by its own id (e.g. `/runs/{run_id}`), call `require_owner` before returning it.

## Run it
```powershell
cd backend
uv sync
uv run pytest -q                        # 26 passed
uv run python scripts/demo_chunk2.py    # real Firebase check
uv run agent-tester                     # server on http://127.0.0.1:8000/docs
```

Expected demo output:
```
1) POST /auth/session with real token -> 200 chunk2-demo
2) GET /me                           -> 200 custom
3) GET /me with fake token           -> 401 Invalid token
4) GET /me with no token             -> 401 Missing bearer token
```
To try it in the browser: `uv run python scripts/demo_chunk2.py --print-token`, open `/docs`,
click **Authorize**, paste the token. Tokens last 1 hour.

## Design choices
- **No revocation check per request** (`check_revoked=False`): it would add a network call to
  every request. Tokens expire after 1 hour anyway. Turn it on later for sensitive actions only.
- **SQLite with plain `sqlite3`**: no ORM to learn; enough for one server.
- **Lazy Firebase start**: the app and tests start without touching Firebase.

## Viva questions
1. *Why does the backend verify the token, if Firebase already logged the user in?*
   Anyone can send any request to the API. Only a signed, unexpired token from our Firebase project proves who the caller is.
2. *What is the difference between authentication and authorization here?*
   Firebase does authentication (who you are). Our uid filters and `require_owner` do authorization (what you may see).
3. *Why 404 instead of 403 for someone else's resource?*
   403 would confirm that the resource exists. 404 reveals nothing.
4. *Why is the service-account JSON secret, but the web apiKey is not?*
   The web key only identifies the project and ships inside every frontend. The service account can act as an admin on the project.
