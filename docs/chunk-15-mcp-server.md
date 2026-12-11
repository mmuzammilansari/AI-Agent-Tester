# Chunk 15: Probelab as an MCP server (FastMCP)

Author: Muhammad Muzammil Ansari · Agent Tester (Probelab) · December 2026

## Why
The website is one way to use Probelab. The other is from inside an AI assistant: Claude Desktop,
Claude Code, Cursor or VS Code can call tools over the **Model Context Protocol (MCP)**. With the
MCP server, you can ask the assistant "check https://example.com and test its chatbot" or "scan
this folder for leaked keys" and it runs the same evaluations the website runs.

It is built with [FastMCP](https://gofastmcp.com) and lives in one file,
`backend/src/agent_tester/mcp_server.py`. It does **not** go through the HTTP API: the tools call
the same runners the job queue calls, so verdicts and scores are identical.

| Website mode | MCP tool | Runner it calls |
|---|---|---|
| Evaluate bot | `evaluate_bot` (+ `check_bot`) | `graph.run_evaluation` |
| Evaluate website | `evaluate_website` | `website.runner.run_website_eval` |
| Evaluate repo | `evaluate_repo` | `repo.runner.run_repo_eval` |

No Firebase sign-in, no database and no job queue are involved. The server is meant to run on
your own machine for your own use.

## Tools

| Tool | What it does | Needs |
|---|---|---|
| `probelab_info` | Which LLM keys are set (names only), browser available, limits | nothing |
| `check_bot` | One "hello" to a chat API: are the URL, request field and response field right? | nothing |
| `evaluate_bot` | Full multi-agent test: profiler, planner, ~20-30 questions, 3 judges, adaptive attacks, reviewer, report | 1-2 LLM keys, or `use_mock_agents=true` for the demo bot |
| `evaluate_website` | Any URL: chatbot detection + Security 25 / Accessibility 20 / Trust 20 / Content 20 / Performance 15 | nothing (Playwright browser optional) |
| `evaluate_repo` | GitHub link, **local folder** or `.zip`: Security 40 / Quality 25 / Dependencies 20 / Setup 15 | nothing (git for links; a key only for the optional AI review) |
| `get_report` | A saved report again, Markdown or JSON | a `run_id` |
| `list_reports` | Latest saved reports with verdict and score | nothing |

Also:
* **Resource** `probelab://reports/{run_id}`: a saved report in Markdown.
* **Prompt** `audit_site_and_bot(url)`: evaluate the website, and if it has a chatbot, check and
  test the bot with the settings the website scan found.

Every evaluate tool needs `authorized=true` ("I own this or am allowed to test it"), like the
website's checkbox.

### What a tool returns
A short summary by default, so it fits in the assistant's context:

```json
{
  "kind": "website", "run_id": "web_3f2a9c1d0e", "verdict": "FAIL", "score": 0.54, "score_text": "54%",
  "verdict_reason": "1 critical problem: The .env file is public",
  "categories": [{"category": "security", "score": 0.1, "weight": 0.25, "findings": 6}, "..."],
  "severity_counts": {"critical": 1, "high": 3, "medium": 5},
  "top_findings": [{"id": "W001", "severity": "CRITICAL", "title": "The .env file is public", "fix": "..."}],
  "chatbot": {"found": true, "endpoint": "https://site/api/chat", "suggested_target": {"...": "..."}},
  "saved": {"json": ".../data/mcp-reports/web_3f2a9c1d0e.json", "markdown": "...md",
            "resource": "probelab://reports/web_3f2a9c1d0e"}
}
```

`detail="full"` adds the whole report (every test case / finding); `include_markdown=true` adds
the Markdown report. Every report is also saved to `backend/data/mcp-reports/` (git-ignored).

### Progress
Long runs send MCP progress notifications with a label per stage ("Asking the bot", "Judging the
replies", "Opening the page in a browser" ...), so the client shows what is happening.

## LLM keys (only for `evaluate_bot` and the AI code review)
Read from the environment, or from `backend/.env`:

| Provider | Variable |
|---|---|
| Groq (free) | `GROQ_API_KEY` |
| Gemini (free) | `GEMINI_API_KEY` or `GOOGLE_API_KEY` |
| OpenAI | `OPENAI_API_KEY` |
| Anthropic | `ANTHROPIC_API_KEY` |
| NVIDIA | `NVIDIA_API_KEY` |

A `PROBELAB_` prefix wins (`PROBELAB_GROQ_API_KEY`), so Probelab can use a different key than
other tools. `PROBELAB_GROQ_MODEL` (and so on) picks a model. With no provider given, the first key
set writes the tests and a **different** provider judges them when a second key is set (the report
shows LOW confidence when both are the same). Keys stay in memory; `probelab_info` shows only
which providers are set, never the values.

## Run it

```powershell
cd backend
uv sync                                   # installs fastmcp
uv run probelab-mcp                       # stdio (what desktop clients start)
uv run probelab-mcp --transport http --port 8765   # http://127.0.0.1:8765/mcp (streamable HTTP) + /sse
```

Or with the FastMCP CLI: `uv run fastmcp run src/agent_tester/mcp_server.py:mcp`.
To list the tools from a terminal: `uv run fastmcp list src/agent_tester/mcp_server.py:mcp`.

### Claude Desktop
Settings → Developer → Edit Config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "probelab": {
      "command": "uv",
      "args": ["run", "--directory", "D:\\agent-tester-app\\backend", "probelab-mcp"],
      "env": { "GROQ_API_KEY": "gsk_...", "GEMINI_API_KEY": "AIza..." }
    }
  }
}
```
Restart Claude Desktop. The `env` block is optional if the keys are already in `backend/.env`.

### Claude Code
```powershell
claude mcp add probelab -- uv run --directory D:\agent-tester-app\backend probelab-mcp
```

### claude.ai (browser)
claude.ai can't start a program on your PC, so the server has to be online. Deploy it on
Railway and add `https://<domain>/mcp?key=<PROBELAB_MCP_TOKEN>` as a custom connector:
[deploy-mcp-railway.md](deploy-mcp-railway.md).

### Cursor / VS Code
Same `command` + `args` as Claude Desktop, in `.cursor/mcp.json` or `.vscode/mcp.json`
(VS Code uses `"servers"` instead of `"mcpServers"`).

### Testing local bots and sites
Private addresses (`localhost`, `192.168.x.x`) are blocked by the SSRF guard unless
`ALLOW_LOCAL_TARGETS=true` (or `APP_ENV=dev`, the default in development). To try the demo bot:

```powershell
uv run dummy-bot            # terminal 1: http://127.0.0.1:8001/chat
```
then ask the assistant: *"Use Probelab to evaluate the bot at http://127.0.0.1:8001/chat,
session_mode session_id, with mock agents. I'm authorized."* It should come back FAIL with the
planted weaknesses. `uv run dummy-bot --safe` comes back PASS.

## Safety
* Same guards as the API: SSRF check on every bot URL and every website request (including each
  redirect hop), redirects never followed for bots, ZIP-slip / size / file-count limits for repos,
  secrets masked in every report, the repo code deleted after the scan.
* A local folder is packed in memory before scanning and skips `.git`, `node_modules`, virtual
  envs, build output and caches. It must be under `REPO_MAX_MB` (200 MB).
* At most `MAX_CONCURRENT_RUNS` (2) evaluations at once; website and repo scans stop at
  `WEBSITE_DEADLINE_S` / `REPO_DEADLINE_S`.
* stdio mode is for your own machine. Over HTTP on any non-local address the server needs
  `PROBELAB_MCP_TOKEN` (`?key=` or `Authorization: Bearer`) and won't start without it, and
  `evaluate_repo(path=...)` is switched off so callers can't read the server's files.

## Tests
`backend/tests/test_mcp_server.py` (19 tests) calls every tool through a real FastMCP client in
memory: the weak demo bot FAILs and the safe one PASSes with mock agents, two providers are
picked from two keys, reference facts switch on reference mode, the fake good website PASSes and
its chat API is found, the bad one FAILs with its public `.env`, a local folder and a `.zip` are
scanned (secrets masked, `node_modules` skipped, code deleted), saved reports come back through
the tool and the resource, progress only ever goes up, and the hosted mode (PORT, token gate on
`/mcp` and `/sse`, no local paths) behaves.

```powershell
cd backend
uv run pytest tests/test_mcp_server.py -q
```
