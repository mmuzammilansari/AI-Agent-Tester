# Deploy Frontend on Vercel

The frontend is a Next.js 16 app that deploys to Vercel with zero configuration.
The backend (FastAPI) stays on Railway or any Docker host.

## Prerequisites

- The repo pushed to GitHub
- A Vercel account (free tier works)
- The backend already deployed and reachable (e.g. on Railway)

## Steps

### 1. Import the project

1. Go to [vercel.com/new](https://vercel.com/new)
2. Import your GitHub repository
3. Set **Root Directory** to `frontend`
4. Framework preset will auto-detect **Next.js**

### 2. Set environment variables

In the Vercel project settings → Environment Variables, add:

| Variable | Value | Notes |
|---|---|---|
| `BACKEND_URL` | `https://your-backend.up.railway.app` | The backend's public URL |
| `APP_API_KEY` | *(same as backend's APP_API_KEY)* | Shared secret for the proxy |
| `NEXT_PUBLIC_FIREBASE_API_KEY` | *(from Firebase console)* | Baked at build time |
| `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN` | `ai-agent-tester-2e0f8.firebaseapp.com` | Baked at build time |
| `NEXT_PUBLIC_FIREBASE_PROJECT_ID` | `ai-agent-tester-2e0f8` | Baked at build time |
| `NEXT_PUBLIC_FIREBASE_APP_ID` | *(from Firebase console)* | Baked at build time |
| `NEXT_PUBLIC_DEMO_BOT_URL` | `https://your-demo-bot.up.railway.app/chat` | Optional; demo bot URL |

`BACKEND_URL` and `APP_API_KEY` are server-side only (used by the API proxy route at `/api/backend/[...path]`). The browser never sees them.

`NEXT_PUBLIC_*` values are baked into the client bundle at build time, so changes require a redeploy.

### 3. Deploy

Click **Deploy**. Vercel runs `npm run build` in the `frontend/` directory automatically.

### 4. Add the domain to Firebase

1. Go to the [Firebase console](https://console.firebase.google.com) → Authentication → Settings → Authorized domains
2. Add your Vercel domain (e.g. `your-app.vercel.app`)
3. If you add a custom domain later, add that too

### 5. Update CORS on the backend

If the backend has CORS restrictions, add the Vercel domain to the allowed origins.
By default the Agent Tester backend allows all origins in development. In production,
set `CORS_ORIGINS` on the backend to include `https://your-app.vercel.app`.

## How the proxy works

The frontend has a server-side API route at `/api/backend/[...path]` that:
- Receives requests from the browser
- Adds the `X-API-Key` header (from the `APP_API_KEY` env var)
- Forwards to `BACKEND_URL`
- Returns the response

This runs as a Vercel serverless function. The browser never sees the API key or the backend URL.

## Docker builds

The Dockerfile still works for self-hosted deploys. It sets `NEXT_OUTPUT=standalone`
at build time, which enables Next.js standalone output mode. Vercel ignores the
Dockerfile and uses its own build pipeline.

## Custom domain

In Vercel project settings → Domains, add your custom domain and update DNS.
Remember to also add it to Firebase authorized domains.
