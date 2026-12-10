# Agent Tester: High Level Design (HLD)

| | |
|---|---|
| Product | Agent Tester (Ashrei Tech) |
| Document | High Level Design |
| Version | 1.0 (API v0.4.0, scoring 2.1) |
| Date | 9 December 2026 |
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

    U -- "browser, HTTPS" --> AT
    U -- "sign-in pop-up" --> FB
    AT -- "verify ID tokens" --> FB
    AT -- "prompts with the user's own key" --> LLM
    AT -- "test questions (POST JSON)" --> TB
```

The user signs in with Firebase, brings their own LLM key, and points Agent Tester at a chatbot.
Agent Tester talks to the chatbot exactly like a normal client would (black box).

## 3. Container architecture

```mermaid
flowchart TB
    subgraph Browser
        UI["Next.js client pages<br/>React 19, Tailwind, three.js arena"]
        FBSDK["Firebase JS SDK"]
    end

    subgraph Vercel["Website (Vercel)"]
        NX["Next.js server<br/>/api/backend/[...path] proxy<br/>adds X-API-Key"]
    end

    subgraph Railway["Railway"]
        subgraph API["Backend service (private, 1 replica)"]
            FA["FastAPI app<br/>app-key gate, CORS, auth"]
            JQ["RunManager<br/>asyncio job queue"]
            LG["LangGraph supervisor<br/>+ 10 worker nodes"]
            CA["TTL caches"]
            VA["Key vault (Fernet)"]
        end
        DB[("SQLite WAL<br/>/data/app.db volume")]
        DEMO["Demo bot service<br/>/chat weak, /safe/chat safe"]
    end

    UI -- "fetch /api/backend/*<br/>Bearer ID token" --> NX
    UI --> FBSDK
    NX -- "HTTPS + X-API-Key" --> FA
    FA --> JQ --> LG
    LG --> CA
    FA --> VA
    FA --> DB
    JQ --> DB
    VA --> DB
    LG -- "HTTP POST" --> DEMO
    LG -- "HTTP POST" --> EXT["Any public chatbot"]
    LG -- "HTTPS" --> LLMs["LLM providers"]
    FA -- "verify token" --> FIRE["Firebase"]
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

## 4. Backend component view

```mermaid
flowchart LR
    subgraph APIPY["api.py"]
        R1["/auth, /me"]
        R2["/providers, /keys"]
        R3["/targets/check"]
        R4["/runs"]
        R5["/admin/*"]
    end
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

### 6.4 Scanning a repo (Chunk 13)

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
    J->>J: optional AI review, quotes checked; scoring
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
| Secrets | Fernet vault, `SecretStr`, masked keys, target token and custom headers stored only encrypted |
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
network (`ALLOW_LOCAL_TARGETS=true` only there).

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

## 10. Quality attributes

| Attribute | How the design achieves it |
|---|---|
| Termination | Budget (turns, calls, target attempts, deadline), step limit, recursion limit, every worker makes progress |
| Fault tolerance | Agents fall back (profile from description, default plan); missing verdicts become INCONCLUSIVE; failures recorded as `RunError` |
| Consistency under concurrency | First-write-wins reducers; WAL + autocommit |
| Performance | Parallel judges, 3 concurrent target requests, parallel rephrasing, caching, JSON-only fallback memo |
| Testability | Dependency injection: fake token verifier, fake LLM, in-memory transport, mock agent set |
| Observability | Node trace, progress counters, full `details` JSON per run, cache stats |

## 11. Constraints and future evolution

- **Scale-out**: move the queue to Redis and the database to Postgres; then add replicas.
- **Version 2**: GitHub agents (merge-conflict resolver, PR tester) plug into the same supervisor
  as new worker nodes.
- **Adapters**: WebSocket and messaging-platform targets behind the same `TargetConnector` interface.
