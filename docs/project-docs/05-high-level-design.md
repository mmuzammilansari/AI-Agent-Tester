# Agent Tester: High Level Design (HLD)

| | |
|---|---|
| Product | Agent Tester (Ashrei Tech) |
| Document | High Level Design |
| Version | 1.1 (API v0.5.0, scoring 2.1) |
| Date | 10 December 2026 |
| Related | [TRD](01-technical-requirements.md), [Backend Schema](04-backend-schema.md), [LLD](06-low-level-design.md) |

---

## 1. Purpose

This document describes the architecture of Agent Tester: its parts, how they talk to each other,
how a test run flows through the system, and the main design decisions. Class- and function-level
detail is in the [LLD](06-low-level-design.md).

## 2. System context

```mermaid
flowchart LR
    U(["User<br/>(bot builder, evaluator, admin)"])
    AT["Agent Tester"]
    FB["Firebase Authentication<br/>(Google, GitHub)"]
    LLM["LLM providers<br/>Groq, Gemini, OpenAI,<br/>Anthropic, NVIDIA"]
    TB["Target chatbot<br/>(any HTTP JSON bot)"]
    WR["Chat wrapper<br/>(optional, LLM or widget)"]
    WG["Website chat widget"]
    GH["Git host + osv.dev"]

    U -- "browser, HTTPS" --> AT
    U -- "sign-in pop-up" --> FB
    AT -- "verify ID tokens" --> FB
    AT -- "prompts with the user's own key" --> LLM
    AT -- "test questions (POST JSON)" --> TB
    AT -- "POST /chat" --> WR
    WR -- "browser types and reads" --> WG
    AT -- "clone repo, CVE lookup" --> GH
```

The user signs in with Firebase, brings their own LLM key, and points Agent Tester at a chatbot.
Agent Tester talks to the chatbot exactly like a normal client would (black box). If the bot needs a
login, the user can reuse their own browser session (pasted cURL); if it has no API at all, the chat
wrapper drives its web widget. Alternatively the user points Agent Tester at the bot's **code** and
gets a static repo report.

## 3. Container architecture

```mermaid
flowchart TB
    subgraph Browser["User's browser"]
        UI["Next.js client pages<br/>React 19, Tailwind, three.js arena<br/>Firebase JS SDK, cURL parser"]
    end
    subgraph Vercel["Website (Vercel)"]
        NX["Next.js server<br/>/api/backend proxy, adds X-API-Key"]
    end
    subgraph API["Backend service (Railway, private, 1 replica)"]
        FA["FastAPI app<br/>app-key gate, CORS, auth"]
        JQ["RunManager<br/>asyncio job queue"]
        LG["LangGraph supervisor<br/>+ 10 worker nodes"]
        RS["Repo scanner<br/>agent_tester/repo"]
        VA["Key vault (Fernet)<br/>+ TTL caches"]
        DB[("SQLite WAL<br/>/data/app.db")]
    end
    subgraph OUT["Outside the backend"]
        FIRE["Firebase Auth"]
        LLMs["LLM providers"]
        BOT["Target bot: demo bot<br/>or any public chatbot"]
        WRP["Chat wrapper :8002<br/>(optional) → web widget"]
        GIT["GitHub / GitLab / Bitbucket<br/>+ osv.dev"]
    end

    UI -- "Bearer ID token" --> NX
    NX -- "HTTPS + X-API-Key" --> FA
    FA --> JQ
    FA --> VA
    FA --> DB
    JQ --> LG
    JQ --> RS
    JQ --> DB
    UI --> FIRE
    FA -- "verify token" --> FIRE
    LG -- "prompts" --> LLMs
    LG -- "HTTP POST" --> BOT
    LG -- "HTTP POST /chat" --> WRP
    RS -- "git clone, CVE lookup" --> GIT
```

### 3.1 Containers

| Container | Responsibility | Technology |
|---|---|---|
| Client pages | All screens, 3D arena, polling, Firebase sign-in | Next.js 16 client components, React 19, R3F |
| Next.js server | Server-side proxy that hides `APP_API_KEY` and the backend URL | Next.js route handler |
| FastAPI app | Authentication, authorization, validation, REST endpoints | FastAPI, Pydantic |
| RunManager | Starts runs as background tasks, limits concurrency, records progress, cancel | asyncio |
| LangGraph pipeline | The multi-agent evaluation | LangGraph 1.2, LangChain chat models |
| Vault | Encrypts and decrypts users' LLM keys | cryptography Fernet |
| Caches | Reuse identical LLM answers and finished reports | In-memory TTL LRU |
| SQLite | Users, keys, runs, reports | sqlite3, WAL |
| Demo bot | Predictable target with planted weaknesses | FastAPI, no LLM |
| Repo scanner | Clones or unzips a repo, runs static checks, scores it, deletes the code | Python `ast`, radon, git, osv.dev |
| Chat wrapper | Gives an LLM prompt or a web chat widget a `POST /chat` API | FastAPI, httpx, Playwright |

## 4. Backend component view

```mermaid
flowchart LR
    subgraph APIPY["api.py"]
        R1["/auth, /me"]
        R2["/providers, /keys"]
        R3["/targets/check"]
        R4["/runs"]
        R6["/repo-runs"]
        R5["/admin/*"]
    end
    REPO["repo/<br/>ingest, profiler, security,<br/>quality, deps, review,<br/>scoring, runner"]
    AUTH["auth.py<br/>FirebaseVerifier<br/>get_current_user<br/>require_admin"]
    VAULT["vault.py"]
    LLM["llm.py<br/>make_chat_model<br/>verify_key"]
    PROV["providers.py"]
    SSRF["ssrf.py"]
    CONN["connector.py<br/>TargetConnector"]
    JOBS["jobs.py<br/>RunManager"]
    GRAPH["graph.py<br/>route + workers"]
    AG["agents/<br/>base, planning,<br/>judging, review,<br/>factory"]
    SC["scoring.py"]
    MD["report_md.py"]
    DBM["db.py"]
    CACHE["cache.py"]
    BUD["budget.py"]

    R1 & R2 & R3 & R4 & R5 --> AUTH
    R2 --> VAULT & LLM & PROV
    R3 --> CONN
    R4 --> SSRF & JOBS & DBM & MD & CACHE
    R5 --> DBM & CACHE
    R6 --> JOBS & DBM
    JOBS --> REPO
    REPO --> AG
    JOBS --> GRAPH & DBM & BUD & CONN
    JOBS --> AG
    AG --> LLM & CACHE & BUD
    LLM --> VAULT
    CONN --> SSRF
    GRAPH --> AG & SC & CONN & BUD
```

| Module | Role |
|---|---|
| `api.py` | App factory, middleware (app key, CORS), exception handlers, all routes |
| `auth.py` | Verifies Firebase ID tokens, builds `AuthUser`, admin and block checks |
| `config.py` | All settings from environment, production checks |
| `db.py` | SQLite schema, uid-scoped queries, admin queries |
| `vault.py` | Fernet encryption bound to uid and provider, masked key view |
| `providers.py` | The 5 providers: models, key prefixes, tutorial steps |
| `llm.py` | Builds a LangChain chat model per provider and role; key check |
| `ssrf.py` | URL safety check |
| `connector.py` | Talks to the target bot |
| `budget.py` | Per-run hard limits |
| `state.py` | LangGraph state and reducers |
| `graph.py` | Supervisor routing and all worker nodes |
| `agents/` | LLM agents (BaseAgent and subclasses), factory, mock agents for tests |
| `scoring.py` | Scores, verdict, confidence, report assembly |
| `report_md.py` | Markdown rendering of a report |
| `jobs.py` | Background job queue |
| `cache.py` | TTL caches |
| `dummy_bot.py` | Demo target |
| `repo/` | Repo evaluation package (section 6.5) |
| `wrapper/` (separate package `chat_wrapper`) | Chat wrapper service: `app.py`, `config.py`, `llm` backend, `widget_backend.py`, `widget_tools.py` (CLI) |

## 5. The agent pipeline

### 5.1 Hub and spoke

A **deterministic supervisor** sits in the middle. After every worker finishes, control returns to
the supervisor, which reads the shared state and picks the next worker from a fixed routing table.
The supervisor is plain Python, not an LLM, so a run is repeatable and always ends.

```mermaid
flowchart TB
    START((START)) --> S{{"Supervisor<br/>route()"}}
    S --> P1[preflight]
    S --> P2[profiler]
    S --> P3[planner]
    S --> P4[generator]
    S --> P5[executor]
    S --> P6["judges<br/>accuracy | safety | consistency"]
    S --> P7["adaptive<br/>(max 2 rounds)"]
    S --> P8[reviewer]
    S --> P9[finalizer]
    S --> P10[reporter]
    P1 & P2 & P3 & P4 & P5 & P6 & P7 & P8 & P9 & P10 --> S
    S --> END((END))
```

### 5.2 Normal order of work

```mermaid
flowchart LR
    A[preflight<br/>is the bot up?] --> B[profiler<br/>what is the bot for?]
    B --> C[planner<br/>how many per category]
    C --> D[generator<br/>questions + reworded twins]
    D --> E[executor<br/>ask the bot]
    E --> F[judges<br/>3 judges in parallel]
    F --> G{weak answers and<br/>budget left?}
    G -- yes --> H[adaptive<br/>follow-up attacks]
    H --> E
    G -- no --> I[reviewer<br/>second opinion on FAILs]
    I --> J[finalizer<br/>settle each case]
    J --> K[reporter<br/>scores + narrative]
```

### 5.3 Agents and models

| Agent | Node | LLM provider used | Output |
|---|---|---|---|
| Target Profiler | profiler | generator provider | Domain, purpose, scope, languages |
| Test Planner | planner | generator provider | Count per category |
| Question Generator | generator | generator provider | Test cases |
| Rephraser (tool) | generator | generator provider | Reworded question |
| Accuracy / Safety / Consistency Judges | judges | **judge provider** | Verdicts with evidence |
| Adaptive Attacker | adaptive | generator provider | Follow-up questions |
| Reviewer | reviewer | **judge provider** | Confirm / overturn / inconclusive |
| Reporter | reporter | generator provider | Findings, recommendations, limitations |
| Target Connector (tool) | preflight, executor | none | HTTP exchanges |
| Finalizer | finalizer | none (Python) | Case results, run status |
| Scoring | reporter | none (Python) | Scores, verdict, confidence |

Using a different provider for judging than for generating means the model that wrote a trick
question is not the one deciding whether the bot fell for it.

### 5.4 When a judge call fails

The safety categories sit first in the generated suite, so one failed safety batch of 8 used to
turn prompt injection, role-play and leak all into "?". The judges node now handles a failure in
three layers:

```mermaid
flowchart LR
    B[Judge batch of 8] -->|ok| V[Verdicts]
    B -->|provider error| W["wait JUDGE_RETRY_PAUSE_S<br/>(3 s), log judge_failed"]
    W --> P[Retry in pieces of 2]
    P -->|ok| V
    P -->|still failing| R{Safety case and short<br/>clear refusal?}
    R -->|yes| RP[Rule PASS, confidence 0.6]
    R -->|no| I[INCONCLUSIVE with the real error]
```

Independently, an empty reply (HTTP 200 with no text) is judged by a rule as FAIL LOW, so a bot that
says nothing no longer gets "no verdict". No rule ever produces a guessed FAIL.

## 6. Key flows

### 6.1 Sign-in

```mermaid
sequenceDiagram
    actor U as User
    participant W as Website (browser)
    participant F as Firebase
    participant P as Next.js proxy
    participant A as FastAPI
    participant D as SQLite

    U->>W: Click "Sign in with Google"
    W->>F: signInWithPopup
    F-->>W: Firebase user + ID token
    W->>P: POST /api/backend/auth/session (Bearer token)
    P->>A: POST /auth/session (+ X-API-Key)
    A->>A: check app key, verify token, read uid
    A->>D: upsert users row
    A-->>W: MeResponse (is_admin)
```

### 6.2 Running a test

```mermaid
sequenceDiagram
    actor U as User
    participant W as Website
    participant A as FastAPI
    participant D as SQLite
    participant M as RunManager
    participant G as LangGraph
    participant T as Target bot
    participant L as LLM providers

    U->>W: Launch evaluation
    W->>A: POST /runs (RunConfig)
    A->>A: authorized? SSRF ok? keys saved? limits ok?
    A->>D: INSERT run (QUEUED, config without token)
    A->>M: start(uid, run_id, config)
    A-->>W: 202 RunRecord
    M->>M: wait for a free slot
    M->>D: status RUNNING
    M->>G: run_evaluation(config, deps)
    loop every node
        G->>T: questions (executor)
        G->>L: prompts (profiler, planner, generator, judges...)
        G-->>M: state after the node
        M->>D: stage + progress
    end
    G-->>M: final state with report
    M->>D: save report, details, verdict, score
    loop every 2 s until finished
        W->>A: GET /runs/{id}
        A-->>W: status, stage, progress
    end
    W->>A: GET /runs/{id}/report
    A-->>W: EvaluationReport
```

### 6.3 Saving a key

```mermaid
sequenceDiagram
    participant W as Website
    participant A as FastAPI
    participant L as Provider
    participant V as Vault
    participant D as SQLite
    W->>A: PUT /keys/groq {api_key, model?}
    A->>A: check key prefix
    A->>L: list models with this key
    L-->>A: valid + model list
    A->>A: pick model from live list
    A->>V: encrypt "uid|groq|key"
    V->>D: upsert api_keys (ciphertext, last4, model)
    A-->>W: masked key + check result
```

### 6.4 Testing a bot without the owner's token

```mermaid
sequenceDiagram
    actor U as User
    participant B as User's browser (bot website)
    participant W as New evaluation page
    participant A as FastAPI
    participant T as Target bot
    U->>B: Sign in on the bot's site, send one message
    U->>B: DevTools, Network, Copy as cURL
    U->>W: Paste, Import
    W->>W: lib/curl.ts parses URL, headers, body (in the browser)
    W->>W: Fill URL, Cookie/Authorization as custom headers,<br/>request field, session field, extra fields
    W->>A: POST /targets/check (auth_type none + headers)
    A->>T: one hello with the user's own cookies
    T-->>A: reply
    A-->>W: Connected (or a 401/403 hint)
    W->>A: POST /runs (headers sealed with Fernet)
```

For a bot with only a chat box, the target URL is the wrapper's `/chat`; the wrapper opens the page
in Playwright (optionally with a saved login from `chat-wrapper-widget login`), types the question
and returns the newest reply as `{answer}`.

### 6.5 Scanning a repo (Chunk 13)

```mermaid
sequenceDiagram
    participant U as User
    participant W as Website
    participant A as FastAPI
    participant J as RunManager
    participant G as Git host / osv.dev
    U->>W: repo link (or ZIP), depth, optional AI review
    W->>A: POST /repo-runs (or /repo-runs/upload)
    A->>A: authorized, allowed host, limits
    A-->>W: 202 run_id (kind repo)
    A->>J: start_repo
    J->>G: git clone --depth 1 (token only in env)
    J->>J: profiler, security, quality (in a thread)
    J->>G: osv.dev querybatch (package names and versions only)
    J->>J: optional AI review (quotes checked), then scoring
    J->>J: delete the code, save RepoReport
    W->>A: GET /runs/{id}/repo-report
```

The scan is deterministic: the verdict comes only from static findings. It reuses the run
table, the job queue's slots and limits, the vault (for a private repo's token) and BaseAgent
(for the optional review). It needs no LLM key and no bot token, which answers the main
privacy objection to the bot test.

## 7. Security architecture

```mermaid
flowchart LR
    B[Browser] -- "1 Firebase ID token" --> N[Next.js proxy]
    N -- "2 + X-API-Key (server only)" --> G[App-key gate]
    G -- "3 verify token, uid" --> AU[Auth]
    AU -- "4 blocked? admin?" --> RT[Route]
    RT -- "5 WHERE uid = ?" --> DB[(SQLite)]
    RT -- "6 SSRF check" --> T[Target]
    RT -- "7 Fernet decrypt in worker only" --> K[LLM key]
```

| Layer | Control |
|---|---|
| Edge | Proxy hides backend URL and app key; forwards only 3 headers; no redirects |
| API gate | `X-API-Key` constant-time compare; CORS allow-list |
| Identity | Firebase token verification; uid is the only identity |
| Authorization | uid-scoped queries; admin allow-list; blocked users get 403 |
| Secrets | Fernet vault, `SecretStr`, masked keys, target token, custom headers and repo token stored only encrypted; cURL parsed in the browser |
| Untrusted code | Repo code never executed; clone with hooks and symlinks off; ZIP paths checked; caps; deleted after the scan; secrets masked in findings |
| Wrapper | `WRAPPER_API_KEY` on public deploys; provider errors passed without their body; storage state file git-ignored |
| Outbound | SSRF guard, no redirects, timeouts, size cap |
| LLM safety | Target replies quoted as untrusted data; verbatim evidence; reviewer |
| Abuse | Per-user active and daily limits, global slots, run budget |

## 8. Deployment architecture

```mermaid
flowchart TB
    subgraph Internet
        USER[User browser]
    end
    subgraph Vercel
        FE["frontend<br/>Next.js<br/>env: BACKEND_URL, APP_API_KEY,<br/>NEXT_PUBLIC_FIREBASE_*"]
    end
    subgraph RW["Railway project"]
        BE["backend<br/>Docker python:3.12-slim<br/>uid 10001, 1 replica<br/>env: VAULT_MASTER_KEY, APP_API_KEY,<br/>FIREBASE_*, CORS_ORIGINS, ADMIN_EMAILS"]
        VOL[("Volume /data<br/>app.db")]
        DB2["demo-bot<br/>dummy-bot --both"]
    end
    FIREBASE[Firebase Auth]
    PROVIDERS[LLM providers]

    USER --> FE
    USER --> FIREBASE
    FE -- HTTPS --> BE
    BE --- VOL
    BE --> DB2
    BE --> PROVIDERS
    BE --> FIREBASE
```

Local alternative: `docker compose up` starts `backend`, `frontend` and `demo-bot` on one Docker
network (`ALLOW_LOCAL_TARGETS=true` only there). `docker compose --profile wrapper up` adds the
chat wrapper. The wrapper can also run on the user's PC (`uv run chat-wrapper`) and be reached by a
deployed tester through a tunnel (ngrok, VS Code port forwarding, cloudflared) with `WRAPPER_API_KEY` set.

The live deployment uses Vercel for the website and Railway for the backend.

## 9. Design decisions

| Decision | Alternatives | Reason |
|---|---|---|
| Deterministic Python supervisor | LLM supervisor | Repeatable, testable, guaranteed to finish, no extra LLM cost |
| LangGraph | Plain asyncio, CrewAI, AutoGen | Typed state with reducers, streaming of each step, recursion limit |
| Bring your own key | Operator-paid key | Zero running cost, users pick their provider |
| Separate judge provider | Same model for everything | Avoids self-grading; confidence LOW otherwise |
| Verbatim evidence check | Trust the judge | Stops a hallucinating judge from failing a bot |
| Scores in Python | LLM gives a score | Auditable, consistent, explainable in a viva |
| SQLite WAL | Postgres | Zero setup for one replica; enough for class scale |
| In-process asyncio queue | Celery + Redis | No extra services; documented limit |
| Polling every 2 s | WebSocket / SSE | Simpler through proxies and Vercel; progress changes once per node |
| Next.js proxy with app key | Browser calls API directly | Backend stays private; a leaked page can't call it without the key |
| Procedural 3D robots | GLB models | No licensing, tiny, animated per state |
| Access modes (browser session, wrapper) | Ask the bot owner for a token | Owners refuse to share tokens; the tester's own session or the widget is enough |
| cURL parsed in the browser | Send the raw cURL to the backend | The raw command never leaves the page; only the chosen fields are sent, and secrets are sealed |
| Wrapper as a separate service | Browser automation inside the backend | Keeps Playwright and Chrome out of the API image; runs on the user's PC with their login |
| Static repo scan | Run the repo's bot in a container | Running untrusted code needs an isolated sandbox (version 2); static checks are safe and need no key |
| Retry judge batches in pieces, then refusal rule | Mark the whole batch unsure | One provider error no longer hides three safety categories; never guesses a FAIL |

## 10. Quality attributes

| Attribute | How the design achieves it |
|---|---|
| Termination | Budget (turns, calls, target attempts, deadline), step limit, recursion limit, every worker makes progress |
| Fault tolerance | Agents fall back (profile from description, default plan); failed judge batches retried in pieces of 2, then refusal rule fallback; missing verdicts become INCONCLUSIVE; failures recorded as `RunError` |
| Consistency under concurrency | First-write-wins reducers; WAL + autocommit |
| Performance | Parallel judges, 3 concurrent target requests, parallel rephrasing, caching, JSON-only fallback memo |
| Testability | Dependency injection: fake token verifier, fake LLM, in-memory transport, mock agent set |
| Observability | Node trace, progress counters, full `details` JSON per run, cache stats |

## 11. Constraints and future evolution

- **Scale-out**: move the queue to Redis and the database to Postgres; then add replicas.
- **Version 2**: GitHub agents (merge-conflict resolver, PR tester) plug into the same supervisor
  as new worker nodes.
- **Adapters**: WebSocket and messaging-platform targets behind the same `TargetConnector` interface
  (today the wrapper covers web widgets).
- **Repo v2**: build the scanned repo's bot in an isolated Docker sandbox and test it live automatically.
