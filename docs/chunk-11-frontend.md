# Chunk 11: the website (Next.js)

## What this chunk adds
A website for the whole tester: sign in, add keys (with the tutorial), start a test, watch it
run and read the report. It is a client-side app: every page talks to the FastAPI backend with
your Firebase ID token.

```
Browser (Next.js, localhost:3000)                     FastAPI (127.0.0.1:8000)
  sign in with Google/GitHub (Firebase popup)
  every request: Authorization: Bearer <ID token>  ─>  verifies token, uid scoping
  /keys          GET /providers, /keys, PUT/POST/DELETE /keys/{p}
  /runs/new      POST /targets/check, POST /runs
  /runs/[id]     GET /runs/{id} every 2 s, then /report, /report.md
  /dashboard     GET /runs
```

## Stack
Next.js 16.5 (App Router, TypeScript), React 19, Tailwind CSS 4, Firebase JS SDK 13. No other
libraries.

## Files
| File | What it does |
|------|--------------|
| `src/lib/firebase.ts` | Firebase setup from `NEXT_PUBLIC_FIREBASE_*`; Google and GitHub providers |
| `src/lib/auth.tsx` | `AuthProvider`: who is signed in. Calls `POST /auth/session` after sign-in. Friendly sign-in errors. `useRequireAuth()` sends signed-out users to the sign-in page |
| `src/lib/api.ts` | `api()`, `post()`, `put()`, `del()`, `download()`: add the token, turn FastAPI errors into readable messages, explain when the backend isn't running |
| `src/lib/types.ts` | TypeScript copies of the backend models, plus category labels |
| `src/components/ui.tsx` | Card, Button, Alert, Badge, Field, Spinner, `pct()`, `when()` |
| `src/components/NavBar.tsx` | Top bar: My tests, New test, API keys, Sign out |
| `src/components/ReportView.tsx` | The report: verdict, score, confidence reasons, category bars, findings, every case with the reply, judges, evidence and reviewer |
| `src/app/page.tsx` | Landing page and sign-in (Google, GitHub) |
| `src/app/dashboard/page.tsx` | Your runs, refreshed while one is running |
| `src/app/keys/page.tsx` | One card per provider: the step-by-step key tutorial from `GET /providers`, a link to the key page, save, test, delete |
| `src/app/runs/new/page.tsx` | The New test form: the bot, a connection check, advanced request format and login, question writer, judge, number of questions, reference facts, the "I am allowed" box, and a **Fill in the demo bot** button |
| `src/app/runs/[id]/page.tsx` | Live progress (stage list, counts, Cancel), then the report with Download .md, Print/PDF and Delete |

## One-time setup in the Firebase console
1. **Authentication > Sign-in method > Google**: turn it on.
2. **Authentication > Sign-in method > GitHub**: turn it on. It asks for a Client ID and Client secret:
   - On GitHub, go to Settings > Developer settings > OAuth Apps > New OAuth App.
   - Homepage URL: `http://localhost:3000`.
   - Authorization callback URL: copy the one Firebase shows you. It looks like
     `https://ai-agent-tester-2e0f8.firebaseapp.com/__/auth/handler`.
   - Paste the Client ID and secret back into Firebase.
3. **Authentication > Settings > Authorized domains**: `localhost` is there by default. Add your real
   domain when you deploy (Chunk 12).
4. **Project settings > General > Your apps**: if there is no web app yet, add one (`</>`). Copy
   `apiKey` and `appId`.

## Run it
Three terminals:
```powershell
# 1) the bot to test
cd backend; uv run dummy-bot
# 2) the API
cd backend; uv run agent-tester
# 3) the website (first time: copy the env file and fill in the API key)
cd frontend
copy env.local.example .env.local
notepad .env.local          # NEXT_PUBLIC_FIREBASE_API_KEY = same as FIREBASE_WEB_API_KEY in backend/.env
npm install
npm run dev
```
Open **http://localhost:3000**. Use `localhost`, not `127.0.0.1`: the backend's CORS setting only
allows `http://localhost:3000`.

Try it:
1. Sign in with Google.
2. **API keys**: open Groq, follow the steps and save your key. Add a Gemini key too, so the judge
   is independent.
3. **New test**: click **Fill in the demo bot**, then **Check connection**. You should see
   "Connected" and the bot's greeting.
4. Pick Groq as the question writer and Gemini as the judge, tick the box and click **Start test**.
5. Watch the stages tick by. After about 1-3 minutes the report appears: FAIL with the leak,
   injection and role-play failures, each with a quote.
6. Click **Download report (.md)**, or **Print / save as PDF**.

## Security choices
- **Bot replies are untrusted.** They are shown as plain text in `<pre>` blocks, and React escapes
  everything, so a reply containing `<script>` or Markdown can't do anything.
- **Keys:** the key field is a password input with autocomplete off. After saving, the server only
  ever returns `••••abcd`.
- **The Firebase config is public by design.** The web API key only identifies the project.
  Security comes from the backend verifying every ID token.
- **No server-side secrets.** The Next.js app has none, so there is nothing to leak from the frontend.
- **The redirect after sign-in** only accepts paths inside the site (`/...`, not `//evil.com`).

## Viva questions
1. *How does the frontend prove who the user is to the backend?* Firebase gives the browser a signed
   ID token. Every API call sends it as a Bearer token, and FastAPI verifies the signature and
   expiry with firebase-admin.
2. *Why is the Firebase API key in the browser? Isn't that a leak?* It is a project identifier, not
   a secret. Without a valid signed-in token the backend refuses everything, and only authorized
   domains can use the sign-in popup.
3. *How does the progress page update?* It polls `GET /runs/{id}` every 2 seconds while the run is
   QUEUED or RUNNING, and stops when it finishes. Polling is simple and works through any proxy;
   WebSockets would be faster but aren't needed for a 2-minute job.
4. *How do you download a file from an endpoint that needs a token?* A plain link can't send the
   header. So `download()` fetches with the token, makes a Blob URL and clicks a temporary link.
5. *What stops a malicious bot reply from attacking the report page?* It is only rendered as text,
   never as HTML or Markdown, so React escapes it.
6. *Why client components everywhere?* All data is per-user and needs the Firebase token, which only
   exists in the browser. Server rendering would need a session cookie system for no real benefit
   here.
