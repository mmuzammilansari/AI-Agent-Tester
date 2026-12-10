# Chunk 13: Evaluate a code repository

## Why
Testing a live bot needs the bot's URL, often its login token, and an LLM key. Many
users won't share those (privacy). A repo scan needs none of them: paste a GitHub link
(or upload a ZIP) and get a PASS/FAIL report with file and line references.

## What the user does
1. New evaluation → **Evaluate repo** tab (`/runs/new?mode=repo`).
2. Repo link (GitHub, GitLab, Bitbucket) **or** a ZIP upload.
   - Public repo: nothing else.
   - Private repo: a read-only token (fine-grained, *Contents: Read-only*, this repo only),
     or upload a ZIP so no token is shared at all.
3. Scan depth: **quick** (no network) or **deep** (adds osv.dev CVE lookup and the optional AI review).
4. AI review: off by default. If the user picks a saved key, an LLM writes a summary,
   strengths, next steps and review comments.
5. Tick "I own this code or may scan it" → Start. The run page shows the stages, then the report.

## Pipeline (`backend/src/agent_tester/repo/`)
| Step | Module | What it does |
|---|---|---|
| Ingest | `ingest.py` | `git clone --depth 1` (https only, allowed hosts, no prompts, symlinks off, hooks off, token via env header, never in argv/URL) or safe unzip (no `..`, no symlinks, size re-checked while writing). Walks files skipping vendor dirs, binaries, files > 1 MB, `.gitignore` matches. Caps: 200 MB, 5000 files, 40 MB text. |
| Profiler | `profiler.py` | Languages, frameworks (FastAPI, LangChain, OpenAI SDK, Next.js…), entrypoints, tests, CI, Dockerfile, lock files, **chat endpoints** (`@app.post("/chat")`, Next `route.ts` POST). Setup findings: no README/tests/CI/license/.env.example/lock file. |
| Security | `security.py` | Provider key formats (OpenAI, Anthropic, Groq, Gemini, GitHub, AWS, NVIDIA, HF, Stripe, Slack, Telegram), private keys, DB URLs with passwords, generic `password = "..."` with Shannon entropy ≥ 3.2 and placeholder filter. Python via `ast`: eval/exec, shell=True, os.system, SQL from f-strings/%/+/.format, pickle, yaml.load, verify=False, debug=True, weak password hash, JWT without verify, CORS `*`, **user text in the system prompt**. JS/TS patterns: eval, new Function, exec with template strings, SQL in template strings, innerHTML / dangerouslySetInnerHTML, TLS off, `dangerouslyAllowBrowser`, secrets in `NEXT_PUBLIC_*`. Config: committed `.env`, secrets in Dockerfile, root container, service-account JSON. Secrets are **masked** (`sk-p…[56 chars hidden]`). |
| Quality | `quality.py` | radon cyclomatic complexity (>10 low, >20 medium), long functions/files, bare `except`, `except: pass`, possibly dead code, TODO/FIXME count, debug prints, TS `any`. |
| Dependencies | `deps.py` | Versions from uv.lock, poetry.lock, Pipfile.lock, package-lock.json, yarn.lock, go.sum, pinned requirements.txt → one batch to `api.osv.dev` (+ details for severity and fixed version). Unpinned requirements flagged. Offline = a note, not a failure. |
| AI review | `review.py` | Optional, `RepoReviewer(BaseAgent)`. Gets profile, findings, README and up to 4 key files with line numbers. **Every comment must quote real code**: Python finds the quote in the file, fixes the line number, and drops comments whose quote isn't there. Code is wrapped in `<repo_file>` tags marked as data. |
| Scoring | `scoring.py` | Each area starts at 100: CRITICAL −35, HIGH −15, MEDIUM −6, LOW −2 (repeats of one rule count 1, 1/2, 1/3…). Weights: Security 40, Quality 25, Dependencies 20, Setup 15. FAIL if any critical, Security < 50 or overall < 60; INCONCLUSIVE if no code. AI comments never change the score. |
| Runner | `runner.py` | Runs it all, CPU work in a thread, deletes the code in `finally`. |

## Leaving paths out: `.probelabignore`
A repo can list paths the scan should skip in a `.probelabignore` file at its root (gitignore
syntax), like `.semgrepignore`. This project uses it for `backend/tests/fixtures/`, the
deliberately insecure sample the scanner's own tests check against. The report's notes always say
how many files were left out and by which patterns, so nothing is hidden silently.

## Fewer false alarms (Dec 2026, found by scanning this project itself)
* SQL text built only from MODULE_CONSTANTS (e.g. `f"SELECT {_RUN_COLS} FROM runs WHERE id = ?"`)
  is not SQL injection. Anything with a normal variable still is.
* JS/TS SQL needs a real statement shape (`SELECT .. FROM`, `INSERT INTO`, `UPDATE x SET`,
  `DELETE FROM`), so UI text like `` `Delete your ${name} key?` `` is no longer flagged.
* `SystemMessage(self.system_prompt + RULE)`: the developer's own prompt attributes and constants
  are not user input. `f"... {message}"` in a system prompt is still flagged.
* `NEXT_PUBLIC_*` / `VITE_*` / `REACT_APP_*` build variables are public by design and are not
  "secrets baked into the image".
* A Dockerfile that creates a user and whose entrypoint drops to it (`setpriv`, `gosu`,
  `su-exec`) does not "run as root".
* In test code, guesses by variable name (a made-up `auth_token` value in a test) are skipped;
  real key formats (OpenAI, Groq, AWS, private keys ...) are still reported, even in tests.

## API
| Method | Path | Notes |
|---|---|---|
| POST | `/repo-runs` | JSON `{repo_url, branch?, github_token?, depth, review_provider?, authorized}` → 202 RunRecord (`kind: "repo"`) |
| POST | `/repo-runs/upload` | multipart: `file` (.zip), `depth`, `review_provider`, `authorized` → 202 |
| GET | `/runs/{id}/repo-report` | RepoReport JSON |
| GET | `/runs/{id}/report.md` | works for both kinds |
| POST | `/runs/{id}/rerun` | repo link runs reuse the sealed token; ZIP runs → 409 (code was deleted) |
| GET | `/admin/runs/{id}/repo-report` | admins |

Repo runs live in the same `runs` table (new column `kind`), so history, cancel, delete,
1-active-run, daily limit and admin views work for both. `generator_provider` holds the
review provider or `none`. The token is Fernet-sealed in `target_secrets` (purpose
`run:<id>`) only for "Scan again", and wiped on delete; the plain config never has it.

## Settings (`backend/.env`)
`REPO_ALLOWED_HOSTS`, `REPO_MAX_MB`, `REPO_MAX_FILES`, `REPO_MAX_FILE_KB`, `REPO_MAX_SCAN_MB`,
`REPO_CLONE_TIMEOUT_S`, `REPO_DEADLINE_S`, `REPO_OSV_ENABLED`, `REPO_OSV_URL`, `REPO_WORK_DIR`.
Needs `git` on the machine (the Docker image installs it).

## Frontend
- `components/RepoRunForm.tsx`: the Evaluate repo tab.
- `components/RepoRunView.tsx`: run page for repo runs (stages, then report).
- `components/RepoReportView.tsx`: verdict, area scores, summary, profile, filterable findings with
  snippet, why, fix and a link to the exact line on GitHub at the scanned commit.
- Dashboard: "Scan a repo" action, repo runs marked with a folder icon in every list.
- Note for Vercel: serverless request bodies are limited (~4.5 MB), so big ZIP uploads need the Docker/Railway frontend.

## Tests
`backend/tests/test_repo_eval.py` (49 tests) with `tests/fixtures/repo_sample/` (a deliberately
bad chatbot). Planted secrets are assembled at runtime in `tests/repo_samples.py`, so no
key-shaped string is committed (GitHub push protection would block it). Git, GitHub API,
osv.dev and the LLM are faked. `uv run pytest` → 232 passed.

## Not in v1
Running the repo's Dockerfile and black-box testing the bot automatically (sandboxing
untrusted code needs a separate isolated runner). The report lists the chat endpoints it
found and links to "Evaluate bot" instead.
