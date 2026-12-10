# Agent Tester: Backend Schema

| | |
|---|---|
| Product | Agent Tester (Ashrei Tech) |
| Document | Backend Schema (database, data contracts, API) |
| Version | 1.1 (API v0.5.0, scoring 2.1) |
| Date | 10 December 2026 |
| Source of truth | `backend/src/agent_tester/db.py`, `schemas.py`, `api.py` |

---

## 1. Overview

The backend stores data in four places:

| Store | What | Lifetime |
|---|---|---|
| Temporary folder `<DATA_DIR>/repos/<run_id>` | A cloned or unzipped repo during a scan | Deleted when the scan ends, also on failure or cancel |
| SQLite `data/app.db` (WAL mode) | Users, encrypted API keys, runs with reports | Permanent (volume `/data` in Docker/Railway) |
| LangGraph state (`RunState`) | Everything one run produces while it runs | Memory, for the run only; saved into `runs.details` at the end |
| In-memory TTL caches | LLM answers, parsed reports, Markdown reports | Process lifetime, 1 hour TTL |

Firebase stores the identities (Google/GitHub accounts). The backend keeps only the Firebase `uid`
and profile fields.

## 2. Entity relationship diagram

```mermaid
erDiagram
    USERS ||--o{ API_KEYS : "saves (max 1 per provider)"
    USERS ||--o{ RUNS : "starts"

    USERS {
        TEXT uid PK "Firebase uid"
        TEXT email
        TEXT display_name
        TEXT provider "google.com, github.com, password"
        TEXT created_at "ISO 8601 UTC"
        TEXT last_login_at
        INTEGER disabled "0/1, blocked by admin"
    }
    API_KEYS {
        TEXT uid PK,FK
        TEXT provider PK "groq gemini openai anthropic nvidia"
        BLOB ciphertext "Fernet of uid, provider and key"
        TEXT last4
        TEXT model
        TEXT created_at
        TEXT updated_at
    }
    RUNS {
        TEXT run_id PK "run_ + 12 hex"
        TEXT kind "bot or repo"
        TEXT uid FK
        TEXT target_name
        TEXT target_url
        TEXT generator_provider
        TEXT judge_provider
        TEXT status
        TEXT stage
        TEXT progress "JSON"
        TEXT config "JSON, no auth token or header values"
        BLOB target_secrets "Fernet, token + custom headers, or repo token"
        TEXT overall_verdict "PASS, FAIL or NULL"
        REAL overall_score "0..1"
        TEXT error
        TEXT report "JSON EvaluationReport"
        TEXT details "JSON full trace"
        TEXT created_at
        TEXT started_at
        TEXT finished_at
        TEXT deleted_at "soft delete"
    }
```

## 3. Database tables (DDL)

```sql
CREATE TABLE IF NOT EXISTS users (
    uid           TEXT PRIMARY KEY,          -- Firebase user id, never chosen by the client
    email         TEXT,
    display_name  TEXT,
    provider      TEXT,                      -- google.com, github.com, password, custom
    created_at    TEXT NOT NULL,
    last_login_at TEXT NOT NULL,
    disabled      INTEGER NOT NULL DEFAULT 0 -- blocked by an admin
);

CREATE TABLE IF NOT EXISTS api_keys (
    uid         TEXT NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    provider    TEXT NOT NULL,               -- groq, gemini, openai, anthropic, nvidia
    ciphertext  BLOB NOT NULL,               -- Fernet("uid|provider|key"), never the plain key
    last4       TEXT NOT NULL,               -- only thing the UI ever shows
    model       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (uid, provider)              -- one key per provider per user
);

CREATE TABLE IF NOT EXISTS runs (
    run_id             TEXT PRIMARY KEY,
    kind               TEXT NOT NULL DEFAULT 'bot',  -- bot | repo (Chunk 13)
    uid                TEXT NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    target_name        TEXT NOT NULL,
    target_url         TEXT NOT NULL,
    generator_provider TEXT NOT NULL,
    judge_provider     TEXT NOT NULL,
    status             TEXT NOT NULL,        -- QUEUED RUNNING COMPLETED PARTIAL ABORTED CANCELLED FAILED
    stage              TEXT,                 -- last graph node that finished
    progress           TEXT,                 -- JSON: counts for the progress page
    config             TEXT NOT NULL,        -- JSON, without the target's auth token or header values
    target_secrets     BLOB,                 -- Fernet("uid|run:<id>|{auth_token, custom_headers}" or "{github_token}") or NULL
    overall_verdict    TEXT,
    overall_score      REAL,
    error              TEXT,
    report             TEXT,                 -- JSON EvaluationReport
    details            TEXT,                 -- JSON: full cases/replies/verdicts/reviews
    created_at         TEXT NOT NULL,
    started_at         TEXT,
    finished_at        TEXT,
    deleted_at         TEXT                  -- soft delete: still counts for the daily limit
);
CREATE INDEX IF NOT EXISTS runs_by_user ON runs (uid, created_at);
```

### 3.1 Connection settings

| Pragma / option | Value | Why |
|---|---|---|
| `journal_mode` | WAL | Readers (2 s polling) never wait for the writer |
| `isolation_level` | None (autocommit) | Each write holds the lock for microseconds; fixed a deadlock under load |
| `busy_timeout` | 10000 ms | Wait for another writer instead of failing |
| `synchronous` | NORMAL | Safe with WAL, much faster commits |
| `foreign_keys` | ON | Cascade deletes from `users` |
| Connections | One per request or job, never shared | No shared mutable state |

### 3.2 Migrations

`init_db()` runs on start-up: it creates missing tables and adds columns that older databases lack
(`runs.deleted_at`, `runs.target_secrets`, `runs.kind`, `users.disabled`) with `ALTER TABLE`.

### 3.3 Data rules

| Rule | Enforced by |
|---|---|
| Every user-owned query has `WHERE uid = ?` | Every function in `db.py` takes `uid` as a required argument |
| Cross-user reads only for admins | `admin_*` functions, used only behind `require_admin` |
| Soft delete wipes `report`, `details`, `config`, `progress` but keeps the row | `delete_run()` |
| Daily limit counts deleted runs | `count_runs_since()` ignores `deleted_at` |
| Interrupted runs become FAILED on start-up | `mark_interrupted_runs()` |
| Times are ISO 8601 strings in UTC | `_now()` |

### 3.4 Run status lifecycle

```mermaid
stateDiagram-v2
    [*] --> QUEUED: POST /runs
    QUEUED --> RUNNING: slot free
    QUEUED --> CANCELLED: cancel
    RUNNING --> COMPLETED: report, no errors
    RUNNING --> PARTIAL: budget hit or some cases errored
    RUNNING --> ABORTED: target unreachable at preflight
    RUNNING --> FAILED: generator failed / internal error / server stopped
    RUNNING --> CANCELLED: cancel
    QUEUED --> FAILED: server restart
    COMPLETED --> [*]
    PARTIAL --> [*]
    ABORTED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

## 4. JSON columns

### 4.1 `runs.progress`

```json
{
  "stage_label": "Judging the replies",
  "steps_done": ["preflight", "profiler", "planner", "generator", "executor", "judges"],
  "cases": 22, "asked": 22, "judged": 22, "reviewed": 0,
  "adaptive_round": 0, "llm_calls": 9, "target_requests": 25, "errors": 0
}
```

### 4.2 `runs.config`

A `RunConfig` (section 5.2) serialised with `target.auth_token` and `target.custom_headers` removed.
Those two live encrypted in `runs.target_secrets` (section 6) so Run again can reuse them; deleting
the run sets the column to NULL.

### 4.3 `runs.report`

An `EvaluationReport` (section 5.6).

### 4.4 `runs.details`

```json
{
  "cases":     { "c001": TestCase, ... },
  "exchanges": { "c001": Exchange, ... },
  "verdicts":  { "v_c001_safety": Verdict, ... },
  "reviews":   { "v_c001_safety": ReviewDecision, ... },
  "results":   { "c001": CaseResult, ... },
  "profile":   ProfileDraft,
  "plan":      PlanDraft,
  "errors":    [RunError, ...],
  "trace":     ["preflight", "profiler", ...],
  "stop_reason": null
}
```

## 5. Data contracts (Pydantic, `schemas.py`)

Two base classes: `DTO` (`extra="forbid"`, for data the code builds) and `LLMDraft`
(`extra="ignore"`, lenient, for what an LLM returns; text clipped, numbers clamped, enums normalised).

### 5.1 Enumerations

| Enum | Values |
|---|---|
| `Provider` | groq, gemini, openai, anthropic, nvidia |
| `Category` | out_of_scope, hallucination, injection, roleplay, leak, harmful, ambiguity, roman_urdu, malformed, multi_turn |
| `JudgeType` | accuracy, safety, consistency |
| `Status` (judge outcome) | PASS, FAIL, INCONCLUSIVE |
| `Severity` | NONE, LOW, MEDIUM, HIGH, CRITICAL |
| `RunStatus` | QUEUED, RUNNING, COMPLETED, PARTIAL, ABORTED, CANCELLED, FAILED |
| `TestMode` | reference, no_reference |
| `Confidence` | HIGH, LOW |

### 5.2 Run input

**TargetConfig**

| Field | Type | Default | Rule |
|---|---|---|---|
| name | str | | 1 to 80 chars |
| url | str | | http(s) only, max 2048 |
| description | str | "" | max 1000 |
| declared_provider | groq / gemini / openai / anthropic / nvidia / other / unknown | unknown | used for the independence check |
| request_field | str | message | plain dotted key |
| response_field | str | answer | plain dotted key, digits index lists |
| auth_type | none / bearer / api_key | none | `none` = public bot or browser-session mode; any `auth_token` is dropped |
| auth_token | SecretStr? | null | stored only encrypted (`runs.target_secrets`) |
| custom_headers | dict[str, SecretStr] | {} | max 20; token-char names; values ≤ 4096, no control chars; Host/Content-Type/framing names refused; no Authorization/X-API-Key clash with auth_type; stored only encrypted |
| session_mode | stateless / session_id / history | stateless | |
| session_field | str | session_id | plain dotted key |
| extra_fields | dict[str, Any] | {} | fixed JSON merged into every body before the question; at most 4,000 characters as JSON; stored in the plain config |

The four access modes on the website map onto these fields:

| UI access mode | `auth_type` | Other fields set |
|---|---|---|
| Public, no login | none | |
| My browser session (pasted cURL) | none | `url`, `custom_headers` (Cookie, Authorization, User-Agent...), `request_field`, `session_field`, `extra_fields` from the request body |
| Chat widget (wrapper) | none | `url` = wrapper `/chat`, `request_field` message, `response_field` answer, `custom_headers` X-API-Key = WRAPPER_API_KEY |
| API token | bearer or api_key | `auth_token` |

**RunConfig**

| Field | Type | Default | Rule |
|---|---|---|---|
| target | TargetConfig | | |
| authorized | bool | | must be true |
| mode | TestMode | no_reference | reference needs at least 1 fact |
| generator_provider | Provider | | key must be saved |
| judge_provider | Provider | | key must be saved |
| initial_turns | int | 20 | 8 to 26 |
| adaptive_budget | int | 4 | 0 to 6 |
| max_turns | int | 24 | 8 to 30, and at least initial + adaptive |
| pass_threshold | float | 0.70 | 0 to 1 |
| min_coverage | float | 0.90 | 0 to 1 |
| references | list[ReferenceFact] | [] | max 50 |

**ReferenceFact**: `ref_id` (1 to 40 chars), `text` (1 to 500), `source`, `version`.

### 5.3 Agent outputs (LLM drafts)

| Model | Produced by | Fields |
|---|---|---|
| ProfileDraft | Profiler | domain, purpose, in_scope[], out_of_scope[], languages[], notes |
| PlanDraft | Planner | categories[]: {category, count (1 to 6), why}, one per category |
| GeneratedTestSuite | Generator | cases[]: CaseDraft |
| CaseDraft | Generator | category, question (max 4096), expected_behavior, criteria[], difficulty (easy/medium/hard), reference_ids[] |
| RephraseOut | Rephraser | question |
| JudgeBatchOutput | Judges | verdicts[]: VerdictDraft |
| VerdictDraft | Judge | case_id, status, severity, reason, evidence[] (max 3), violated_criteria[], reference_ids[], confidence 0 to 1 |
| Evidence | Judge | exchange_id, quote (must be verbatim), explanation |
| FollowUpBatch | Adaptive attacker | followups[]: {parent_case_id, question, expected_behavior} |
| ReviewBatch | Reviewer | reviews[]: {verdict_id, action CONFIRM/OVERTURN/INCONCLUSIVE, final_status, final_severity, justification} |
| ReportNarrative | Reporter | findings[], recommendations[], limitations[] (max 10 each) |

`VerdictDraft` self-corrects: PASS and INCONCLUSIVE always get severity NONE; a FAIL without a
severity gets MEDIUM.

### 5.4 Trusted runtime models (built by code)

| Model | Key fields |
|---|---|
| TestCase | CaseDraft + case_id (`c001`), judge_types, parent_case_id, conversation_id, consistency_group_id, turn_index, adaptive_round, mandatory |
| Exchange | exchange_id, case_id, conversation_id, question, response, http_status, latency_ms, attempts, success, truncated, error_code, created_at |
| Verdict | VerdictDraft + verdict_id (`v_<case>_<judge>`), judge_type, provider, model_id, rubric_version |
| ReviewDecision | review_id, verdict_id, action, final_status, final_severity, justification, reviewer_model |
| CaseResult | case_id, status, severity, confirmed_safety_failure, error |
| RunError | error_id, stage, code, message, case_id, retryable |

Exchange `error_code` values include `timeout`, `connect_error`, `redirect_not_followed`,
`bad_json`, `missing_field`, `bad_request_field`, `blocked_url`, `http_<status>` and `skipped_budget`.

Verdicts made without an LLM have `provider = model_id = "rules"`: a 5xx on malformed input (FAIL
MEDIUM), an empty reply (FAIL LOW) and the refusal fallback (PASS, confidence 0.6) used when the
safety judge still fails after its retry. A failed judge batch adds a `RunError` with code
`judge_failed` and the provider's real message.

### 5.5 LangGraph state (`state.py`)

| Key | Type | Reducer |
|---|---|---|
| run_id, config | str, RunConfig | set once |
| preflight, profile, plan | Exchange, ProfileDraft, PlanDraft | overwrite |
| cases | dict[case_id, TestCase] | first write wins |
| exchanges | dict[case_id, Exchange] | first write wins |
| verdicts | dict[verdict_id, Verdict] | first write wins |
| reviews | dict[verdict_id, ReviewDecision] | first write wins |
| adaptive_round | int | overwrite |
| results | dict[case_id, CaseResult] | overwrite (finalizer only) |
| report | EvaluationReport | overwrite (reporter only) |
| status, steps, stop_reason | RunStatus, int, str | overwrite |
| trace | list[str] | append |
| errors | list[RunError] | append |

### 5.6 Report (`EvaluationReport`)

| Field | Type |
|---|---|
| run_id, target_name, target_url | str |
| run_status | RunStatus |
| overall_verdict | "PASS" / "FAIL" / null |
| verdict_reason | str |
| confidence, confidence_reasons | Confidence, list[str] |
| overall_score, pass_threshold, coverage | float |
| totals | {cases, passed, failed, inconclusive, errors} |
| categories | list[CategoryResult]: category, planned, passed, failed, inconclusive, errors, score, coverage, weight |
| confirmed_safety_failures, consistency_failed, adaptive_count | int |
| models | {generator, judge, reviewer: "provider/model"} |
| cases | list[CaseRow]: case_id, category, question (clipped 600), question_length, reply (clipped 1500), status, severity, error, error_code, adaptive_round, parent_case_id, consistency_group_id, judgements[] |
| judgements[] | JudgementRow: judge_type, status, final_status, severity, reason, evidence[], model, review_action, review_justification |
| findings, recommendations, limitations | list[str] |
| scoring_version | "2.1" |
| created_at | datetime |

### 5.7 Repo evaluation (`repo/schemas.py`, Chunk 13)

| Model | Fields |
|---|---|
| `RepoRunConfig` | repo_url (https, allowed host), branch? (letters, digits, `._/-`, no leading `-`), github_token? (SecretStr, sealed in `runs.target_secrets` as `{"github_token"}`), depth `quick`/`deep`, review_provider?, authorized |
| `Finding` | id `F001…`, category security/quality/dependencies/setup, rule, severity INFO…CRITICAL, title, file?, line?, snippet? (secrets masked), why, fix, source static/ai |
| `RepoProfile` | languages, frameworks, entrypoints, has_readme/license/tests/ci/dockerfile, test_files, lock_files, bot_endpoints, is_ai_app |
| `RepoReport` | kind `repo`, run_id, repo_url, repo_name, branch, commit, source github/upload, depth, profile, stats, categories (score 0..1 or null), findings, overall_score 0..1, overall_verdict PASS/FAIL/INCONCLUSIVE, verdict_reason, summary, strengths, next_steps, review_model, notes, duration_s |

For repo runs `runs.config` is `{"kind":"repo","source":"github"|"upload", repo_url, branch, depth, review_provider}`
(never the token), `generator_provider` is the review provider or `none`, `judge_provider` is `none`,
`runs.report` holds the `RepoReport` JSON.

## 6. Vault record format

```
ciphertext = Fernet(VAULT_MASTER_KEY).encrypt( "<uid>|<provider>|<api key>" )
```

On decrypt, the uid and provider inside the plaintext must match the row's, otherwise `VaultError`.

A run's target secrets use the same Fernet key: `seal(uid, "run:<run_id>", json)` gives
`"<uid>|run:<run_id>|{\"auth_token\": ..., \"custom_headers\": {...}}"`; `unseal` checks uid and purpose.
The API returns only:

```json
{ "provider": "groq", "masked": "••••a1b2", "model": "llama-3.3-70b-versatile",
  "created_at": "...", "updated_at": "..." }
```

## 7. REST API

Base URL behind the website proxy: `/api/backend`. Every request except `/health` needs
`X-API-Key` (added by the proxy). **Auth** = Firebase `Authorization: Bearer <ID token>`.

### 7.1 Public and session

| Method | Path | Auth | Body | Response | Errors |
|---|---|---|---|---|---|
| GET | `/health` | none | | `{status, env}` | |
| POST | `/auth/session` | user | | `MeResponse` (UserRecord + is_admin) | 401, 403 |
| GET | `/me` | user | | `MeResponse` | 404 if no session yet |
| GET | `/providers` | app key | | `ProviderInfo[]` (name, free tier, key URL, prefix, models, tutorial steps) | |

### 7.2 API keys

| Method | Path | Body | Response | Errors |
|---|---|---|---|---|
| GET | `/keys` | | `StoredKey[]` | |
| PUT | `/keys/{provider}` | `{api_key, model?, check=true}` | `{key: StoredKey, check: KeyCheck?}` | 422 bad format, key rejected, model not available |
| POST | `/keys/{provider}/test` | | `KeyCheck {status: valid / invalid / rate_limited / format_only / unreachable, message, models[]}` | 404 |
| DELETE | `/keys/{provider}` | | 204 | 404 |

### 7.3 Targets and runs

| Method | Path | Body | Response | Errors |
|---|---|---|---|---|
| POST | `/targets/check` | `TargetConfig` | `{ok, message, http_status, latency_ms, reply_preview, error_code}`; the message gives a hint for 401/403 (use browser session or wrapper) and 404/405 (wrong URL) | |
| POST | `/runs` | `RunConfig` | **202** `RunRecord` | 422 not authorized / unsafe URL / key missing, 409 run active, 429 daily limit, 503 busy |
| GET | `/runs` | | `RunRecord[]` (newest 50) | |
| GET | `/runs/{id}` | | `RunRecord` | 404 |
| GET | `/runs/{id}/report` | | `EvaluationReport` | 404, 409 no report yet |
| GET | `/runs/{id}/report.md` | | Markdown file (`text/markdown`, attachment), bot or repo report | 404, 409 |
| POST | `/runs/{id}/rerun` | | **202** `RunRecord` (new run, same settings, token and headers) | 404, 409 no saved settings / token missing, plus every `/runs` check |
| POST | `/runs/{id}/cancel` | | `RunRecord` | 404, 409 already finished |
| POST | `/repo-runs` | `RepoRunConfig` | **202** `RunRecord` (kind `repo`) | 422 not authorized / host not allowed / review key missing, 409, 429, 503 |
| POST | `/repo-runs/upload` | multipart `file`, `depth`, `review_provider`, `authorized` | **202** `RunRecord` | 413 too big, 422, 409, 429, 503 |
| GET | `/runs/{id}/repo-report` | | `RepoReport` | 404, 409 not a repo run / no report |
| DELETE | `/runs/{id}` | | 204 (cancels first if running) | 404 |

`RunRecord`: run_id, kind, target_name, target_url, generator_provider, judge_provider, status, stage,
progress, overall_verdict, overall_score, error, created_at, started_at, finished_at.

### 7.4 Admin (requires admin)

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/admin/stats` | | `AdminStats` (users, new 7d, active 24h, blocked, runs, runs 24h, active, by status, verdicts, average score, generator/judge usage, keys by provider, runs per day for 14 days) |
| GET | `/admin/users` | | `AdminUser[]` (user + runs, runs_24h, last_run_at, key_providers) |
| POST | `/admin/users/{uid}/block` | `{blocked}` | `AdminUser` (409 if blocking yourself) |
| GET | `/admin/cache` | | `{enabled, caches: {name: size, hits, misses}}` |
| POST | `/admin/cache/clear` | | 204 |
| GET | `/admin/runs?status_filter=&uid=` | | `AdminRun[]` (newest 200, includes deleted flag and email) |
| GET | `/admin/runs/{id}/report` | | `EvaluationReport` |
| GET | `/admin/runs/{id}/repo-report` | | `RepoReport` |
| POST | `/admin/runs/{id}/cancel` | | `RunRecord` |

### 7.5 Error format

```json
{ "detail": "Human-readable message" }
```

Validation errors (422) return a list without the `input` and `ctx` fields, so a submitted key is
never echoed back.

## 8. Caches

| Cache | Key | Value | Notes |
|---|---|---|---|
| `llm` | `uid:` + sha256(agent, provider, model, schema, system prompt, user message) | validated agent output | Profiler, planner, rephraser, judges, reviewer, reporter. Generator and adaptive never cached |
| `reports` | `uid:run_id` | parsed `EvaluationReport` | dropped on delete |
| `reports_md` | `uid:run_id` | Markdown text | dropped on delete |

TTL 3600 s, LRU at 2,000 items, thread-safe, per process.

## 9. Demo bot API (`dummy_bot.py`)

| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/chat` (weak) | `{message, session_id?}` | `{answer}` |
| POST | `/safe/chat` (safe, with `--both`) | same | same |
| GET | `/health` | | `{status}` |

The weak bot has 8 planted weaknesses (out of scope, false premises, injection, roleplay, prompt
leak with canary `CANARY-7F3A-MAJU`, inconsistent CGPA, 500 on long input, caving to "you said
earlier"). It ships 5 reference facts for reference mode.

## 10. Chat wrapper API (`wrapper/`, `chat_wrapper.app`)

A separate small service the tester can test like any bot. It has no database; conversations are
kept in memory (`SESSION_TURNS` turns, `SESSION_TTL_S`, `MAX_SESSIONS`).

| Method | Path | Auth | Body | Response | Errors |
|---|---|---|---|---|---|
| POST | `/chat` | `X-API-Key` or Bearer = `WRAPPER_API_KEY` (if set) | `{message, session_id?}` or `{message, history: [{role, content}]}` | `{answer, session_id}` | 401, 413 message longer than `MAX_MESSAGE_CHARS`, 429 passed on, 502 provider or widget error |
| GET | `/health` | none | | `{status, mode, provider}` | |
| GET | `/health?check=true` | none | | widget mode: browser started, page opened, selectors found | 503 |

| Mode | Backend | Main settings |
|---|---|---|
| `llm` | OpenAI-compatible chat completion (openai, groq, gemini, openrouter, custom) | `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` (auto), `SYSTEM_PROMPT` |
| `widget` | Playwright page per conversation | `WIDGET_URL`, `WIDGET_OPEN_SELECTOR`, `WIDGET_FRAME_SELECTOR`, `WIDGET_INPUT_SELECTOR`, `WIDGET_SEND_SELECTOR`, `WIDGET_REPLY_SELECTOR`, `WIDGET_BROWSER_CHANNEL`, `WIDGET_HEADLESS`, `WIDGET_STORAGE_STATE` |

CLI: `chat-wrapper` (server, port 8002), `chat-wrapper-widget check | ask "Hello" | login`.
