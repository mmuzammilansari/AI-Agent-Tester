// Railway Infrastructure as Code for Agent Tester (Chunk 12).
// Three services from this one repo, each built from its own Dockerfile:
//   backend   FastAPI API, private only, SQLite on a 1 GB volume at /data
//   frontend  Next.js website, the only public URL people open
//   demo-bot  MAJU Helper dummy bot, public so the API can test it in production
//   wrapper   chat wrapper (wrapper/): POST /chat in front of an LLM provider, public
//   mcp       Probelab MCP server for claude.ai (/mcp + /sse, token in ?key=), public
//
// Use (after `npm i -g @railway/cli` and `npm install railway` in this folder):
//   railway login
//   railway link              # pick your project and the "production" environment
//   railway config plan       # preview
//   railway config apply
// Then set the secret values marked preserve() in the dashboard (docs/deploy-railway.md).
// Not tried against a live Railway account yet: if `plan` complains, use the dashboard
// steps in docs/deploy-railway.md, which set up exactly the same thing.
import { defineRailway, github, preserve, project, service, volume } from "railway/iac";

// Your GitHub repo, "owner/name". Change this before the first apply.
const REPO = "mmuzammilansari/AI-Agent-Tester";
const BRANCH = "main";

export default defineRailway(() => {
  const data = volume("agent-data", { sizeMB: 1024 });

  const backend = service("backend", {
    source: github(REPO, { branch: BRANCH, rootDirectory: "backend" }),
    healthcheck: "/health",
    healthcheckTimeout: 120,
    replicas: 1, // one process: the run queue and cache are in memory, SQLite is one file
    volumeMounts: { "/data": data },
    env: {
      APP_ENV: "prod",
      PORT: "8000",
      DATA_DIR: "/data",
      FIREBASE_PROJECT_ID: "ai-agent-tester-2e0f8",
      APP_API_KEY: preserve(),
      VAULT_MASTER_KEY: preserve(),
      FIREBASE_CREDENTIALS_JSON: preserve(),
      ADMIN_EMAILS: preserve(),
      MAX_CONCURRENT_RUNS: "2",
      MAX_RUNS_PER_USER_PER_DAY: "5",
    },
  });

  const frontend = service("frontend", {
    source: github(REPO, { branch: BRANCH, rootDirectory: "frontend" }),
    healthcheck: "/",
    healthcheckTimeout: 120,
    env: {
      PORT: "3000",
      // Railway private network; Railway fills in the reference when it deploys.
      BACKEND_URL: "http://${{backend.RAILWAY_PRIVATE_DOMAIN}}:8000",
      APP_API_KEY: backend.env.APP_API_KEY,
      // Build-time values for the browser (Firebase web config, public by design).
      NEXT_PUBLIC_FIREBASE_PROJECT_ID: "ai-agent-tester-2e0f8",
      NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN: "ai-agent-tester-2e0f8.firebaseapp.com",
      NEXT_PUBLIC_FIREBASE_API_KEY: preserve(),
      NEXT_PUBLIC_FIREBASE_APP_ID: preserve(),
      // "Fill in the demo bot" button: the demo-bot service's public URL + /chat.
      NEXT_PUBLIC_DEMO_BOT_URL: "https://${{demo-bot.RAILWAY_PUBLIC_DOMAIN}}/chat",
    },
  });

  const demoBot = service("demo-bot", {
    source: github(REPO, { branch: BRANCH, rootDirectory: "backend" }),
    start: "docker-entrypoint.sh dummy-bot --both", // drops root like the API does
    healthcheck: "/health",
    env: { PORT: "8001", APP_ENV: "prod" },
  });

  // Optional: POST /chat in front of an LLM provider (wrapper/README.md). Public, protected by
  // WRAPPER_API_KEY, which the tester sends as a custom header (X-API-Key).
  const wrapper = service("wrapper", {
    source: github(REPO, { branch: BRANCH, rootDirectory: "wrapper" }),
    healthcheck: "/health",
    env: {
      PORT: "8002",
      WRAPPER_MODE: "llm",
      LLM_PROVIDER: "groq",
      LLM_MODEL: "",
      WRAPPER_API_KEY: preserve(),
      LLM_API_KEY: preserve(),
      SYSTEM_PROMPT: preserve(),
    },
  });

  // The MCP server (Chunk 15) online, for claude.ai: /mcp (streamable HTTP) and /sse, both need
  // ?key=<PROBELAB_MCP_TOKEN>. Same image as the backend. See docs/deploy-mcp-railway.md.
  const mcp = service("mcp", {
    source: github(REPO, { branch: BRANCH, rootDirectory: "backend" }),
    start: "docker-entrypoint.sh probelab-mcp --transport http",
    healthcheck: "/health",
    healthcheckTimeout: 120,
    env: {
      PORT: "8080",
      APP_ENV: "prod",
      PROBELAB_MCP_TOKEN: preserve(),
      GROQ_API_KEY: preserve(),
      GEMINI_API_KEY: preserve(),
    },
  });

  return project("agent-tester", { resources: [backend, frontend, demoBot, wrapper, mcp, data] });
});
