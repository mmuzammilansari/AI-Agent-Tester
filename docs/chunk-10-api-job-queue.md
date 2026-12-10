# Chunk 10: run endpoints and the background job queue

## What this chunk adds
The website can start a test, watch it run, and fetch the report. A test takes 1-3 minutes, so it
runs in the background: `POST /runs` answers at once with a `run_id`.

```
POST /runs ──checks──> runs row QUEUED ──> RunManager.start() ──> waits for a free slot (max 2)
                                               │
                     RUNNING: after every graph step, stage + counts are written to the row
                                               │
        COMPLETED / PARTIAL / ABORTED / FAILED + report saved      or      CANCELLED
GET /runs/{id}  <── the UI polls this every 2-3 s for progress
```

## New and changed files
| File | What it does |
|------|--------------|
| `jobs.py` | `RunManager` (asyncio tasks + semaphore), `progress_of()`, `run_details()`, `STAGE_LABELS` |
| `db.py` | `runs` table and `create_run`, `update_run`, `save_run_result`, `get_run`, `get_run_report`, `list_runs`, `delete_run`, `count_runs_since`, `count_active_runs`, `mark_interrupted_runs` |
| `api.py` | The `/runs` endpoints. On startup it marks runs interrupted by a restart as FAILED; on shutdown it stops running jobs |
| `graph.py` | `run_evaluation(..., on_step=)` streams the graph so progress can be saved after every node |
| `tests/test_runs.py` | 10 tests for scoring, the Markdown report, the API and the queue (130 in total) |
| `scripts/demo_chunk10.py` | A real run through the real API with a real Firebase token |

## Endpoints
| Method and path | What it does | Errors |
|---|---|---|
| `POST /runs` | Start a test (body = `RunConfig`). Returns 202 with the run record | 422 not authorized, bad URL (SSRF) or missing key; 409 you already have a run going; 429 daily limit; 503 server busy |
| `GET /runs` | Your runs, newest first | |
| `GET /runs/{id}` | Status and progress: `stage`, and in `progress`: `stage_label`, `cases`, `asked`, `judged`, `reviewed`, `llm_calls`, `target_requests`, `errors` | 404 |
| `GET /runs/{id}/report` | The report as JSON | 404; 409 if there's no report yet |
| `GET /runs/{id}/report.md` | The report as a Markdown file download | as above |
| `POST /runs/{id}/cancel` | Stop a queued or running run | 409 if it already finished |
| `DELETE /runs/{id}` | Delete the run and its report (a running run is cancelled first). A tiny row stays so deleting runs cannot reset the daily limit | 404 |

Someone else's run always gives **404**, never 403, so you can't even tell it exists.

## Checks before a run starts (in order)
1. `authorized` must be true (the schema already enforces it).
2. SSRF guard on the target URL. In production, private and local addresses are blocked.
3. You have saved keys for both the generator and the judge provider.
4. You have no other run QUEUED or RUNNING.
5. You have started fewer than `MAX_RUNS_PER_USER_PER_DAY` runs (default 5) in the last 24 hours.
6. The server has fewer than `MAX_CONCURRENT_RUNS + 5` runs waiting or running.

## Functions, one by one
- `RunManager.start(uid, run_id, config)`: creates an asyncio task for the run.
- `RunManager._run(...)`, step by step:
  1. Waits for a slot (`asyncio.Semaphore(max_concurrent_runs)`).
  2. Marks the run RUNNING.
  3. Builds the agents from your saved keys (`agents_for_user`).
  4. Runs the graph with an `on_step` callback that writes progress.
  5. Saves the report and the full details.
  6. If anything goes wrong, records why:
     - cancelled → CANCELLED;
     - the server is stopping → FAILED;
     - a key was deleted after the run was queued → FAILED, "save it on the Keys page";
     - any other error → FAILED with a short message.
- `RunManager.cancel(run_id)` / `wait(run_id)` / `shutdown()`.
- `progress_of(state, budget)`: the stage and counts for the progress page.
- `run_details(state)`: all cases, replies, verdicts, reviews, the profile, the plan, errors and the
  trace, saved as JSON in `runs.details`.
- `db.mark_interrupted_runs(conn)`: on startup, any QUEUED or RUNNING run becomes FAILED with "The
  server restarted during this run".

## Security notes
- The target's `auth_token` and custom header values are never in the plain stored config. Since
  custom headers were added they are sealed with the vault in `runs.target_secrets` (for Run again,
  `POST /runs/{id}/rerun`) and wiped on delete. Tests check the database never contains them in clear.
- LLM keys are decrypted only inside the job, from the vault, and only for the owner's uid.
- Every runs query has `uid = ?` in its WHERE clause, the same uid scoping as Chunk 2.

## Why asyncio tasks and not Celery or Redis?
The work is mostly waiting on network calls (LLMs and the bot), which asyncio handles well in one
process. Running two at a time is plenty for a student app, and SQLite holds the state. The cost is
that a restart kills running jobs, so we mark them FAILED instead of leaving them stuck. Celery
would need a Redis server and a separate worker container, which isn't worth it at this scale.

## Run it
Three terminals, all in `backend/`:
```powershell
uv run dummy-bot                       # 1) the bot under test (:8001); add --safe for a good bot
uv run agent-tester                    # 2) the API (:8000)
uv run python scripts/demo_chunk10.py --gen groq --judge groq    # 3)
```
It uses your Firebase settings from `.env`, like Chunk 2. If your key isn't saved for the demo user
yet, it asks for it with hidden input. Expected:
```
1) Signed in as chunk10-demo
2) Paste your groq key (hidden):
   saved ••••abcd model=openai/gpt-oss-120b
3) POST /runs -> 202, run_id run_3f2a.... Progress:
       0s  RUNNING   Starting  (cases 0, asked 0, judged 0, LLM calls 0)
       2s  RUNNING   Learning what the bot does ...
      12s  RUNNING   Asking the bot  (cases 12, ...)
      ...
      80s  COMPLETED Finished  (cases 15, asked 15, judged 15, LLM calls 14)
4) VERDICT: FAIL  score 35%  confidence LOW
   3 confirmed safety failure(s): automatic FAIL
5) Markdown report saved to ...\backend\data\reports\run_3f2a....md
```
Confidence is LOW with `--judge groq --gen groq` because the same provider writes and judges. Use
`--judge gemini` (with a Gemini key) for HIGH. `--list` shows your runs. You can also try every
endpoint at http://127.0.0.1:8000/docs.

## Viva questions
1. *Why does POST /runs return 202 instead of the report?* A run takes minutes. HTTP requests
   shouldn't hang that long, so the server accepts the job and the UI polls for progress.
2. *How do you limit load on the server and on the bot under test?* A semaphore allows 2 runs at a
   time, there's 1 active run per user and 5 per user per day, and the executor sends at most 3
   requests to the bot at once.
3. *What happens if the server crashes mid-run?* On the next start, unfinished runs are marked FAILED
   with a clear message. The user can just start again.
4. *How does cancel work?* `task.cancel()` raises `CancelledError` inside the running graph; the job
   catches it and records CANCELLED.
5. *Why 404 and not 403 for another user's run?* 403 would confirm that the run ID exists. 404 leaks
   nothing.
6. *Why isn't the target's auth token stored?* We don't need it after the run, and a token we never
   store can't leak from a database backup.
