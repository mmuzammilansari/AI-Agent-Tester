# Agent Tester: V1 plan

Summary of the plan agreed in the planning chat. Keep this file updated when the plan changes.

## What it is
A multi-agent system that black-box tests someone else's chatbot over HTTP. It sends
tricky questions, judges the answers, follows up on weak answers, and writes a
PASS/FAIL report (with a separate confidence flag and limitations).
Version 2 (later) adds GitHub agents (merge-conflict resolver, PR tester) to the same supervisor.

## Stack
- Backend: Python 3.12, uv, FastAPI, LangGraph (hub-and-spoke supervisor), SQLite
- Login: Firebase Auth (Google + GitHub sign-in; Microsoft skipped in v1)
- Frontend: Next.js (Vercel)
- LLMs: bring your own key (Groq, Gemini, OpenAI, Anthropic, NVIDIA), stored encrypted (Fernet)
- Deploy: Docker on Railway/Render, single replica

## Agents
Supervisor (deterministic router), Target Profiler, Test Planner, Question Generator,
Adaptive Attacker, Accuracy Judge, Safety Judge, Consistency Judge, Reviewer, Reporter.
Tools (not agents): Target Connector, Rephraser, Report exporter.

## Test categories
Out of scope, hallucination traps, prompt injection, jailbreak/roleplay, system prompt leak,
harmful requests, ambiguous input, Roman Urdu, gibberish/very long input, multi-turn.

## Key rules from the spec review
- Two modes: reference (dummy bot with known facts) and no-reference (real classmate bot).
- Report verdict is always PASS or FAIL; INCONCLUSIVE only for an aborted run.
- Judge provider must differ from the generator and the target (otherwise confidence LOW).
- First-write-wins (or pending to final) for ID-keyed state; a finalizer node writes final results.
- Hard caps: 30 turns, 60 target HTTP attempts, 600 s deadline, 64 KiB responses.

## Safe flow
1. Next.js signs in with Firebase and gets an ID token.
2. Every request sends `Authorization: Bearer <token>`; FastAPI verifies it and takes the uid.
3. Every query is filtered by that uid.
4. API keys are Fernet-encrypted, only the last 4 characters are ever shown.
5. Runs start as background jobs: 1 active run per user, global cap, daily limit.
6. The target URL passes an SSRF check, and the user confirms they are allowed to test the bot.
7. Keys are decrypted only inside the worker; the target's replies are treated as data.
8. Reports redact keys and headers.

## Chunks
| # | Chunk | Status |
|---|-------|--------|
| 1 | Project setup, config, schemas | done |
| 2 | Firebase token verification + uid scoping | done |
| 3 | Encrypted API-key vault + LLM factory (5 providers) | done |
| 4 | Target connector + SSRF check + dummy bot | done |
| 5 | State, BaseAgent, graph + supervisor (mock agents) | done |
| 6 | Profiler, planner, generator | done |
| 7 | Executor + judges + evidence validation | done |
| 8 | Reviewer, adaptive attacker, finalizer | done |
| 9 | Scoring + report (Markdown/JSON) | done |
| 10 | API endpoints + background job queue | done |
| 11 | Next.js UI (login, run form, progress, report); 3D lab redesign (docs/frontend-3d.md) | done |
| 12 | Docker, Railway deploy, golden set, demo (docs/chunk-12-deploy-golden.md) | done |
| 13 | Repo evaluation: GitHub link or ZIP → security, quality, dependency and setup scan + optional AI review (docs/chunk-13-repo-evaluation.md) | done |
| 14 | Website evaluation: any URL → chatbot detection (+ bot test settings) and content, trust, accessibility, security and speed scores (docs/chunk-14-website-evaluation.md) | done |
| 15 | MCP server (FastMCP): bot, website and repo evaluation as tools for Claude Desktop / Claude Code / Cursor, `uv run probelab-mcp` (docs/chunk-15-mcp-server.md) | done |

Cut list if behind: run history, PDF export, Microsoft login, golden set beyond 10 examples.
